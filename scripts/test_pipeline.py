#!/usr/bin/env python3
"""
Quick pipeline test script for ReportLab.
Validates that all components can be imported and basic functionality works.
"""

import sys
import asyncio
from pathlib import Path

# Add scripts directory to path for imports
sys.path.insert(0, str(Path(__file__).parent))

def test_imports():
    """Test that all pipeline modules can be imported."""
    print("Testing imports...")
    
    try:
        import config
        print("✓ Config module imported")
    except ImportError as e:
        print(f"✗ Config import failed: {e}")
        return False
    
    try:
        import db_utils
        print("✓ Database utils imported")
    except ImportError as e:
        print(f"✗ Database utils import failed: {e}")
        return False
    
    try:
        import collector
        print("✓ Collector module imported")
    except ImportError as e:
        print(f"✗ Collector import failed: {e}")
        return False
    
    try:
        import parser
        print("✓ Parser module imported")
    except ImportError as e:
        print(f"✗ Parser import failed: {e}")
        return False
    
    try:
        import summarizer
        print("✓ Summarizer module imported")
    except ImportError as e:
        print(f"✗ Summarizer import failed: {e}")
        return False
    
    try:
        import sync_to_reports
        print("✓ Sync module imported")
    except ImportError as e:
        print(f"✗ Sync import failed: {e}")
        return False
    
    try:
        import run_pipeline
        print("✓ Pipeline orchestrator imported")
    except ImportError as e:
        print(f"✗ Pipeline orchestrator import failed: {e}")
        return False
    
    return True

def test_configuration():
    """Test configuration setup."""
    print("\nTesting configuration...")
    
    try:
        from config import config, validate_config, get_all_sources
        
        # Test basic config
        assert config.scraping is not None
        assert config.ai is not None
        assert config.database is not None
        print("✓ Configuration objects created")
        
        # Test sources
        sources = get_all_sources()
        assert len(sources) > 0
        print(f"✓ Found {len(sources)} configured sources: {sources}")
        
        # Test validation
        errors = validate_config()
        print(f"✓ Configuration validation complete ({len(errors)} warnings)")
        
        return True
        
    except Exception as e:
        print(f"✗ Configuration test failed: {e}")
        return False

def test_database():
    """Test database connectivity."""
    print("\nTesting database...")
    
    try:
        from db_utils import DatabaseManager
        
        # Test in-memory database
        db = DatabaseManager(':memory:')
        result = db.execute_query("SELECT 1 as test")
        assert result[0]['test'] == 1
        print("✓ Database connection working")
        
        # Test utility functions
        from db_utils import compute_change_hash, compute_content_hash
        
        hash1 = compute_change_hash("test content")
        assert len(hash1) == 64
        
        hash2 = compute_content_hash("title", "content")
        assert len(hash2) == 12
        
        print("✓ Hash functions working")
        
        return True
        
    except Exception as e:
        print(f"✗ Database test failed: {e}")
        return False

async def test_collector():
    """Test URL collector functionality."""
    print("\nTesting collector...")
    
    try:
        from collector import URLCollector
        
        # Test collector initialization
        async with URLCollector() as collector:
            assert collector.session is not None
            print("✓ Collector initialization working")
        
        return True
        
    except Exception as e:
        print(f"✗ Collector test failed: {e}")
        return False

def test_parser():
    """Test content parser functionality."""
    print("\nTesting parser...")
    
    try:
        from parser import ContentParser
        
        parser = ContentParser()
        
        # Test HTML cleaning
        html = "<html><body><p>Test content</p><script>remove</script></body></html>"
        soup = parser.clean_html(html)
        assert soup.find('p') is not None
        assert soup.find('script') is None
        print("✓ HTML cleaning working")
        
        # Test content normalization
        content = "Test   content\u00a0with\u2013special\u2014chars"
        normalized = parser.normalize_content(content)
        assert "  " not in normalized
        print("✓ Content normalization working")
        
        return True
        
    except Exception as e:
        print(f"✗ Parser test failed: {e}")
        return False

async def test_summarizer():
    """Test summarizer functionality."""
    print("\nTesting summarizer...")
    
    try:
        from summarizer import FallbackSummarizer
        
        summarizer = FallbackSummarizer()
        
        content = """
        This is a test business report about digital transformation.
        
        Key findings:
        1. Technology adoption is increasing
        2. Customer expectations are evolving
        3. Business models need updating
        
        The report concludes that adaptation is essential.
        """
        
        result = await summarizer.summarize_content(content, "Test Report")
        assert result is not None
        assert result.tldr != ""
        assert len(result.takeaways) > 0
        print("✓ Fallback summarizer working")
        
        return True
        
    except Exception as e:
        print(f"✗ Summarizer test failed: {e}")
        return False

def test_sync():
    """Test sync functionality."""
    print("\nTesting sync module...")
    
    try:
        from sync_to_reports import ReportSyncer
        
        syncer = ReportSyncer()
        assert syncer is not None
        print("✓ Report syncer initialization working")
        
        return True
        
    except Exception as e:
        print(f"✗ Sync test failed: {e}")
        return False

async def run_tests():
    """Run all tests."""
    print("ReportLab Pipeline Test Suite")
    print("=" * 40)
    
    tests = [
        ("Imports", test_imports),
        ("Configuration", test_configuration),
        ("Database", test_database),
        ("Collector", test_collector),
        ("Parser", test_parser),
        ("Summarizer", test_summarizer),
        ("Sync", test_sync),
    ]
    
    passed = 0
    failed = 0
    
    for test_name, test_func in tests:
        try:
            if asyncio.iscoroutinefunction(test_func):
                result = await test_func()
            else:
                result = test_func()
            
            if result:
                passed += 1
            else:
                failed += 1
                
        except Exception as e:
            print(f"✗ {test_name} test crashed: {e}")
            failed += 1
    
    print("\n" + "=" * 40)
    print(f"Test Results: {passed} passed, {failed} failed")
    
    if failed == 0:
        print("🎉 All tests passed! Pipeline is ready.")
        return True
    else:
        print("❌ Some tests failed. Please check the errors above.")
        return False

def main():
    """Main test function."""
    try:
        result = asyncio.run(run_tests())
        return 0 if result else 1
    except KeyboardInterrupt:
        print("\nTest interrupted by user")
        return 1
    except Exception as e:
        print(f"Test suite failed: {e}")
        return 1

if __name__ == '__main__':
    exit(main())

