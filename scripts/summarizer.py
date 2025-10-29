"""
AI-powered content summarizer for ReportLab pipeline.
Generates summaries, takeaways, quotes, and tags from parsed content.
"""

import argparse
import asyncio
import json
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Union

from tenacity import retry, stop_after_attempt, wait_exponential

try:
    import openai
    from openai import OpenAI
    HAS_OPENAI = True
except ImportError:
    HAS_OPENAI = False

import tiktoken

from config import config, setup_logging
from db_utils import (
    db_manager,
    parsed_reports,
    summaries,
    ParsedReport,
    Summary,
    compute_change_hash,
    now_iso,
)

logger = setup_logging('summarizer')

@dataclass
class SummaryResult:
    """Container for AI-generated summary data."""

    tldr: str
    takeaways: List[str]
    key_quotes: List[str]
    tags: List[str]
    quality_score: float
    token_usage: int

class AIContentSummarizer:
    """AI-powered content summarization using OpenAI API."""
    
    def __init__(self):
        if not HAS_OPENAI:
            raise ImportError("openai package required for AI summarization")
        
        if not config.ai.openai_api_key:
            raise ValueError("OpenAI API key not configured")
        
        self.client = OpenAI(api_key=config.ai.openai_api_key)
        self.tokenizer = tiktoken.encoding_for_model("gpt-4")
        
    def count_tokens(self, text: str) -> int:
        """Count tokens in text for the configured model."""
        return len(self.tokenizer.encode(text))
    
    def chunk_content(self, content: str) -> List[str]:
        """Split content into manageable chunks for AI processing."""
        # Simple sentence-based chunking
        sentences = re.split(r'[.!?]+', content)
        
        chunks = []
        current_chunk = ""
        current_tokens = 0
        
        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            
            sentence_tokens = self.count_tokens(sentence)
            
            # If adding this sentence exceeds limit, start new chunk
            if current_tokens + sentence_tokens > config.ai.chunk_size and current_chunk:
                chunks.append(current_chunk.strip())
                current_chunk = sentence + ". "
                current_tokens = sentence_tokens
            else:
                current_chunk += sentence + ". "
                current_tokens += sentence_tokens
        
        # Add remaining content
        if current_chunk.strip():
            chunks.append(current_chunk.strip())
        
        return chunks
    
    def create_summary_prompt(self, content: str, title: str = "") -> str:
        """Create prompt for content summarization."""
        return f"""You are a business analyst specializing in consulting and business intelligence. Analyze the following business report/article and provide a structured summary.

ARTICLE TITLE: {title}

ARTICLE CONTENT:
{content}

Please provide your analysis in the following JSON format:
{{
    "tldr": "A concise 2-3 sentence summary capturing the main insights (max 300 characters)",
    "takeaways": ["3-5 key actionable insights or findings", "Each should be specific and valuable", "Focus on business implications"],
    "key_quotes": ["2-3 most impactful quotes from the article", "Should be direct quotes with strong insights"],
    "tags": ["4-6 relevant tags", "Include industry, topic, methodology", "Use standard business terminology"],
    "confidence": 0.85
}}

Requirements:
- TLDR must be under 300 characters
- Takeaways should be actionable business insights
- Key quotes must be actual quotes from the text (or leave empty if none suitable)
- Tags should be relevant for business categorization
- Confidence should reflect the quality and clarity of the source content (0.0-1.0)
- Respond only with valid JSON"""

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30)
    )
    async def summarize_content(self, content: str, title: str = "") -> Optional[SummaryResult]:
        """Generate AI summary for content."""
        try:
            # Check content length and chunk if necessary
            total_tokens = self.count_tokens(content)
            
            if total_tokens > config.ai.chunk_size:
                logger.info(f"Content too long ({total_tokens} tokens), chunking...")
                chunks = self.chunk_content(content)
                
                # Summarize each chunk first, then combine
                chunk_summaries = []
                for i, chunk in enumerate(chunks):
                    logger.debug(f"Processing chunk {i+1}/{len(chunks)}")
                    chunk_result = await self._summarize_chunk(chunk, title)
                    if chunk_result:
                        chunk_summaries.append(chunk_result)
                
                if not chunk_summaries:
                    logger.error("Failed to summarize any chunks")
                    return None
                
                # Combine chunk summaries
                return self._combine_summaries(chunk_summaries, title)
            else:
                # Content fits in single request
                return await self._summarize_chunk(content, title)
                
        except Exception as e:
            logger.error(f"Summarization failed: {e}")
            return None
    
    async def _summarize_chunk(self, content: str, title: str = "") -> Optional[SummaryResult]:
        """Summarize a single chunk of content."""
        try:
            prompt = self.create_summary_prompt(content, title)
            
            response = self.client.chat.completions.create(
                model=config.ai.model,
                messages=[
                    {"role": "system", "content": "You are an expert business analyst. Provide concise, accurate summaries in valid JSON format."},
                    {"role": "user", "content": prompt}
                ],
                max_tokens=config.ai.max_tokens,
                temperature=config.ai.temperature,
                response_format={"type": "json_object"}
            )
            
            # Parse response
            result_text = response.choices[0].message.content
            token_usage = response.usage.total_tokens
            
            try:
                result_data = json.loads(result_text)
            except json.JSONDecodeError as e:
                logger.error(f"Invalid JSON response: {result_text[:200]}...")
                return None
            
            # Validate required fields
            required_fields = ['tldr', 'takeaways', 'key_quotes', 'tags']
            for field in required_fields:
                if field not in result_data:
                    logger.error(f"Missing required field: {field}")
                    return None
            
            # Extract and validate data
            tldr = result_data['tldr'][:500]  # Enforce length limit
            takeaways = result_data['takeaways'][:5]  # Limit to 5 takeaways
            key_quotes = result_data['key_quotes'][:3]  # Limit to 3 quotes
            tags = result_data['tags'][:6]  # Limit to 6 tags
            confidence = float(result_data.get('confidence', 0.8))
            
            # Quality assessment
            quality_score = self._assess_summary_quality(
                tldr, takeaways, key_quotes, tags, confidence, content
            )
            
            return SummaryResult(
                tldr=tldr,
                takeaways=takeaways,
                key_quotes=key_quotes,
                tags=tags,
                quality_score=quality_score,
                token_usage=token_usage
            )
            
        except Exception as e:
            logger.error(f"AI API error: {e}")
            return None
    
    def _combine_summaries(self, chunk_summaries: List[SummaryResult], title: str) -> SummaryResult:
        """Combine multiple chunk summaries into a final summary."""
        # Combine takeaways and deduplicate
        all_takeaways = []
        all_quotes = []
        all_tags = []
        
        for summary in chunk_summaries:
            all_takeaways.extend(summary.takeaways)
            all_quotes.extend(summary.key_quotes)
            all_tags.extend(summary.tags)
        
        # Deduplicate and prioritize
        unique_takeaways = self._deduplicate_insights(all_takeaways)[:5]
        unique_quotes = self._deduplicate_insights(all_quotes)[:3]
        unique_tags = list(dict.fromkeys(all_tags))[:6]  # Preserve order, remove dupes
        
        # Create combined TLDR (use first chunk's TLDR as base)
        tldr = chunk_summaries[0].tldr
        
        # Average quality score
        avg_quality = sum(s.quality_score for s in chunk_summaries) / len(chunk_summaries)
        
        # Sum token usage
        total_tokens = sum(s.token_usage for s in chunk_summaries)
        
        return SummaryResult(
            tldr=tldr,
            takeaways=unique_takeaways,
            key_quotes=unique_quotes,
            tags=unique_tags,
            quality_score=avg_quality,
            token_usage=total_tokens
        )
    
    def _deduplicate_insights(self, insights: List[str]) -> List[str]:
        """Remove duplicate or very similar insights."""
        if not insights:
            return []
        
        unique_insights = []
        
        for insight in insights:
            # Check for similarity with existing insights
            is_duplicate = False
            insight_lower = insight.lower()
            
            for existing in unique_insights:
                existing_lower = existing.lower()
                
                # Simple similarity check - if 70% of words overlap, consider duplicate
                insight_words = set(insight_lower.split())
                existing_words = set(existing_lower.split())
                
                if len(insight_words) > 0:
                    overlap = len(insight_words & existing_words) / len(insight_words)
                    if overlap > 0.7:
                        is_duplicate = True
                        break
            
            if not is_duplicate:
                unique_insights.append(insight)
        
        return unique_insights
    
    def _assess_summary_quality(self, tldr: str, takeaways: List[str], 
                               key_quotes: List[str], tags: List[str], 
                               confidence: float, original_content: str) -> float:
        """Assess the quality of generated summary."""
        score = 0.0
        
        # Base confidence from AI
        score += confidence * 0.4
        
        # TLDR quality
        if tldr and len(tldr.strip()) > 50:
            score += 0.15
        if len(tldr) <= 300:  # Within character limit
            score += 0.1
        
        # Takeaways quality
        if len(takeaways) >= 3:
            score += 0.15
        if all(len(t.strip()) > 20 for t in takeaways):
            score += 0.1
        
        # Tags quality
        if len(tags) >= 3:
            score += 0.05
        if len(tags) <= 6:
            score += 0.05
        
        return min(score, 1.0)

