"""
Main pipeline orchestrator for ReportLab.
Coordinates all stages: collection → parsing → summarization → sync.
"""

import asyncio
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any
from dataclasses import dataclass
import json

from config import config, setup_logging
from collector import collect_urls
from parser import parse_pending_reports
from summarizer import summarize_parsed_reports
from sync_to_reports import sync_to_reports, ReportSyncer

logger = setup_logging('pipeline')

@dataclass
class PipelineStats:
    """Container for pipeline execution statistics."""
    stage: str
    start_time: datetime
    end_time: Optional[datetime] = None
    duration_seconds: float = 0.0
    success: bool = False
    error: Optional[str] = None
    details: Dict[str, Any] = None
    
    def __post_init__(self):
        if self.details is None:
            self.details = {}
    
    def finish(self, success: bool = True, error: Optional[str] = None, **details):
        """Mark stage as finished."""
        self.end_time = datetime.now()
        self.duration_seconds = (self.end_time - self.start_time).total_seconds()
        self.success = success
        self.error = error
        if details:
            self.details.update(details)

class PipelineOrchestrator:
    """Orchestrates the complete ReportLab pipeline."""
    
    def __init__(self):
        self.stats: List[PipelineStats] = []
        self.total_start_time = datetime.now()
        self.pipeline_id = f"pipeline_{int(time.time())}"
    
    def log_stage_start(self, stage: str) -> PipelineStats:
        """Log the start of a pipeline stage."""
        logger.info(f"Starting stage: {stage}")
        stat = PipelineStats(stage=stage, start_time=datetime.now())
        self.stats.append(stat)
        return stat
    
    def log_stage_complete(self, stat: PipelineStats, success: bool = True, 
                          error: Optional[str] = None, **details):
        """Log the completion of a pipeline stage."""
        stat.finish(success=success, error=error, **details)
        
        if success:
            logger.info(f"Stage '{stat.stage}' completed in {stat.duration_seconds:.1f}s")
        else:
            logger.error(f"Stage '{stat.stage}' failed after {stat.duration_seconds:.1f}s: {error}")
        
        if stat.details:
            logger.info(f"Stage details: {stat.details}")
    
    async def run_collection_stage(self, sources: Optional[List[str]] = None) -> Dict[str, Any]:
        """Run URL collection stage."""
        stat = self.log_stage_start("URL Collection")
        
        try:
            results = await collect_urls(sources)
            
            # Calculate totals
            total_new = sum(r.get('new', 0) for r in results.values())
            total_updated = sum(r.get('updated', 0) for r in results.values())
            total_duplicates = sum(r.get('duplicates', 0) for r in results.values())
            
            stage_results = {
                'sources_processed': len(results),
                'new_urls': total_new,
                'updated_urls': total_updated,
                'duplicate_urls': total_duplicates,
                'source_details': results
            }
            
            success = total_new > 0 or total_updated > 0
            self.log_stage_complete(stat, success=success, **stage_results)
            
            return stage_results
            
        except Exception as e:
            self.log_stage_complete(stat, success=False, error=str(e))
            raise
    
    async def run_parsing_stage(self, limit: int = 100) -> Dict[str, Any]:
        """Run content parsing stage."""
        stat = self.log_stage_start("Content Parsing")
        
        try:
            results = await parse_pending_reports(limit)
            
            success = results['success'] > 0
            self.log_stage_complete(stat, success=success, **results)
            
            return results
            
        except Exception as e:
            self.log_stage_complete(stat, success=False, error=str(e))
            raise
    
    async def run_summarization_stage(self, limit: int = 50) -> Dict[str, Any]:
        """Run AI summarization stage."""
        stat = self.log_stage_start("AI Summarization")
        
        try:
            results = await summarize_parsed_reports(limit)
            
            success = results['success'] > 0
            self.log_stage_complete(stat, success=success, **results)
            
            return results
            
        except Exception as e:
            self.log_stage_complete(stat, success=False, error=str(e))
            raise
    
    def run_sync_stage(self, limit: int = 100, cleanup: bool = False) -> Dict[str, Any]:
        """Run sync to reports stage."""
        stat = self.log_stage_start("Report Sync")
        
        try:
            results = sync_to_reports(limit, cleanup)
            
            success = results['synced'] > 0
            self.log_stage_complete(stat, success=success, **results)
            
            return results
            
        except Exception as e:
            self.log_stage_complete(stat, success=False, error=str(e))
            raise
    
    def get_pipeline_summary(self) -> Dict[str, Any]:
        """Get complete pipeline execution summary."""
        total_duration = (datetime.now() - self.total_start_time).total_seconds()
        
        summary = {
            'pipeline_id': self.pipeline_id,
            'start_time': self.total_start_time.isoformat(),
            'total_duration_seconds': total_duration,
            'stages': len(self.stats),
            'successful_stages': sum(1 for s in self.stats if s.success),
            'failed_stages': sum(1 for s in self.stats if not s.success),
            'stage_details': []
        }
        
        for stat in self.stats:
            stage_detail = {
                'stage': stat.stage,
                'duration_seconds': stat.duration_seconds,
                'success': stat.success,
                'error': stat.error,
                'details': stat.details
            }
            summary['stage_details'].append(stage_detail)
        
        return summary
    
    def save_pipeline_log(self) -> str:
        """Save pipeline execution log to file."""
        log_file = config.logs_dir / f"{self.pipeline_id}.json"
        
        try:
            summary = self.get_pipeline_summary()
            
            with open(log_file, 'w') as f:
                json.dump(summary, f, indent=2, default=str)
            
            logger.info(f"Pipeline log saved to {log_file}")
            return str(log_file)
            
        except Exception as e:
            logger.error(f"Failed to save pipeline log: {e}")
            return ""

