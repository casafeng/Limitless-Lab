"""
Historical data backfill processor for ReportLab.
Processes historical data from consulting firms over the past 12 months.
"""

import asyncio
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any
from dataclasses import dataclass

from config import config, setup_logging
from run_pipeline import run_backfill_pipeline, get_pipeline_health
from db_utils import db_manager, raw_reports

logger = setup_logging('backfill')

@dataclass
class BackfillConfig:
    """Configuration for backfill operations."""
    months_back: int = 12
    sources: Optional[List[str]] = None
    batch_size: int = 50
    delay_between_batches: float = 2.0
    max_retries: int = 3
    cleanup_after: bool = True

class BackfillProcessor:
    """Handles historical data backfill operations."""
    
    def __init__(self, config_obj: BackfillConfig):
        self.config = config_obj
        self.start_time = datetime.now()
        self.processed_sources: Dict[str, Dict[str, Any]] = {}
    
    def get_backfill_date_range(self) -> tuple[datetime, datetime]:
        """Get date range for backfill operation."""
        end_date = datetime.now()
        start_date = end_date - timedelta(days=self.config.months_back * 30)
        return start_date, end_date
    
    def should_process_source(self, source: str) -> bool:
        """Determine if a source should be processed based on existing data."""
        try:
            # Check how many reports we already have for this source
            query = """
                SELECT COUNT(*) as count, 
                       MAX(discovered_at) as latest_discovery
                FROM raw_reports 
                WHERE source = ?
            """
            
            result = db_manager.execute_query(query, (source,))
            
            if not result:
                logger.info(f"No existing data for {source} - full backfill needed")
                return True
            
            count = result[0]['count']
            latest_discovery = result[0]['latest_discovery']
            
            # If we have very few reports, do backfill
            if count < 10:
                logger.info(f"Only {count} reports for {source} - backfill needed")
                return True
            
            # If latest discovery is more than 7 days old, do backfill
            if latest_discovery:
                try:
                    latest_date = datetime.fromisoformat(latest_discovery.replace('Z', '+00:00'))
                    days_old = (datetime.now() - latest_date.replace(tzinfo=None)).days
                    
                    if days_old > 7:
                        logger.info(f"Latest {source} data is {days_old} days old - backfill needed")
                        return True
                except Exception as e:
                    logger.warning(f"Could not parse latest discovery date for {source}: {e}")
                    return True
            
            logger.info(f"{source} has recent data ({count} reports) - skipping backfill")
            return False
            
        except Exception as e:
            logger.error(f"Error checking {source} data: {e}")
            return True  # Default to processing if check fails
    
    def get_sources_to_process(self) -> List[str]:
        """Get list of sources that need backfill processing."""
        if self.config.sources:
            # Use specified sources
            sources = self.config.sources
        else:
            # Use all configured sources
            sources = list(config.scraping.sources.keys())
        
        # Filter sources based on existing data
        sources_to_process = []
        for source in sources:
            if self.should_process_source(source):
                sources_to_process.append(source)
        
        logger.info(f"Sources selected for backfill: {sources_to_process}")
        return sources_to_process
    
    async def process_source_batch(self, sources: List[str]) -> Dict[str, Any]:
        """Process a batch of sources."""
        logger.info(f"Processing batch: {sources}")
        
        try:
            results = await run_backfill_pipeline(sources)
            
            # Track results per source
            for source in sources:
                if source not in self.processed_sources:
                    self.processed_sources[source] = {
                        'attempts': 0,
                        'success': False,
                        'last_error': None,
                        'reports_added': 0
                    }
                
                self.processed_sources[source]['attempts'] += 1
                
                # Extract source-specific results if available
                stage_details = results.get('stage_details', [])
                for stage in stage_details:
                    if stage['stage'] == 'URL Collection' and 'source_details' in stage['details']:
                        source_result = stage['details']['source_details'].get(source, {})
                        new_reports = source_result.get('new', 0)
                        self.processed_sources[source]['reports_added'] += new_reports
                
                # Mark as successful if pipeline completed reasonably well
                successful_stages = results.get('successful_stages', 0)
                total_stages = results.get('stages', 0)
                if successful_stages >= total_stages * 0.7:  # 70% success rate
                    self.processed_sources[source]['success'] = True
            
            return results
            
        except Exception as e:
            logger.error(f"Batch processing failed: {e}")
            
            # Mark sources as failed
            for source in sources:
                if source not in self.processed_sources:
                    self.processed_sources[source] = {
                        'attempts': 0,
                        'success': False,
                        'last_error': None,
                        'reports_added': 0
                    }
                
                self.processed_sources[source]['attempts'] += 1
                self.processed_sources[source]['last_error'] = str(e)
            
            return {'successful_stages': 0, 'stages': 4, 'error': str(e)}
    
    async def run_backfill(self) -> Dict[str, Any]:
        """Run complete backfill process."""
        logger.info("Starting historical data backfill")
        
        start_date, end_date = self.get_backfill_date_range()
        logger.info(f"Backfill date range: {start_date.date()} to {end_date.date()}")
        
        # Get sources to process
        sources_to_process = self.get_sources_to_process()
        
        if not sources_to_process:
            logger.info("No sources need backfill processing")
            return {
                'total_sources': 0,
                'processed_sources': 0,
                'successful_sources': 0,
                'failed_sources': 0,
                'duration_seconds': 0,
                'message': 'No backfill needed'
            }
        
        # Process sources in batches
        batch_size = min(self.config.batch_size, len(sources_to_process))
        batches = [
            sources_to_process[i:i + batch_size] 
            for i in range(0, len(sources_to_process), batch_size)
        ]
        
        logger.info(f"Processing {len(sources_to_process)} sources in {len(batches)} batches")
        
        total_successful = 0
        total_failed = 0
        
        for i, batch in enumerate(batches):
            logger.info(f"Processing batch {i + 1}/{len(batches)}: {batch}")
            
            # Process batch with retry logic
            batch_success = False
            for attempt in range(self.config.max_retries):
                try:
                    await self.process_source_batch(batch)
                    batch_success = True
                    break
                except Exception as e:
                    logger.error(f"Batch {i + 1} attempt {attempt + 1} failed: {e}")
                    if attempt < self.config.max_retries - 1:
                        logger.info(f"Retrying in {self.config.delay_between_batches} seconds...")
                        await asyncio.sleep(self.config.delay_between_batches)
            
            if batch_success:
                total_successful += len(batch)
            else:
                total_failed += len(batch)
            
            # Delay between batches to avoid overwhelming servers
            if i < len(batches) - 1:
                logger.info(f"Waiting {self.config.delay_between_batches}s before next batch...")
                await asyncio.sleep(self.config.delay_between_batches)
        
        # Calculate final statistics
        duration = (datetime.now() - self.start_time).total_seconds()
        
        # Count successful sources
        successful_sources = sum(1 for s in self.processed_sources.values() if s['success'])
        failed_sources = len(self.processed_sources) - successful_sources
        total_reports_added = sum(s['reports_added'] for s in self.processed_sources.values())
        
        results = {
            'total_sources': len(sources_to_process),
            'processed_sources': len(self.processed_sources),
            'successful_sources': successful_sources,
            'failed_sources': failed_sources,
            'total_reports_added': total_reports_added,
            'duration_seconds': duration,
            'source_details': self.processed_sources
        }
        
        logger.info(f"Backfill completed: {results}")
        
        # Optional cleanup
        if self.config.cleanup_after:
            await self.cleanup_failed_attempts()
        
        return results
    
    async def cleanup_failed_attempts(self):
        """Clean up failed attempts and duplicate data."""
        logger.info("Cleaning up failed backfill attempts")
        
        try:
            # Clean up raw reports with too many failed attempts
            cleanup_query = """
                DELETE FROM raw_reports 
                WHERE attempts >= ? 
                AND status IN ('failed', 'error')
                AND last_crawled_at < ?
            """
            
            cutoff_date = (datetime.now() - timedelta(hours=1)).isoformat()
            result = db_manager.execute_update(cleanup_query, (self.config.max_retries, cutoff_date))
            
            logger.info(f"Cleaned up {result} failed raw reports")
            
        except Exception as e:
            logger.error(f"Cleanup failed: {e}")