class FallbackSummarizer:
    """Fallback summarizer when AI is not available."""

    def __init__(self):
        logger.warning("Using fallback summarizer - AI features disabled")

    async def summarize_content(self, content: str, title: str = "") -> Optional[SummaryResult]:
        """Generate basic summary without AI."""
        try:
            # Extract first paragraph as TLDR
            paragraphs = content.split("\n\n")
            tldr = paragraphs[0][:300] if paragraphs else title[:300]

            # Create simple takeaways from content structure
            takeaways = self._extract_simple_takeaways(content)

            # Extract potential quotes (sentences with quotes)
            quotes = self._extract_quotes(content)

            # Generate basic tags from title and content
            tags = self._generate_basic_tags(title, content)

            return SummaryResult(
                tldr=tldr,
                takeaways=takeaways,
                key_quotes=quotes,
                tags=tags,
                quality_score=0.5,  # Lower quality for fallback
                token_usage=0,
            )

        except Exception as e:
            logger.error(f"Fallback summarization failed: {e}")
            return None

    def _extract_simple_takeaways(self, content: str) -> List[str]:
        """Extract simple takeaways from content structure."""
        takeaways = []

        # Look for numbered lists
        numbered_items = re.findall(r"(?:^|\n)\s*\d+\.?\s+([^\n]+)", content)
        takeaways.extend(numbered_items[:3])

        # Look for bullet points
        bullet_items = re.findall(r"(?:^|\n)\s*[•\-\*]\s+([^\n]+)", content)
        takeaways.extend(bullet_items[:3])

        # If no lists, extract key sentences (containing certain keywords)
        if not takeaways:
            key_patterns = [
                r"[^.]*(?:key|important|significant|crucial|main|primary)[^.]*\.",
                r"[^.]*(?:result|finding|conclusion|insight)[^.]*\.",
                r"[^.]*(?:increase|decrease|growth|decline|improvement)[^.]*\.",
            ]

            for pattern in key_patterns:
                matches = re.findall(pattern, content, re.IGNORECASE)
                takeaways.extend(matches[:2])

        return takeaways[:5]

    def _extract_quotes(self, content: str) -> List[str]:
        """Extract quoted text from content."""
        # Find text in quotes
        quote_patterns = [
            r'"([^"]{20,200})"',
            r"'([^']{20,200})'",
            r'"([^"]{20,200})"',  # Smart quotes
        ]

        quotes = []
        for pattern in quote_patterns:
            matches = re.findall(pattern, content)
            quotes.extend(matches[:2])

        return quotes[:3]

    def _generate_basic_tags(self, title: str, content: str) -> List[str]:
        """Generate basic tags from title and content."""
        # Common business/consulting terms
        business_terms = {
            "consulting",
            "strategy",
            "digital",
            "transformation",
            "ai",
            "artificial intelligence",
            "technology",
            "innovation",
            "growth",
            "analytics",
            "data",
            "automation",
            "leadership",
            "management",
            "operations",
            "finance",
            "marketing",
            "sales",
            "customer",
            "client",
            "industry",
            "market",
            "business",
            "enterprise",
            "performance",
            "efficiency",
            "optimization",
            "investment",
            "revenue",
        }

        text_lower = (title + " " + content).lower()
        found_tags = []

        for term in business_terms:
            if term in text_lower:
                found_tags.append(term.title())
            if len(found_tags) >= 6:
                break

        # Add some default tags if none found
        if not found_tags:
            found_tags = ["Business", "Consulting", "Industry Analysis"]

        return found_tags[:6]


