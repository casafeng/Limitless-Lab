"""
Content parser for ReportLab pipeline.
Extracts and normalizes text from consulting firm reports.
"""

import asyncio
import aiohttp
import re
from datetime import datetime
from typing import List, Dict, Optional, Tuple
from urllib.parse import urlparse
from bs4 import BeautifulSoup, Comment
from tenacity import retry, stop_after_attempt, wait_exponential
import textstat

try:
    import trafilatura
    from trafilatura.settings import use_config
    # In newer versions, extract_metadata is in the main module
    try:
        from trafilatura.extractors import extract_metadata
    except ImportError:
        from trafilatura import extract_metadata
    HAS_TRAFILATURA = True
except ImportError:
    HAS_TRAFILATURA = False
    
try:
    from readability import Document
    HAS_READABILITY = True
except ImportError:
    HAS_READABILITY = False

from config import config, setup_logging
from db_utils import (
    raw_reports, parsed_reports, 
    RawReport, ParsedReport, 
    compute_content_hash, now_iso
)

logger = setup_logging('parser')

# Minimum content requirements for articles  
MIN_WORD_COUNT = 200  # Temporarily lowered for testing
MIN_PARAGRAPH_COUNT = 1  # Lowered since Trafilatura doesn't preserve paragraph breaks well
MIN_SENTENCE_COUNT = 5

# URL patterns that indicate category/listing pages (should be rejected)
CATEGORY_PATTERNS = [
    r'/(topics|categories|tags|industries)/',
    r'/insights/?$',
    r'/featured-insights/?$',
    r'/publications/?$', 
    r'/page/\d+',
    r'/(search|filter)/'
]