def validate_backfill_environment() -> List[str]:
    """Validate environment is ready for backfill."""
    errors = []
    
    # Check database connectivity
    try:
        db_manager.execute_query("SELECT 1")
    except Exception as e:
        errors.append(f"Database connection failed: {e}")
    
    # Check configuration
    if not config.scraping.sources:
        errors.append("No sources configured for scraping")
    
    # Check AI configuration (optional but recommended)
    if not config.ai.openai_api_key:
        errors.append("OpenAI API key not configured - AI summarization will be disabled")
    
    # Check disk space (simplified)
    import shutil
    try:
        free_space_gb = shutil.disk_usage(config.logs_dir).free / (1024**3)
        if free_space_gb < 1:  # Less than 1GB free
            errors.append(f"Low disk space: {free_space_gb:.1f}GB free")
    except:
        pass  # Skip if can't check
    
    return errors

async def run_backfill(months_back: int = 12, sources: Optional[List[str]] = None,
                      cleanup: bool = True) -> Dict[str, Any]:
    """Main function to run historical backfill."""
    
    # Validate environment
    validation_errors = validate_backfill_environment()
    if validation_errors:
        logger.error("Environment validation failed:")
        for error in validation_errors:
            logger.error(f"  - {error}")
        
        return {
            'success': False,
            'errors': validation_errors,
            'message': 'Environment validation failed'
        }
    
    # Create backfill configuration
    backfill_config = BackfillConfig(
        months_back=months_back,
        sources=sources,
        cleanup_after=cleanup,
        batch_size=2,  # Conservative batch size for backfill
        delay_between_batches=3.0  # Longer delays for backfill
    )
    
    # Run backfill
    processor = BackfillProcessor(backfill_config)
    
    try:
        results = await processor.run_backfill()
        results['success'] = True
        return results
        
    except Exception as e:
        logger.error(f"Backfill failed: {e}")
        return {
            'success': False,
            'error': str(e),
            'message': 'Backfill process failed'
        }

