"""
Sync processor for ReportLab pipeline.
Syncs processed summaries to the final reports table for API consumption.
"""

import json
from typing import Dict, List, Optional, Tuple
from datetime import datetime

from config import config, setup_logging
from db_utils import (
    db_manager, summaries, parsed_reports, raw_reports, reports,
    Summary, ParsedReport, RawReport, Report,
    now_iso
)

logger = setup_logging('sync_to_reports')

class ReportSyncer:
    """Handles syncing processed content to final reports table."""
    
    def __init__(self):
        self.synced_count = 0
        self.error_count = 0
        self.skipped_count = 0
    
    def get_unsynced_summaries(self, limit: int = 100) -> List[Tuple[Summary, ParsedReport, RawReport]]:
        """Get summaries that haven't been synced to reports yet."""
        query = """
            SELECT 
                s.*,
                pr.title, pr.author, pr.published_at, pr.word_count, pr.content_hash, pr.content, pr.raw_id, pr.id as parsed_id,
                rr.url, rr.source, rr.discovered_at, rr.last_crawled_at, rr.etag, rr.change_hash, rr.attempts, rr.status, rr.id as raw_id
            FROM summaries s
            JOIN parsed_reports pr ON s.parsed_id = pr.id
            JOIN raw_reports rr ON pr.raw_id = rr.id
            LEFT JOIN reports r ON s.id = r.summary_id
            WHERE r.id IS NULL
            AND s.quality_score >= ?
            ORDER BY s.id
            LIMIT ?
        """
        
        results = db_manager.execute_query(query, (config.ai.min_quality_score, limit))
        
        if not results:
            return []
        
        synced_data = []
        for row in results:
            # Extract summary data
            summary = Summary(
                id=row['id'],
                parsed_id=row['parsed_id'],
                tldr=row['tldr'],
                takeaways_json=row['takeaways_json'],
                key_quotes_json=row['key_quotes_json'],
                tags_json=row['tags_json'],
                summary_hash=row['summary_hash'],
                quality_score=row['quality_score'],
                synced_at=row['synced_at']
            )
            
            # Extract parsed report data
            parsed_report = ParsedReport(
                id=row['parsed_id'],
                raw_id=row['raw_id'],
                title=row['title'],
                author=row['author'],
                published_at=row['published_at'],
                word_count=row['word_count'],
                content_hash=row['content_hash'],
                content=row['content']
            )
            
            # Extract raw report data
            raw_report = RawReport(
                id=row['raw_id'],
                url=row['url'],
                source=row['source'],
                discovered_at=row['discovered_at'],
                last_crawled_at=row['last_crawled_at'],
                etag=row['etag'],
                change_hash=row['change_hash'],
                attempts=row['attempts'],
                status=row['status']
            )
            
            synced_data.append((summary, parsed_report, raw_report))
        
        return synced_data
    
    def validate_summary_data(self, summary: Summary, parsed_report: ParsedReport) -> List[str]:
        """Validate summary data before syncing to reports."""
        errors = []
        
        # Check required fields
        if not summary.tldr or len(summary.tldr.strip()) < 20:
            errors.append("TLDR is missing or too short")
        
        if not summary.takeaways_json:
            errors.append("Takeaways are missing")
        else:
            try:
                takeaways = json.loads(summary.takeaways_json)
                if not isinstance(takeaways, list) or len(takeaways) < 1:
                    errors.append("Takeaways must be a non-empty list")
            except json.JSONDecodeError:
                errors.append("Invalid takeaways JSON format")
        
        if not summary.tags_json:
            errors.append("Tags are missing")
        else:
            try:
                tags = json.loads(summary.tags_json)
                if not isinstance(tags, list) or len(tags) < 1:
                    errors.append("Tags must be a non-empty list")
            except json.JSONDecodeError:
                errors.append("Invalid tags JSON format")
        
        # Validate parsed report
        if not parsed_report.title or len(parsed_report.title.strip()) < 5:
            errors.append("Report title is missing or too short")
        
        if not parsed_report.content_hash:
            errors.append("Content hash is missing")
        
        # Check quality score
        if summary.quality_score < config.ai.min_quality_score:
            errors.append(f"Quality score {summary.quality_score:.2f} below threshold {config.ai.min_quality_score}")
        
        return errors
    
    def clean_and_validate_json_data(self, summary: Summary) -> Tuple[List[str], List[str], List[str]]:
        """Clean and validate JSON data from summary."""
        try:
            # Parse takeaways
            takeaways = json.loads(summary.takeaways_json) if summary.takeaways_json else []
            if not isinstance(takeaways, list):
                takeaways = []
            
            # Clean takeaways - remove empty strings, limit length
            takeaways = [
                t.strip()[:500] for t in takeaways 
                if isinstance(t, str) and len(t.strip()) > 10
            ][:5]  # Limit to 5 takeaways
            
            # Parse key quotes
            key_quotes = []
            if summary.key_quotes_json:
                key_quotes = json.loads(summary.key_quotes_json)
                if not isinstance(key_quotes, list):
                    key_quotes = []
                
                # Clean quotes
                key_quotes = [
                    q.strip()[:300] for q in key_quotes 
                    if isinstance(q, str) and len(q.strip()) > 15
                ][:3]  # Limit to 3 quotes
            
            # Parse tags
            tags = json.loads(summary.tags_json) if summary.tags_json else []
            if not isinstance(tags, list):
                tags = []
            
            # Clean tags - normalize case, remove duplicates
            cleaned_tags = []
            seen_tags = set()
            
            for tag in tags:
                if isinstance(tag, str):
                    cleaned_tag = tag.strip().title()
                    if cleaned_tag and cleaned_tag.lower() not in seen_tags and len(cleaned_tag) <= 50:
                        cleaned_tags.append(cleaned_tag)
                        seen_tags.add(cleaned_tag.lower())
            
            tags = cleaned_tags[:6]  # Limit to 6 tags
            
            return takeaways, key_quotes, tags
            
        except json.JSONDecodeError as e:
            logger.error(f"JSON parsing error: {e}")
            return [], [], []
    
    def create_final_report(self, summary: Summary, parsed_report: ParsedReport, 
                           raw_report: RawReport) -> Optional[Report]:
        """Create final report from processed data."""
        try:
            # Validate data
            validation_errors = self.validate_summary_data(summary, parsed_report)
            if validation_errors:
                logger.warning(f"Validation failed for {parsed_report.title}: {validation_errors}")
                return None
            
            # Clean JSON data
            takeaways, key_quotes, tags = self.clean_and_validate_json_data(summary)
            
            if not takeaways or not tags:
                logger.warning(f"Insufficient processed data for {parsed_report.title}")
                return None
            
            # Check for existing report with same content hash
            existing_report = reports.find_by_content_hash(parsed_report.content_hash)
            if existing_report:
                logger.info(f"Report already exists with hash {parsed_report.content_hash}")
                return existing_report
            
            # Create final report
            report = Report(
                summary_id=summary.id,
                title=parsed_report.title[:500],  # Ensure title length limit
                source=raw_report.source,
                tldr=summary.tldr[:1000],  # Ensure TLDR length limit
                takeaways_json=json.dumps(takeaways),
                key_quotes_json=json.dumps(key_quotes) if key_quotes else None,
                tags_json=json.dumps(tags),
                content_hash=parsed_report.content_hash,
                created_at=now_iso()
            )
            
            # Save to database
            created_report = reports.create_or_update_from_summary(
                summary, parsed_report, raw_report.source
            )
            
            # Update summary sync timestamp
            summaries.create_or_update(Summary(
                id=summary.id,
                parsed_id=summary.parsed_id,
                tldr=summary.tldr,
                takeaways_json=summary.takeaways_json,
                key_quotes_json=summary.key_quotes_json,
                tags_json=summary.tags_json,
                summary_hash=summary.summary_hash,
                quality_score=summary.quality_score,
                synced_at=now_iso()
            ))
            
            return created_report
            
        except Exception as e:
            logger.error(f"Failed to create report for {parsed_report.title}: {e}")
            return None
    
    def sync_reports(self, limit: int = 50) -> Dict[str, int]:
        """Sync processed summaries to final reports table."""
        logger.info("Starting report synchronization")
        
        # Get unsynced summaries
        unsynced_data = self.get_unsynced_summaries(limit)
        
        if not unsynced_data:
            logger.info("No reports to sync")
            return {'processed': 0, 'synced': 0, 'skipped': 0, 'errors': 0}
        
        logger.info(f"Found {len(unsynced_data)} summaries to sync")
        
        stats = {'processed': 0, 'synced': 0, 'skipped': 0, 'errors': 0}
        
        for summary, parsed_report, raw_report in unsynced_data:
            stats['processed'] += 1
            
            try:
                logger.debug(f"Syncing: {parsed_report.title}")
                
                # Create final report
                final_report = self.create_final_report(summary, parsed_report, raw_report)
                
                if final_report:
                    stats['synced'] += 1
                    logger.info(f"Synced report {final_report.id}: {final_report.title}")
                else:
                    stats['skipped'] += 1
                    logger.warning(f"Skipped: {parsed_report.title}")
                
            except Exception as e:
                stats['errors'] += 1
                logger.error(f"Error syncing {parsed_report.title}: {e}")
        
        logger.info(f"Synchronization complete: {stats}")
        return stats
    
    def cleanup_old_data(self, days_old: int = 30) -> Dict[str, int]:
        """Clean up old processed data that failed quality checks."""
        logger.info(f"Cleaning up data older than {days_old} days")
        
        from datetime import datetime, timedelta
        cutoff_date = (datetime.now() - timedelta(days=days_old)).isoformat()
        
        stats = {'raw_cleaned': 0, 'summaries_cleaned': 0}
        
        try:
            # Clean up failed raw reports that are old
            cleanup_query = """
                DELETE FROM raw_reports 
                WHERE status = 'failed' 
                AND last_crawled_at < ?
            """
            
            result = db_manager.execute_update(cleanup_query, (cutoff_date,))
            stats['raw_cleaned'] = result
            
            # Clean up low-quality summaries
            cleanup_summaries_query = """
                DELETE FROM summaries 
                WHERE quality_score < ?
                AND synced_at IS NOT NULL
                AND synced_at < ?
            """
            
            result = db_manager.execute_update(
                cleanup_summaries_query, 
                (config.ai.min_quality_score - 0.1, cutoff_date)
            )
            stats['summaries_cleaned'] = result
            
            logger.info(f"Cleanup complete: {stats}")
            return stats
            
        except Exception as e:
            logger.error(f"Cleanup failed: {e}")
            return stats
    
    def get_sync_statistics(self) -> Dict[str, int]:
        """Get statistics about the sync pipeline."""
        try:
            stats = {}
            
            # Count raw reports by status
            status_query = """
                SELECT status, COUNT(*) as count 
                FROM raw_reports 
                GROUP BY status
            """
            status_results = db_manager.execute_query(status_query)
            for row in status_results:
                stats[f"raw_{row['status']}"] = row['count']
            
            # Count parsed reports
            parsed_query = "SELECT COUNT(*) as count FROM parsed_reports"
            parsed_result = db_manager.execute_query(parsed_query)
            stats['parsed_reports'] = parsed_result[0]['count'] if parsed_result else 0
            
            # Count summaries by quality
            summary_quality_query = """
                SELECT 
                    COUNT(*) as total_summaries,
                    COUNT(CASE WHEN quality_score >= ? THEN 1 END) as high_quality,
                    COUNT(CASE WHEN synced_at IS NOT NULL THEN 1 END) as synced
                FROM summaries
            """
            summary_result = db_manager.execute_query(summary_quality_query, (config.ai.min_quality_score,))
            if summary_result:
                stats.update(summary_result[0])
            
            # Count final reports
            reports_query = "SELECT COUNT(*) as count FROM reports"
            reports_result = db_manager.execute_query(reports_query)
            stats['final_reports'] = reports_result[0]['count'] if reports_result else 0
            
            # Count by source
            source_query = """
                SELECT source, COUNT(*) as count 
                FROM reports 
                GROUP BY source
            """
            source_results = db_manager.execute_query(source_query)
            for row in source_results:
                stats[f"reports_{row['source'].lower().replace(' ', '_')}"] = row['count']
            
            return stats
            
        except Exception as e:
            logger.error(f"Failed to get statistics: {e}")
            return {}

