"""
Integration tests for ReportLab pipeline.
"""

import pytest
import asyncio
from unittest.mock import Mock, patch, AsyncMock

from config import config
from db_utils import DatabaseManager, compute_change_hash, compute_content_hash
from collector import URLCollector
from parser import ContentParser
from summarizer import FallbackSummarizer

class TestDatabaseIntegration:
    """Test database operations."""
    
    @pytest.fixture
    def test_db(self):
        """Create test database manager."""
        return DatabaseManager(':memory:')  # In-memory SQLite for testing
    
    def test_database_connection(self, test_db):
        """Test database connectivity."""
        result = test_db.execute_query("SELECT 1 as test")
        assert result[0]['test'] == 1
    
    def test_change_hash_computation(self):
        """Test hash computation functions."""
        content = "This is test content"
        hash1 = compute_change_hash(content)
        hash2 = compute_change_hash(content)
        
        assert hash1 == hash2
        assert len(hash1) == 64  # SHA256 hex length
        
        # Different content should produce different hash
        hash3 = compute_change_hash("Different content")
        assert hash1 != hash3
    
    def test_content_hash_computation(self):
        """Test content hash computation."""
        title = "Test Title"
        content = "Test content for hashing"
        
        hash1 = compute_content_hash(title, content)
        hash2 = compute_content_hash(title, content)
        
        assert hash1 == hash2
        assert len(hash1) == 12  # Truncated hash

class TestCollectorIntegration:
    """Test URL collection functionality."""
    
    @pytest.mark.asyncio
    async def test_url_collector_initialization(self):
        """Test URL collector can be initialized."""
        async with URLCollector() as collector:
            assert collector.session is not None
            assert collector.collected_urls == set()
    
    def test_url_validation(self):
        """Test URL validation methods."""
        collector = URLCollector()
        
        # Test McKinsey URL validation
        valid_mckinsey = "https://www.mckinsey.com/insights/test-article"
        invalid_mckinsey = "https://www.mckinsey.com/careers/test"
        
        assert collector._is_valid_mckinsey_url(valid_mckinsey)
        assert not collector._is_valid_mckinsey_url(invalid_mckinsey)
    
    @pytest.mark.asyncio
    async def test_fetch_page_error_handling(self):
        """Test fetch page with mocked responses."""
        with patch('aiohttp.ClientSession') as mock_session:
            # Mock a successful response
            mock_response = AsyncMock()
            mock_response.status = 200
            mock_response.text = AsyncMock(return_value="<html>Test content</html>")
            
            mock_session.return_value.__aenter__.return_value.get.return_value.__aenter__.return_value = mock_response
            
            async with URLCollector() as collector:
                result = await collector.fetch_page("https://example.com")
                assert result == "<html>Test content</html>"

class TestParserIntegration:
    """Test content parsing functionality."""
    
    def test_html_cleaning(self):
        """Test HTML cleaning functionality."""
        parser = ContentParser()
        
        html_content = """
        <html>
            <head><title>Test</title></head>
            <body>
                <nav>Navigation</nav>
                <article>
                    <h1>Main Title</h1>
                    <p>Important content here.</p>
                    <script>alert('remove me');</script>
                </article>
                <aside>Sidebar content</aside>
            </body>
        </html>
        """
        
        soup = parser.clean_html(html_content)
        
        # Check that unwanted elements are removed
        assert soup.find('script') is None
        assert soup.find('nav') is None
        
        # Check that content is preserved
        assert soup.find('h1') is not None
        assert soup.find('p') is not None
    
    def test_content_normalization(self):
        """Test content normalization."""
        parser = ContentParser()
        
        raw_content = "This   has  extra    spaces.\u00a0And\u2013special\u2014chars."
        normalized = parser.normalize_content(raw_content)
        
        assert "  " not in normalized  # No double spaces
        assert "\u00a0" not in normalized  # No non-breaking spaces
        assert "\u2013" not in normalized  # No en-dash
        assert "\u2014" not in normalized  # No em-dash
    
    def test_quality_assessment(self):
        """Test content quality assessment."""
        parser = ContentParser()
        
        # Good quality content
        good_content = """
        This is a well-structured business article with multiple paragraphs.
        
        It contains valuable insights about consulting and business strategies.
        The content is comprehensive and provides actionable recommendations.
        
        Key findings include:
        - Strategic alignment improves performance
        - Data-driven decisions increase ROI
        - Customer focus drives growth
        
        These insights are based on extensive research and analysis.
        """
        
        good_score = parser.assess_content_quality(good_content)
        assert good_score > 0.5
        
        # Poor quality content
        poor_content = "Short text."
        poor_score = parser.assess_content_quality(poor_content)
        assert poor_score < good_score

class TestSummarizerIntegration:
    """Test summarization functionality."""
    
    @pytest.mark.asyncio
    async def test_fallback_summarizer(self):
        """Test fallback summarizer functionality."""
        summarizer = FallbackSummarizer()
        
        content = """
        This is a comprehensive business report about digital transformation in consulting.
        
        Key findings include:
        1. 75% of firms are adopting AI technologies
        2. Client expectations are rapidly evolving
        3. Traditional models need updating
        
        "The future belongs to adaptive organizations," said one expert.
        
        The report concludes that consulting firms must embrace change to remain competitive.
        """
        
        result = await summarizer.summarize_content(content, "Digital Transformation Report")
        
        assert result is not None
        assert result.tldr != ""
        assert len(result.takeaways) > 0
        assert len(result.tags) > 0
        assert result.quality_score > 0

class TestPipelineFlow:
    """Test end-to-end pipeline flow with mocked data."""
    
    @pytest.fixture
    def mock_raw_report(self):
        """Create mock raw report data."""
        from db_utils import RawReport, now_iso
        
        return RawReport(
            id=1,
            url="https://www.mckinsey.com/insights/test-article",
            source="McKinsey",
            discovered_at=now_iso(),
            status="new"
        )
    
    @pytest.fixture
    def mock_parsed_report(self):
        """Create mock parsed report data."""
        from db_utils import ParsedReport
        
        content = "This is test content for a consulting report about digital transformation."
        
        return ParsedReport(
            id=1,
            raw_id=1,
            title="Digital Transformation in Consulting",
            author="Test Author",
            word_count=len(content.split()),
            content_hash=compute_content_hash("Test Title", content),
            content=content
        )
    
    @pytest.mark.asyncio
    async def test_pipeline_data_flow(self, mock_raw_report, mock_parsed_report):
        """Test data flow between pipeline stages."""
        
        # Test that parsed report can be created from raw report
        assert mock_parsed_report.raw_id == mock_raw_report.id
        
        # Test content hash generation
        assert mock_parsed_report.content_hash is not None
        assert len(mock_parsed_report.content_hash) > 0
        
        # Test summarization with fallback
        summarizer = FallbackSummarizer()
        summary_result = await summarizer.summarize_content(
            mock_parsed_report.content,
            mock_parsed_report.title
        )
        
        assert summary_result is not None
        assert summary_result.tldr != ""
        assert len(summary_result.takeaways) > 0

if __name__ == '__main__':
    # Run tests with asyncio support
    pytest.main([__file__, '-v'])

