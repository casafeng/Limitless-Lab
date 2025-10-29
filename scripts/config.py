"""
Configuration management for ReportLab Python pipeline.
Handles environment variables, logging setup, and pipeline settings.
"""

import os
import logging
from pathlib import Path
from typing import Dict, List, Optional
from dataclasses import dataclass, field
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

@dataclass
class DatabaseConfig:
    """Database connection configuration."""
    sqlite_url: str = field(default_factory=lambda: os.getenv('SQLITE_URL', 'file:../data/reports.db'))
    postgres_url: Optional[str] = field(default_factory=lambda: os.getenv('POSTGRES_URL'))
    supabase_url: Optional[str] = field(default_factory=lambda: os.getenv('SUPABASE_URL'))
    supabase_key: Optional[str] = field(default_factory=lambda: os.getenv('SUPABASE_SERVICE_KEY'))

@dataclass  
class ScrapingConfig:
    """Web scraping configuration."""
    user_agent: str = "ReportLab/1.0 (+https://github.com/your-org/reportlab)"
    request_timeout: int = 30
    max_retries: int = 3
    retry_delay: float = 1.0
    concurrent_requests: int = 5
    rate_limit_delay: float = 1.0
    
    # Firm-specific settings
    sources: Dict[str, Dict[str, str]] = field(default_factory=lambda: {
        'McKinsey': {
            'base_url': 'https://www.mckinsey.com',
            'insights_url': 'https://www.mckinsey.com/insights',
            'selector': '.insights-list-item'
        },
        'BCG': {
            'base_url': 'https://www.bcg.com', 
            'insights_url': 'https://www.bcg.com/insights',
            'selector': '.insight-item'
        },
        'Bain': {
            'base_url': 'https://www.bain.com',
            'insights_url': 'https://www.bain.com/insights',
            'selector': '.insight-card'
        },
        'Vogue Business': {
            'base_url': 'https://www.voguebusiness.com',
            'insights_url': 'https://www.voguebusiness.com/story',
            'selector': '.story-item'
        }
    })

@dataclass
class AIConfig:
    """AI/LLM configuration for summarization."""
    openai_api_key: str = field(default_factory=lambda: os.getenv('OPENAI_API_KEY', ''))
    model: str = 'gpt-4o-mini'
    max_tokens: int = 1000
    temperature: float = 0.3
    
    # Content processing
    min_word_count: int = 100
    max_word_count: int = 10000
    chunk_size: int = 4000
    overlap: int = 200
    
    # Quality thresholds
    min_quality_score: float = 0.5
    max_summary_length: int = 500

@dataclass
class PipelineConfig:
    """Main pipeline configuration."""
    # Paths
    base_dir: Path = field(default_factory=lambda: Path(__file__).parent)
    logs_dir: Path = field(default_factory=lambda: Path(__file__).parent / 'logs')
    data_dir: Path = field(default_factory=lambda: Path(__file__).parent.parent / 'data')
    
    # Processing settings
    batch_size: int = 10
    max_workers: int = 4
    processing_timeout: int = 300  # 5 minutes
    
    # Backfill settings  
    backfill_months: int = 12
    incremental_days: int = 7
    
    # Logging
    log_level: str = field(default_factory=lambda: os.getenv('LOG_LEVEL', 'INFO'))
    log_format: str = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    
    # Component configs
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    scraping: ScrapingConfig = field(default_factory=ScrapingConfig)
    ai: AIConfig = field(default_factory=AIConfig)
    
    def __post_init__(self):
        """Ensure directories exist and validate config."""
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        
        # Validate required settings
        if not self.ai.openai_api_key:
            logging.warning("OPENAI_API_KEY not set - AI summarization will be disabled")

# Global config instance
config = PipelineConfig()

def setup_logging(name: str = 'reportlab-pipeline') -> logging.Logger:
    """Set up structured logging for pipeline components."""
    
    # Create logger
    logger = logging.getLogger(name)
    logger.setLevel(getattr(logging, config.log_level.upper()))
    
    # Remove existing handlers
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
    
    # Create formatters
    formatter = logging.Formatter(config.log_format)
    
    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)
    
    # File handler
    log_file = config.logs_dir / f'{name}.log'
    file_handler = logging.FileHandler(log_file)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    
    # Prevent duplicate logs
    logger.propagate = False
    
    return logger

def get_source_urls(source_name: str) -> Optional[Dict[str, str]]:
    """Get URLs and selectors for a specific source."""
    return config.scraping.sources.get(source_name)

def get_all_sources() -> List[str]:
    """Get list of all configured sources."""
    return list(config.scraping.sources.keys())

def validate_config() -> List[str]:
    """Validate configuration and return any errors."""
    errors = []
    
    # Check database config
    if not config.database.sqlite_url and not config.database.postgres_url:
        errors.append("No database URL configured")
    
    # Check AI config for summarization
    if not config.ai.openai_api_key:
        errors.append("OpenAI API key not configured - summarization will be disabled")
    
    # Check required directories
    if not config.logs_dir.exists():
        errors.append(f"Logs directory does not exist: {config.logs_dir}")
    
    return errors

if __name__ == '__main__':
    # Quick config validation
    errors = validate_config()
    if errors:
        print("Configuration errors:")
        for error in errors:
            print(f"  - {error}")
    else:
        print("Configuration is valid!")
        print(f"Sources configured: {', '.join(get_all_sources())}")
        print(f"Logs directory: {config.logs_dir}")
        print(f"Data directory: {config.data_dir}")