def sync_to_reports(limit: int = 50, cleanup: bool = False) -> Dict[str, int]:
    """Main function to sync processed content to final reports."""
    syncer = ReportSyncer()
    
    # Sync reports
    sync_results = syncer.sync_reports(limit)
    
    # Optional cleanup
    if cleanup:
        cleanup_results = syncer.cleanup_old_data()
        sync_results.update(cleanup_results)
    
    return sync_results

def main():
    """CLI interface for report synchronization."""
    import sys
    
    limit = 50
    cleanup = False
    
    # Parse command line arguments
    for arg in sys.argv[1:]:
        if arg.isdigit():
            limit = int(arg)
        elif arg == '--cleanup':
            cleanup = True
        elif arg == '--stats':
            # Show statistics
            syncer = ReportSyncer()
            stats = syncer.get_sync_statistics()
            
            print("\nPipeline Statistics:")
            print("-" * 40)
            for key, value in stats.items():
                print(f"{key:20}: {value:>6}")
            return 0
    
    try:
        results = sync_to_reports(limit, cleanup)
        
        print("\nSync Results:")
        print("-" * 30)
        for key, value in results.items():
            print(f"{key:12}: {value:>6}")
        
        return 0 if results.get('synced', 0) > 0 else 1
        
    except Exception as e:
        logger.error(f"Sync failed: {e}")
        return 1

if __name__ == '__main__':
    exit(main())