def get_summarizer() -> Union[AIContentSummarizer, FallbackSummarizer]:
    """Initialise the appropriate summarizer implementation."""
    try:
        if config.ai.openai_api_key and HAS_OPENAI:
            logger.info("Using AI summarizer")
            return AIContentSummarizer()
        logger.info("Using fallback summarizer")
        return FallbackSummarizer()
    except Exception as exc:
        logger.error(f"Failed to initialise summarizer, falling back: {exc}")
        return FallbackSummarizer()


async def summarize_single_report(
    parsed_report: ParsedReport,
    summarizer: Union[AIContentSummarizer, FallbackSummarizer],
    action: str = "Summarizing",
) -> bool:
    """Summarize a single parsed report and store the result."""
    title = parsed_report.title or f"Report {parsed_report.id}"
    if not parsed_report.content:
        logger.warning(f"{action}: no content available for {title}")
        return False

    logger.info(f"{action}: {title}")

    try:
        summary_result = await summarizer.summarize_content(parsed_report.content, parsed_report.title)
    except Exception as exc:
        logger.error(f"{action} failed for {title}: {exc}")
        return False

    if summary_result and summary_result.quality_score >= config.ai.min_quality_score:
        summary = Summary(
            parsed_id=parsed_report.id,
            tldr=summary_result.tldr,
            takeaways_json=json.dumps(summary_result.takeaways),
            key_quotes_json=json.dumps(summary_result.key_quotes) if summary_result.key_quotes else None,
            tags_json=json.dumps(summary_result.tags),
            summary_hash=compute_change_hash(summary_result.tldr + str(summary_result.takeaways)),
            quality_score=summary_result.quality_score,
            synced_at=now_iso(),
        )

        summaries.create_or_update(summary)
        logger.info(f"{action} succeeded: {title} (quality {summary_result.quality_score:.2f})")
        return True

    quality = summary_result.quality_score if summary_result else 0.0
    logger.warning(f"{action} produced low quality ({quality:.2f}) for {title}")
    return False

