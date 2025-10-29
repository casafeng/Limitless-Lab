"""
Tests for configuration management.
"""

import pytest
import os
from pathlib import Path

from config import (
    DatabaseConfig, ScrapingConfig, AIConfig, PipelineConfig,
    setup_logging, get_all_sources, validate_config
)

class TestDatabaseConfig:
    """Test database configuration."""
    
    def test_default_config(self):
        """Test default database configuration."""
        config = DatabaseConfig()
        
        assert config.sqlite_url is not None
        assert 'reports.db' in config.sqlite_url
    
    def test_env_overrides(self, monkeypatch):
        """Test environment variable overrides."""
        monkeypatch.setenv('SQLITE_URL', 'file:test.db')
        monkeypatch.setenv('POSTGRES_URL', 'postgres://test')
        
        config = DatabaseConfig()
        
        assert config.sqlite_url == 'file:test.db'
        assert config.postgres_url == 'postgres://test'

class TestScrapingConfig:
    """Test scraping configuration."""
    
    def test_default_sources(self):
        """Test default source configuration."""
        config = ScrapingConfig()
        
        assert 'McKinsey' in config.sources
        assert 'BCG' in config.sources
        assert 'Bain' in config.sources
        assert 'Vogue Business' in config.sources
        
        # Check source structure
        mckinsey = config.sources['McKinsey']
        assert 'base_url' in mckinsey
        assert 'insights_url' in mckinsey
        assert 'selector' in mckinsey
    
    def test_rate_limiting(self):
        """Test rate limiting configuration."""
        config = ScrapingConfig()
        
        assert config.rate_limit_delay > 0
        assert config.request_timeout > 0
        assert config.max_retries > 0

class TestAIConfig:
    """Test AI configuration."""
    
    def test_model_settings(self):
        """Test AI model settings."""
        config = AIConfig()
        
        assert config.model is not None
        assert config.max_tokens > 0
        assert 0 <= config.temperature <= 2
    
    def test_quality_thresholds(self):
        """Test quality threshold settings."""
        config = AIConfig()
        
        assert 0 <= config.min_quality_score <= 1
        assert config.min_word_count > 0
        assert config.max_word_count > config.min_word_count

class TestPipelineConfig:
    """Test main pipeline configuration."""
    
    def test_directory_creation(self):
        """Test that required directories are created."""
        config = PipelineConfig()
        
        assert config.logs_dir.exists()
        assert config.data_dir.exists()
    
    def test_component_configs(self):
        """Test that component configs are initialized."""
        config = PipelineConfig()
        
        assert isinstance(config.database, DatabaseConfig)
        assert isinstance(config.scraping, ScrapingConfig)
        assert isinstance(config.ai, AIConfig)

class TestLogging:
    """Test logging setup."""
    
    def test_logger_creation(self):
        """Test logger creation."""
        logger = setup_logging('test')
        
        assert logger is not None
        assert logger.name == 'test'
    
    def test_log_levels(self):
        """Test different log levels."""
        import logging
        
        logger = setup_logging('test', level='DEBUG')
        assert logger.level <= logging.DEBUG
        
        logger = setup_logging('test', level='INFO')
        assert logger.level <= logging.INFO

class TestUtilityFunctions:
    """Test utility functions."""
    
    def test_get_all_sources(self):
        """Test getting all configured sources."""
        sources = get_all_sources()
        
        assert isinstance(sources, list)
        assert len(sources) > 0
        assert 'McKinsey' in sources
    
    def test_validate_config(self):
        """Test configuration validation."""
        errors = validate_config()
        
        assert isinstance(errors, list)
        # Should have minimal errors with default config

if __name__ == '__main__':
    pytest.main([__file__])