class PipelineConfig:
    """Configuration for pipeline execution."""
    
    def __init__(self):
        self.sources: Optional[List[str]] = None
        self.collection_enabled: bool = True
        self.parsing_enabled: bool = True
        self.summarization_enabled: bool = True
        self.sync_enabled: bool = True
        self.cleanup_enabled: bool = False
        
        # Limits
        self.parsing_limit: int = 100
        self.summarization_limit: int = 50
        self.sync_limit: int = 100
        
        # Options
        self.fail_fast: bool = False  # Stop on first stage failure
        self.dry_run: bool = False    # Log what would be done without doing it

async def run_full_pipeline(pipeline_config: Optional[PipelineConfig] = None) -> Dict[str, Any]:
    """Run the complete ReportLab pipeline."""
    if pipeline_config is None:
        pipeline_config = PipelineConfig()
    
    orchestrator = PipelineOrchestrator()
    logger.info(f"Starting full pipeline: {orchestrator.pipeline_id}")
    
    try:
        # Stage 1: URL Collection
        if pipeline_config.collection_enabled:
            try:
                collection_results = await orchestrator.run_collection_stage(pipeline_config.sources)
                
                if collection_results['new_urls'] == 0 and collection_results['updated_urls'] == 0:
                    logger.warning("No new URLs collected - pipeline may have limited new content")
                
            except Exception as e:
                if pipeline_config.fail_fast:
                    raise
                logger.error(f"Collection stage failed, continuing: {e}")
        
        # Stage 2: Content Parsing
        if pipeline_config.parsing_enabled:
            try:
                parsing_results = await orchestrator.run_parsing_stage(pipeline_config.parsing_limit)
                
                if parsing_results['success'] == 0:
                    logger.warning("No content successfully parsed")
                
            except Exception as e:
                if pipeline_config.fail_fast:
                    raise
                logger.error(f"Parsing stage failed, continuing: {e}")
        
        # Stage 3: AI Summarization
        if pipeline_config.summarization_enabled:
            try:
                summarization_results = await orchestrator.run_summarization_stage(
                    pipeline_config.summarization_limit
                )
                
                if summarization_results['success'] == 0:
                    logger.warning("No content successfully summarized")
                
            except Exception as e:
                if pipeline_config.fail_fast:
                    raise
                logger.error(f"Summarization stage failed, continuing: {e}")
        
        # Stage 4: Sync to Reports
        if pipeline_config.sync_enabled:
            try:
                sync_results = orchestrator.run_sync_stage(
                    pipeline_config.sync_limit, 
                    pipeline_config.cleanup_enabled
                )
                
                if sync_results['synced'] == 0:
                    logger.warning("No reports successfully synced")
                
            except Exception as e:
                if pipeline_config.fail_fast:
                    raise
                logger.error(f"Sync stage failed, continuing: {e}")
        
        # Get final summary
        summary = orchestrator.get_pipeline_summary()
        
        # Save execution log
        log_file = orchestrator.save_pipeline_log()
        summary['log_file'] = log_file
        
        # Log final results
        successful_stages = summary['successful_stages']
        total_stages = summary['stages']
        
        logger.info(f"Pipeline completed: {successful_stages}/{total_stages} stages successful")
        logger.info(f"Total duration: {summary['total_duration_seconds']:.1f} seconds")
        
        return summary
        
    except Exception as e:
        logger.error(f"Pipeline failed: {e}")
        
        # Still save what we have
        summary = orchestrator.get_pipeline_summary()
        orchestrator.save_pipeline_log()
        
        raise