async def summarize_parsed_reports(limit: int = 20) -> Dict[str, int]:
    """Summarize parsed reports that don't have summaries yet."""
    logger.info("Starting content summarization")
    
    # Get parsed reports without summaries
    query = """
        SELECT pr.* FROM parsed_reports pr
        LEFT JOIN summaries s ON pr.id = s.parsed_id
        WHERE s.id IS NULL
        ORDER BY pr.id
        LIMIT ?
    """
    results = db_manager.execute_query(query, (limit,))
    
    if not results:
        logger.info("No reports to summarize")
        return {'processed': 0, 'success': 0, 'failed': 0}
    
    logger.info(f"Found {len(results)} reports to summarize")
    
    # Initialize summarizer
    summarizer = get_summarizer()
    
    stats = {'processed': 0, 'success': 0, 'failed': 0}
    
    for row in results:
        parsed_report = ParsedReport(**row)
        stats['processed'] += 1

        success = await summarize_single_report(parsed_report, summarizer, action="Summarizing")
        if success:
            stats['success'] += 1
        else:
            stats['failed'] += 1

        if isinstance(summarizer, AIContentSummarizer):
            await asyncio.sleep(1)  # 1 second between AI calls
    
    logger.info(f"Summarization complete: {stats}")
    return stats

async def resummarize_low_quality(threshold: float = 0.8) -> Dict[str, int]:
    """Re-run summarization for low-quality or missing summaries."""
    logger.info(f"Resummarizing summaries below quality threshold {threshold:.2f}")

    query = """
        SELECT pr.*
        FROM parsed_reports pr
        LEFT JOIN summaries s ON pr.id = s.parsed_id
        WHERE s.id IS NULL OR COALESCE(s.quality_score, 0) < ?
        ORDER BY pr.published_at DESC, pr.id DESC
    """

    results = db_manager.execute_query(query, (threshold,))

    if not results:
        logger.info("No reports require re-summarization")
        return {"processed": 0, "success": 0, "failed": 0}

    logger.info(f"Found {len(results)} reports to resummarize")

    summarizer = get_summarizer()
    stats = {"processed": 0, "success": 0, "failed": 0}

    for row in results:
        parsed_report = ParsedReport(**row)
        stats["processed"] += 1

        success = await summarize_single_report(parsed_report, summarizer, action="Resummarizing")
        if success:
            stats["success"] += 1
        else:
            stats["failed"] += 1

        if isinstance(summarizer, AIContentSummarizer):
            await asyncio.sleep(1)

    logger.info(
        "Resummarization complete: processed=%s success=%s failed=%s",
        stats["processed"],
        stats["success"],
        stats["failed"],
    )
    return stats


def build_arg_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser."""
    parser = argparse.ArgumentParser(description="Summarize parsed reports.")
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of pending parsed reports to summarize (default: 20).",
    )
    parser.add_argument(
        "--resummarize-low-quality",
        action="store_true",
        help="Re-summarize reports with quality_score < 0.8 or missing summaries.",
    )
    return parser


async def main() -> int:
    """CLI interface for content summarization."""
    parser = build_arg_parser()
    args = parser.parse_args()

    try:
        if args.resummarize_low_quality:
            results = await resummarize_low_quality()

            print("\nResummarization Results:")
            print("-" * 30)
            print(f"Processed: {results['processed']}")
            print(f"Success:   {results['success']}")
            print(f"Failed:    {results['failed']}")
            print(f"\nResummarized {results['processed']} reports ({results['success']} successes, {results['failed']} failures)")

            return 0 if results["failed"] == 0 else (0 if results["success"] > 0 else 1)

        results = await summarize_parsed_reports(args.limit)

        print("\nSummarization Results:")
        print("-" * 30)
        print(f"Processed: {results['processed']}")
        print(f"Success:   {results['success']}")
        print(f"Failed:    {results['failed']}")

        return 0 if results["success"] > 0 else 1

    except Exception as exc:
        logger.error(f"Summarization failed: {exc}")
        return 1

if __name__ == '__main__':
    exit_code = asyncio.run(main())