class ContentParser:
    """Enhanced content parser using Trafilatura and strict validation."""
    
    def __init__(self):
        self.session: Optional[aiohttp.ClientSession] = None
        self.stats = {
            'urls_processed': 0,
            'urls_parsed_ok': 0,
            'urls_rejected_category': 0,
            'urls_rejected_too_short': 0,
            'urls_rejected_missing_meta': 0,
            'urls_rejected_low_quality': 0
        }
        
        # Configure Trafilatura if available
        if HAS_TRAFILATURA:
            self.trafilatura_config = use_config()
            self.trafilatura_config.set('DEFAULT', 'INCLUDE_COMMENTS', 'False')
            self.trafilatura_config.set('DEFAULT', 'INCLUDE_TABLES', 'True')
            self.trafilatura_config.set('DEFAULT', 'INCLUDE_FORMATTING', 'False')
            logger.info("Using Trafilatura for enhanced content extraction")
        else:
            self.trafilatura_config = None
            logger.warning("Trafilatura not available, using fallback parser")
        
    async def __aenter__(self):
        """Async context manager entry."""
        headers = {
            'User-Agent': config.scraping.user_agent,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
        }
        
        timeout = aiohttp.ClientTimeout(total=config.scraping.request_timeout)
        self.session = aiohttp.ClientSession(headers=headers, timeout=timeout)
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        if self.session:
            await self.session.close()
    
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10)
    )
    def is_category_page(self, url: str) -> bool:
        """Check if URL appears to be a category/listing page."""
        for pattern in CATEGORY_PATTERNS:
            if re.search(pattern, url):
                return True
        return False
    
    def has_required_metadata(self, soup: BeautifulSoup, url: str) -> Tuple[bool, str]:
        """Check if page has required metadata (title and date)."""
        # Check for title
        title = None
        title_selectors = [
            'h1',
            'title', 
            'meta[property="og:title"]',
            '.article-title',
            '.post-title'
        ]
        
        for selector in title_selectors:
            elem = soup.select_one(selector)
            if elem:
                title = elem.get('content') if elem.name == 'meta' else elem.get_text(strip=True)
                if title and len(title) > 10:
                    break
        
        if not title or len(title) < 10:
            return False, "Missing or too short title"
        
        # Check for publication date
        date_found = False
        date_selectors = [
            'time[datetime]',
            'meta[property="article:published_time"]',
            'meta[property="og:article:published_time"]',
            'meta[name="publish-date"]',
            '.publish-date',
            '.article-date',
            '.date'
        ]
        
        for selector in date_selectors:
            elem = soup.select_one(selector)
            if elem:
                date_text = elem.get('datetime') or elem.get('content') or elem.get_text(strip=True)
                if date_text and len(date_text) > 5:
                    date_found = True
                    break
        
        if not date_found:
            # More lenient check - look for date patterns in text
            date_patterns = [
                r'\b\d{1,2}/\d{1,2}/\d{4}\b',
                r'\b\w+ \d{1,2}, \d{4}\b',
                r'\b\d{4}-\d{2}-\d{2}\b'
            ]
            
            page_text = soup.get_text()[:1000]  # Check first 1000 chars
            for pattern in date_patterns:
                if re.search(pattern, page_text):
                    date_found = True
                    break
        
        if not date_found:
            return False, "Missing publication date"
        
        return True, "OK"
    
    def extract_content_trafilatura(self, html: str, url: str) -> Optional[Dict[str, str]]:
        """Extract content using Trafilatura (preferred method)."""
        if not HAS_TRAFILATURA:
            return None
            
        try:
            # Extract main content
            content = trafilatura.extract(
                html,
                config=self.trafilatura_config,
                include_comments=False,
                favor_precision=True
            )
            
            if not content:
                return None
            
            # Extract metadata with simplified API
            try:
                metadata = extract_metadata(html)
            except Exception:
                # Fallback if metadata extraction fails
                metadata = None
            
            return {
                'title': metadata.title if metadata and hasattr(metadata, 'title') and metadata.title else '',
                'author': metadata.author if metadata and hasattr(metadata, 'author') and metadata.author else '',
                'published_date': metadata.date if metadata and hasattr(metadata, 'date') and metadata.date else '',
                'content': content
            }
            
        except Exception as e:
            logger.warning(f"Trafilatura extraction failed for {url}: {e}")
            return None
    
    def extract_content_readability(self, html: str, url: str) -> Optional[Dict[str, str]]:
        """Extract content using Readability (fallback method)."""
        if not HAS_READABILITY:
            return None
            
        try:
            doc = Document(html, url=url)
            content = doc.summary()
            title = doc.title()
            
            if not content:
                return None
            
            # Extract text from HTML
            soup = BeautifulSoup(content, 'html.parser')
            text_content = soup.get_text()
            
            return {
                'title': title or '',
                'author': '',
                'published_date': '',
                'content': text_content
            }
            
        except Exception as e:
            logger.warning(f"Readability extraction failed for {url}: {e}")
            return None

    async def fetch_content(self, url: str) -> Optional[Tuple[str, Optional[str]]]:
        """Fetch webpage content with retries."""
        try:
            async with self.session.get(url) as response:
                if response.status == 200:
                    content = await response.text()
                    etag = response.headers.get('ETag')
                    return content, etag
                elif response.status == 404:
                    logger.warning(f"Page not found: {url}")
                    return None, None
                else:
                    logger.warning(f"HTTP {response.status} for {url}")
                    return None, None
                    
        except aiohttp.ClientError as e:
            logger.error(f"Request error for {url}: {e}")
            raise
        except Exception as e:
            logger.error(f"Unexpected error fetching {url}: {e}")
            raise
    
    def clean_html(self, html_content: str) -> BeautifulSoup:
        """Clean and prepare HTML for parsing."""
        soup = BeautifulSoup(html_content, 'html.parser')
        
        # Remove unwanted elements
        unwanted_tags = [
            'script', 'style', 'nav', 'header', 'footer', 
            'aside', 'advertisement', 'ads', 'comment',
            'form', 'input', 'button'
        ]
        
        for tag in unwanted_tags:
            for element in soup.find_all(tag):
                element.decompose()
        
        # Remove comments
        comments = soup.find_all(string=lambda text: isinstance(text, Comment))
        for comment in comments:
            comment.extract()
        
        # Remove elements with ad-related classes/ids
        ad_patterns = [
            'advertisement', 'ads', 'sidebar', 'related-links',
            'social-share', 'newsletter', 'subscription', 'footer-content'
        ]
        
        for pattern in ad_patterns:
            for element in soup.find_all(attrs={'class': re.compile(pattern, re.I)}):
                element.decompose()
            for element in soup.find_all(attrs={'id': re.compile(pattern, re.I)}):
                element.decompose()
        
        return soup
    
    def extract_mckinsey_content(self, soup: BeautifulSoup, url: str) -> Dict[str, str]:
        """Extract content from McKinsey articles."""
        result = {
            'title': '',
            'author': '',
            'published_date': '',
            'content': ''
        }
        
        # Title extraction
        title_selectors = [
            'h1.article-title',
            'h1[data-module="ArticleTitle"]',
            '.hero-title h1',
            'h1'
        ]
        
        for selector in title_selectors:
            title_elem = soup.select_one(selector)
            if title_elem:
                result['title'] = title_elem.get_text(strip=True)
                break
        
        # Author extraction
        author_selectors = [
            '.author-name',
            '.byline',
            '[data-module="ArticleByline"]',
            '.article-authors'
        ]
        
        authors = []
        for selector in author_selectors:
            author_elems = soup.select(selector)
            for elem in author_elems:
                author_text = elem.get_text(strip=True)
                if author_text and author_text not in authors:
                    authors.append(author_text)
        
        result['author'] = ', '.join(authors[:3])  # Limit to 3 authors
        
        # Date extraction
        date_selectors = [
            'time[datetime]',
            '.publish-date',
            '.article-date'
        ]
        
        for selector in date_selectors:
            date_elem = soup.select_one(selector)
            if date_elem:
                date_text = date_elem.get('datetime') or date_elem.get_text(strip=True)
                result['published_date'] = self.normalize_date(date_text)
                break
        
        # Content extraction
        content_selectors = [
            '.article-body',
            '.content-body',
            '[data-module="ArticleBody"]',
            '.main-content'
        ]
        
        content_parts = []
        for selector in content_selectors:
            content_elem = soup.select_one(selector)
            if content_elem:
                # Extract paragraphs
                paragraphs = content_elem.find_all(['p', 'h2', 'h3', 'h4', 'li'])
                for p in paragraphs:
                    text = p.get_text(strip=True)
                    if text and len(text) > 20:  # Filter out short snippets
                        content_parts.append(text)
                break
        
        result['content'] = '\n\n'.join(content_parts)
        return result
    
    def extract_bcg_content(self, soup: BeautifulSoup, url: str) -> Dict[str, str]:
        """Extract content from BCG articles."""
        result = {
            'title': '',
            'author': '',
            'published_date': '',
            'content': ''
        }
        
        # Title
        title_selectors = ['h1.hero-title', 'h1.page-title', 'h1']
        for selector in title_selectors:
            title_elem = soup.select_one(selector)
            if title_elem:
                result['title'] = title_elem.get_text(strip=True)
                break
        
        # Author
        author_selectors = ['.author', '.byline', '.contributors']
        authors = []
        for selector in author_selectors:
            author_elems = soup.select(selector)
            for elem in author_elems:
                text = elem.get_text(strip=True)
                if text and 'by' not in text.lower():
                    authors.append(text)
        result['author'] = ', '.join(authors[:3])
        
        # Date
        date_selectors = ['time', '.date', '.published-date']
        for selector in date_selectors:
            date_elem = soup.select_one(selector)
            if date_elem:
                date_text = date_elem.get('datetime') or date_elem.get_text(strip=True)
                result['published_date'] = self.normalize_date(date_text)
                break
        
        # Content
        content_selectors = ['.article-content', '.insight-content', '.main-content']
        content_parts = []
        for selector in content_selectors:
            content_elem = soup.select_one(selector)
            if content_elem:
                paragraphs = content_elem.find_all(['p', 'h2', 'h3', 'li'])
                for p in paragraphs:
                    text = p.get_text(strip=True)
                    if text and len(text) > 20:
                        content_parts.append(text)
                break
        
        result['content'] = '\n\n'.join(content_parts)
        return result
    
    def extract_bain_content(self, soup: BeautifulSoup, url: str) -> Dict[str, str]:
        """Extract content from Bain articles."""
        result = {
            'title': '',
            'author': '',
            'published_date': '',
            'content': ''
        }
        
        # Title
        title_selectors = ['h1.insight-title', 'h1.page-header', 'h1']
        for selector in title_selectors:
            title_elem = soup.select_one(selector)
            if title_elem:
                result['title'] = title_elem.get_text(strip=True)
                break
        
        # Author
        author_selectors = ['.insight-authors', '.author-list', '.byline']
        authors = []
        for selector in author_selectors:
            author_elems = soup.select(selector + ' a, ' + selector)
            for elem in author_elems:
                text = elem.get_text(strip=True)
                if text and len(text) < 100:  # Reasonable author name length
                    authors.append(text)
        result['author'] = ', '.join(authors[:3])
        
        # Date
        date_selectors = ['.insight-date', '.publish-date', 'time']
        for selector in date_selectors:
            date_elem = soup.select_one(selector)
            if date_elem:
                date_text = date_elem.get('datetime') or date_elem.get_text(strip=True)
                result['published_date'] = self.normalize_date(date_text)
                break
        
        # Content
        content_selectors = ['.insight-body', '.article-content', '.content-area']
        content_parts = []
        for selector in content_selectors:
            content_elem = soup.select_one(selector)
            if content_elem:
                paragraphs = content_elem.find_all(['p', 'h2', 'h3', 'li'])
                for p in paragraphs:
                    text = p.get_text(strip=True)
                    if text and len(text) > 20:
                        content_parts.append(text)
                break
        
        result['content'] = '\n\n'.join(content_parts)
        return result
    
    def extract_vogue_business_content(self, soup: BeautifulSoup, url: str) -> Dict[str, str]:
        """Extract content from Vogue Business articles."""
        result = {
            'title': '',
            'author': '',
            'published_date': '',
            'content': ''
        }
        
        # Title
        title_selectors = ['h1.ArticleHeaderTitle', 'h1.entry-title', 'h1']
        for selector in title_selectors:
            title_elem = soup.select_one(selector)
            if title_elem:
                result['title'] = title_elem.get_text(strip=True)
                break
        
        # Author
        author_selectors = ['.ArticleHeaderByline', '.byline', '.author-name']
        for selector in author_selectors:
            author_elem = soup.select_one(selector)
            if author_elem:
                result['author'] = author_elem.get_text(strip=True)
                break
        
        # Date
        date_selectors = ['.ArticleHeaderDate time', 'time[datetime]', '.entry-date']
        for selector in date_selectors:
            date_elem = soup.select_one(selector)
            if date_elem:
                date_text = date_elem.get('datetime') or date_elem.get_text(strip=True)
                result['published_date'] = self.normalize_date(date_text)
                break
        
        # Content
        content_selectors = ['.ArticleBodyContent', '.entry-content', '.article-body']
        content_parts = []
        for selector in content_selectors:
            content_elem = soup.select_one(selector)
            if content_elem:
                paragraphs = content_elem.find_all(['p', 'h2', 'h3'])
                for p in paragraphs:
                    text = p.get_text(strip=True)
                    if text and len(text) > 20:
                        content_parts.append(text)
                break
        
        result['content'] = '\n\n'.join(content_parts)
        return result
    
    def normalize_date(self, date_text: str) -> str:
        """Normalize various date formats to ISO format."""
        if not date_text:
            return ''
        
        # Remove common prefixes
        date_text = re.sub(r'^(published|date|on)\s*:?\s*', '', date_text, flags=re.I)
        
        # Try to parse various formats
        import dateutil.parser
        try:
            parsed_date = dateutil.parser.parse(date_text)
            return parsed_date.isoformat()
        except:
            logger.debug(f"Could not parse date: {date_text}")
            return date_text  # Return original if can't parse
    
    def normalize_content(self, content: str) -> str:
        """Clean and normalize extracted content."""
        if not content:
            return ''
        
        # Remove extra whitespace
        content = re.sub(r'\s+', ' ', content)
        
        # Remove URLs
        content = re.sub(r'http[s]?://[^\s]+', '', content)
        
        # Remove email addresses
        content = re.sub(r'\S+@\S+', '', content)
        
        # Fix common issues
        content = content.replace('\u00a0', ' ')  # Non-breaking space
        content = content.replace('\u2013', '-')  # En dash
        content = content.replace('\u2014', '--') # Em dash
        content = content.replace('\u201c', '"')  # Left double quote
        content = content.replace('\u201d', '"')  # Right double quote
        content = content.replace('\u2018', "'")  # Left single quote
        content = content.replace('\u2019', "'")  # Right single quote
        
        # Remove multiple consecutive punctuation
        content = re.sub(r'[.]{3,}', '...', content)
        content = re.sub(r'[-]{2,}', '--', content)
        
        return content.strip()
    
    def assess_content_quality(self, content: str) -> float:
        """Assess the quality of extracted content."""
        if not content:
            return 0.0
        
        score = 0.0
        
        # Word count scoring
        word_count = len(content.split())
        if word_count >= config.ai.min_word_count:
            score += 0.3
        if word_count >= 500:
            score += 0.2
        
        # Readability scoring
        try:
            reading_ease = textstat.flesch_reading_ease(content)
            if reading_ease > 30:  # Reasonably readable
                score += 0.2
        except:
            pass
        
        # Structure scoring
        sentences = content.count('.') + content.count('!') + content.count('?')
        if sentences > 5:
            score += 0.1
        
        # Paragraph scoring
        paragraphs = content.count('\n\n') + 1
        if paragraphs > 3:
            score += 0.1
        
        # Content variety (check for headers, lists, etc.)
        if any(marker in content for marker in [':', '•', '-', '1.', '2.']):
            score += 0.1
        
        return min(score, 1.0)
    
    async def parse_url(self, raw_report: RawReport) -> Optional[ParsedReport]:
        """Enhanced parsing with strict validation."""
        self.stats['urls_processed'] += 1
        logger.debug(f"Parsing {raw_report.url}")
        
        try:
            # Pre-validation: Check if this looks like a category page
            if self.is_category_page(raw_report.url):
                self.stats['urls_rejected_category'] += 1
                logger.debug(f"Rejected category page: {raw_report.url}")
                return None
            
            # Fetch content
            result = await self.fetch_content(raw_report.url)
            if not result or result[0] is None:
                return None
            
            html_content, etag = result
            soup = BeautifulSoup(html_content, 'html.parser')
            
            # Validate required metadata
            has_metadata, metadata_error = self.has_required_metadata(soup, raw_report.url)
            if not has_metadata:
                self.stats['urls_rejected_missing_meta'] += 1
                logger.debug(f"Rejected missing metadata ({metadata_error}): {raw_report.url}")
                return None
            
            # Extract content using Trafilatura first
            extracted = self.extract_content_trafilatura(html_content, raw_report.url)
            
            # Fallback to Readability if Trafilatura fails
            if not extracted:
                extracted = self.extract_content_readability(html_content, raw_report.url)
            
            # Final fallback to legacy extraction
            if not extracted:
                extracted = self.extract_content_legacy(soup, raw_report.url)
            
            if not extracted or not extracted.get('content'):
                logger.warning(f"No content extracted from {raw_report.url}")
                return None
            
            # Validate content quality
            content = extracted['content']
            normalized_content = self.normalize_content(content)
            
            # Strict content validation
            word_count = len(normalized_content.split())
            if word_count < MIN_WORD_COUNT:
                self.stats['urls_rejected_too_short'] += 1
                logger.debug(f"Content too short ({word_count} < {MIN_WORD_COUNT}): {raw_report.url}")
                return None
            
            # Check paragraph structure
            paragraph_count = normalized_content.count('\n\n') + 1
            if paragraph_count < MIN_PARAGRAPH_COUNT:
                self.stats['urls_rejected_too_short'] += 1
                logger.debug(f"Too few paragraphs ({paragraph_count} < {MIN_PARAGRAPH_COUNT}): {raw_report.url}")
                return None
            
            # Check sentence count
            sentence_count = len(re.findall(r'[.!?]+', normalized_content))
            if sentence_count < MIN_SENTENCE_COUNT:
                self.stats['urls_rejected_too_short'] += 1
                logger.debug(f"Too few sentences ({sentence_count} < {MIN_SENTENCE_COUNT}): {raw_report.url}")
                return None
            
            # Quality assessment
            quality_score = self.assess_content_quality(normalized_content)
            if quality_score < config.ai.min_quality_score:
                self.stats['urls_rejected_low_quality'] += 1
                logger.debug(f"Low quality score ({quality_score:.2f}): {raw_report.url}")
                return None
            
            # Validate title
            title = extracted.get('title', '').strip()
            if not title or len(title) < 10:
                logger.warning(f"Invalid title from {raw_report.url}")
                return None
            
            # Create parsed report
            content_hash = compute_content_hash(title, normalized_content)
            
            parsed_report = ParsedReport(
                raw_id=raw_report.id,
                title=title[:500],  # Limit title length
                author=extracted.get('author', '')[:200] if extracted.get('author') else None,
                published_at=self.normalize_date(extracted.get('published_date', '')),
                word_count=word_count,
                content_hash=content_hash,
                content=normalized_content
            )
            
            self.stats['urls_parsed_ok'] += 1
            logger.info(f"Successfully parsed: {raw_report.url} ({word_count} words, quality: {quality_score:.2f})")
            return parsed_report
            
        except Exception as e:
            logger.error(f"Failed to parse {raw_report.url}: {e}")
            return None
    
    def extract_content_legacy(self, soup: BeautifulSoup, url: str) -> Optional[Dict[str, str]]:
        """Legacy content extraction as final fallback."""
        try:
            # Extract title
            title = ""
            title_selectors = ['h1', 'title', '.article-title', '.post-title']
            for selector in title_selectors:
                elem = soup.select_one(selector)
                if elem:
                    title = elem.get_text(strip=True)
                    if len(title) > 10:
                        break
            
            # Extract content
            content_parts = []
            content_selectors = [
                '.article-body', '.content-body', '.post-content',
                '.entry-content', 'article', '.main-content'
            ]
            
            for selector in content_selectors:
                elem = soup.select_one(selector)
                if elem:
                    paragraphs = elem.find_all(['p', 'h2', 'h3', 'h4', 'li'])
                    for p in paragraphs:
                        text = p.get_text(strip=True)
                        if text and len(text) > 20:
                            content_parts.append(text)
                    break
            
            if not content_parts:
                # Fallback: extract all paragraphs
                paragraphs = soup.find_all('p')
                for p in paragraphs:
                    text = p.get_text(strip=True)
                    if text and len(text) > 30:
                        content_parts.append(text)
            
            content = '\n\n'.join(content_parts)
            
            return {
                'title': title,
                'author': '',
                'published_date': '',
                'content': content
            } if content else None
            
        except Exception as e:
            logger.warning(f"Legacy extraction failed for {url}: {e}")
            return None