async def main():
    """CLI interface for backfill operations."""
    import sys
    
    # Parse command line arguments
    months_back = 12
    sources = None
    cleanup = True
    check_only = False
    
    for arg in sys.argv[1:]:
        if arg.startswith('--months='):
            try:
                months_back = int(arg.split('=')[1])
            except ValueError:
                logger.error("Invalid months value")
                return 1
        elif arg.startswith('--sources='):
            sources = arg.split('=')[1].split(',')
        elif arg == '--no-cleanup':
            cleanup = False
        elif arg == '--check':
            check_only = True
        elif arg == '--health':
            # Show pipeline health
            health = get_pipeline_health()
            
            print("\nPipeline Health Status:")
            print("-" * 40)
            print(f"Status: {health['pipeline_health']}")
            print(f"Total Reports: {health.get('total_final_reports', 0)}")
            print(f"Conversion Rate: {health.get('conversion_rate', 0):.1f}%")
            
            if health['pipeline_health'] != 'healthy':
                print("\nRecommended action: Run backfill to improve pipeline health")
            
            return 0
    
    if check_only:
        # Just check what would be processed
        config_obj = BackfillConfig(months_back=months_back, sources=sources)
        processor = BackfillProcessor(config_obj)
        
        sources_to_process = processor.get_sources_to_process()
        
        print("\nBackfill Analysis:")
        print("-" * 30)
        print(f"Time range: {months_back} months back")
        print(f"Sources to process: {len(sources_to_process)}")
        
        for source in sources_to_process:
            print(f"  - {source}")
        
        if not sources_to_process:
            print("No sources need backfill processing")
        
        return 0
    
    # Run backfill
    try:
        results = await run_backfill(months_back, sources, cleanup)
        
        if results['success']:
            print("\nBackfill Results:")
            print("-" * 40)
            print(f"Duration: {results['duration_seconds']:.1f} seconds")
            print(f"Sources processed: {results['processed_sources']}")
            print(f"Successful: {results['successful_sources']}")
            print(f"Failed: {results['failed_sources']}")
            print(f"Reports added: {results['total_reports_added']}")
            
            return 0 if results['failed_sources'] == 0 else 1
        else:
            print(f"Backfill failed: {results['message']}")
            if 'errors' in results:
                for error in results['errors']:
                    print(f"  - {error}")
            
            return 1
        
    except Exception as e:
        logger.error(f"Backfill execution failed: {e}")
        print(f"Error: {e}")
        return 1

if __name__ == '__main__':
    exit_code = asyncio.run(main())