async def run_incremental_pipeline() -> Dict[str, Any]:
    """Run incremental pipeline for regular updates."""
    logger.info("Running incremental pipeline")
    
    config_obj = PipelineConfig()
    config_obj.parsing_limit = 50      # Smaller batches for incremental
    config_obj.summarization_limit = 25
    config_obj.sync_limit = 50
    config_obj.cleanup_enabled = True  # Clean up old data
    
    return await run_full_pipeline(config_obj)

async def run_backfill_pipeline(sources: Optional[List[str]] = None) -> Dict[str, Any]:
    """Run backfill pipeline for historical data."""
    logger.info("Running backfill pipeline")
    
    config_obj = PipelineConfig()
    config_obj.sources = sources
    config_obj.parsing_limit = 200     # Larger batches for backfill
    config_obj.summarization_limit = 100
    config_obj.sync_limit = 200
    config_obj.cleanup_enabled = False # Don't clean during backfill
    
    return await run_full_pipeline(config_obj)

def get_pipeline_health() -> Dict[str, Any]:
    """Get pipeline health statistics."""
    try:
        syncer = ReportSyncer()
        stats = syncer.get_sync_statistics()
        
        # Calculate health metrics
        total_raw = sum(v for k, v in stats.items() if k.startswith('raw_'))
        total_reports = stats.get('final_reports', 0)
        
        health = {
            'pipeline_health': 'healthy' if total_reports > 0 else 'needs_attention',
            'total_raw_reports': total_raw,
            'total_final_reports': total_reports,
            'conversion_rate': (total_reports / max(total_raw, 1)) * 100,
            'last_check': datetime.now().isoformat(),
            'details': stats
        }
        
        return health
        
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return {
            'pipeline_health': 'error',
            'error': str(e),
            'last_check': datetime.now().isoformat()
        }

async def main():
    """CLI interface for pipeline execution."""
    import sys
    
    # Parse command line arguments
    mode = 'incremental'
    sources = None
    
    for arg in sys.argv[1:]:
        if arg == '--backfill':
            mode = 'backfill'
        elif arg == '--full':
            mode = 'full'
        elif arg == '--health':
            # Show health status
            health = get_pipeline_health()
            
            print("\nPipeline Health:")
            print("-" * 40)
            print(f"Status: {health['pipeline_health']}")
            print(f"Conversion Rate: {health.get('conversion_rate', 0):.1f}%")
            print(f"Total Reports: {health.get('total_final_reports', 0)}")
            
            if 'error' in health:
                print(f"Error: {health['error']}")
                return 1
            
            return 0
        elif arg.startswith('--sources='):
            sources = arg.split('=')[1].split(',')
    
    try:
        if mode == 'backfill':
            results = await run_backfill_pipeline(sources)
        elif mode == 'full':
            results = await run_full_pipeline()
        else:
            results = await run_incremental_pipeline()
        
        # Print summary
        print("\nPipeline Execution Summary:")
        print("-" * 50)
        print(f"Pipeline ID: {results['pipeline_id']}")
        print(f"Duration: {results['total_duration_seconds']:.1f} seconds")
        print(f"Stages: {results['successful_stages']}/{results['stages']} successful")
        
        if results['failed_stages'] > 0:
            print(f"Failed stages: {results['failed_stages']}")
        
        print(f"\nLog file: {results.get('log_file', 'Not saved')}")
        
        # Return exit code based on success
        return 0 if results['successful_stages'] >= results['stages'] // 2 else 1
        
    except Exception as e:
        logger.error(f"Pipeline execution failed: {e}")
        print(f"Error: {e}")
        return 1

if __name__ == '__main__':
    exit_code = asyncio.run(main())