async def parse_pending_reports(limit: int = 50) -> Dict[str, int]:
    """Enhanced parsing with detailed statistics."""
    logger.info("Starting enhanced content parsing")
    
    # Get pending reports
    pending_reports = raw_reports.get_pending_reports(limit)
    logger.info(f"Found {len(pending_reports)} pending reports")
    
    if not pending_reports:
        return {'processed': 0, 'success': 0, 'failed': 0, 'skipped': 0}
    
    stats = {'processed': 0, 'success': 0, 'failed': 0, 'skipped': 0}
    
    async with ContentParser() as parser:
        for raw_report in pending_reports:
            stats['processed'] += 1
            
            try:
                # Check if already parsed
                existing_parsed = parsed_reports.find_by_raw_id(raw_report.id)
                if existing_parsed:
                    logger.debug(f"Already parsed: {raw_report.url}")
                    raw_reports.update_crawl_status(raw_report.id, 'parsed')
                    stats['skipped'] += 1
                    continue
                
                # Parse the content with enhanced validation
                parsed_report = await parser.parse_url(raw_report)
                
                if parsed_report:
                    # Save parsed content
                    parsed_reports.create_or_update(parsed_report)
                    
                    # Update raw report status
                    raw_reports.update_crawl_status(raw_report.id, 'parsed')
                    
                    stats['success'] += 1
                    logger.info(f"✓ Parsed: {raw_report.url} ({parsed_report.word_count} words)")
                else:
                    # Mark as failed
                    attempts = raw_report.attempts + 1
                    status = 'failed' if attempts >= config.scraping.max_retries else 'error'
                    raw_reports.update_crawl_status(
                        raw_report.id, 
                        status, 
                        attempts=attempts
                    )
                    stats['failed'] += 1
                    logger.debug(f"✗ Failed to parse: {raw_report.url}")
                
                # Rate limiting
                await asyncio.sleep(config.scraping.rate_limit_delay)
                
            except Exception as e:
                logger.error(f"Error processing {raw_report.url}: {e}")
                stats['failed'] += 1
                
                # Update attempts
                attempts = raw_report.attempts + 1
                status = 'error'
                raw_reports.update_crawl_status(raw_report.id, status, attempts=attempts)
        
        # Log comprehensive parsing statistics
        logger.info("Parsing Statistics:")
        logger.info(f"  URLs processed: {parser.stats['urls_processed']}")
        logger.info(f"  URLs parsed successfully: {parser.stats['urls_parsed_ok']}")
        logger.info(f"  URLs rejected (category): {parser.stats['urls_rejected_category']}")
        logger.info(f"  URLs rejected (too short): {parser.stats['urls_rejected_too_short']}")  
        logger.info(f"  URLs rejected (missing meta): {parser.stats['urls_rejected_missing_meta']}")
        logger.info(f"  URLs rejected (low quality): {parser.stats['urls_rejected_low_quality']}")
        
        # Add parser stats to results
        stats.update(parser.stats)
    
    logger.info(f"Parsing complete: {stats['success']}/{stats['processed']} successful")
    return stats

async def main():
    """CLI interface for content parsing."""
    import sys
    
    limit = 50
    if len(sys.argv) > 1:
        try:
            limit = int(sys.argv[1])
        except ValueError:
            logger.error("Invalid limit value. Using default: 50")
    
    try:
        results = await parse_pending_reports(limit)
        
        print("\nParsing Results:")
        print("-" * 30)
        print(f"Processed: {results['processed']}")
        print(f"Success:   {results['success']}")
        print(f"Failed:    {results['failed']}")
        print(f"Skipped:   {results['skipped']}")
        
        return 0 if results['success'] > 0 else 1
        
    except Exception as e:
        logger.error(f"Parsing failed: {e}")
        return 1

if __name__ == '__main__':
    exit_code = asyncio.run(main())
