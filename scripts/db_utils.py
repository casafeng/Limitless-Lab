"""
Database utilities for ReportLab Python pipeline.
Handles connections to SQLite and PostgreSQL databases.
"""

import sqlite3
import hashlib
import json
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any, Union
from pathlib import Path
from dataclasses import dataclass
from contextlib import contextmanager

try:
    import psycopg2
    import psycopg2.extras
    HAS_POSTGRES = True
except ImportError:
    HAS_POSTGRES = False

from config import config, setup_logging

logger = setup_logging('db_utils')

@dataclass
class RawReport:
    """Raw report data model."""
    url: str
    source: str
    discovered_at: str
    last_crawled_at: Optional[str] = None
    etag: Optional[str] = None
    change_hash: Optional[str] = None
    attempts: int = 0
    status: str = 'new'
    id: Optional[int] = None

@dataclass
class ParsedReport:
    """Parsed report data model."""
    raw_id: int
    title: Optional[str] = None
    author: Optional[str] = None
    published_at: Optional[str] = None
    word_count: Optional[int] = None
    content_hash: Optional[str] = None
    content: Optional[str] = None
    id: Optional[int] = None

@dataclass
class Summary:
    """Summary data model."""
    parsed_id: int
    tldr: Optional[str] = None
    takeaways_json: str = '[]'
    key_quotes_json: Optional[str] = None
    tags_json: Optional[str] = None
    summary_hash: Optional[str] = None
    quality_score: float = 0.0
    synced_at: Optional[str] = None
    id: Optional[int] = None

@dataclass 
class Report:
    """Final report data model."""
    summary_id: int
    title: Optional[str] = None
    source: Optional[str] = None
    tldr: Optional[str] = None
    takeaways_json: Optional[str] = None
    key_quotes_json: Optional[str] = None
    tags_json: Optional[str] = None
    content_hash: Optional[str] = None
    created_at: Optional[str] = None
    id: Optional[int] = None

class DatabaseManager:
    """Database connection manager for both SQLite and PostgreSQL."""
    
    def __init__(self, db_url: Optional[str] = None):
        self.db_url = db_url or config.database.sqlite_url
        self.is_postgres = self.db_url.startswith('postgres')
        
        if self.is_postgres and not HAS_POSTGRES:
            raise ImportError("psycopg2 required for PostgreSQL support")
    
    @contextmanager
    def get_connection(self):
        """Get database connection with proper cleanup."""
        if self.is_postgres:
            conn = psycopg2.connect(self.db_url)
            try:
                yield conn
            finally:
                conn.close()
        else:
            # Handle file: prefix for SQLite
            db_path = self.db_url.replace('file:', '')
            if db_path.startswith('../'):
                db_path = Path(__file__).parent / db_path
            
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row  # Enable dict-like access
            try:
                yield conn
            finally:
                conn.close()
    
    def execute_query(self, query: str, params: Optional[tuple] = None) -> List[Dict[str, Any]]:
        """Execute SELECT query and return results."""
        with self.get_connection() as conn:
            if self.is_postgres:
                with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
                    cursor.execute(query, params)
                    return [dict(row) for row in cursor.fetchall()]
            else:
                cursor = conn.cursor()
                cursor.execute(query, params or ())
                columns = [desc[0] for desc in cursor.description] if cursor.description else []
                return [dict(zip(columns, row)) for row in cursor.fetchall()]
    
    def execute_update(self, query: str, params: Optional[tuple] = None) -> int:
        """Execute INSERT/UPDATE/DELETE query and return affected rows."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params or ())
            conn.commit()
            
            if self.is_postgres:
                return cursor.rowcount
            else:
                return cursor.rowcount

    def insert_and_get_id(self, query: str, params: Optional[tuple] = None) -> int:
        """Execute INSERT query and return the new row ID."""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params or ())
            conn.commit()
            
            if self.is_postgres:
                cursor.execute("SELECT lastval()")
                return cursor.fetchone()[0]
            else:
                return cursor.lastrowid

# Utility functions
def compute_change_hash(content: str) -> str:
    """Compute hash for change detection."""
    return hashlib.sha256(content.encode('utf-8')).hexdigest()

def compute_content_hash(title: str, content: str) -> str:
    """Compute content hash for deduplication."""
    combined = f"{title}\n{content}".strip()
    return hashlib.sha256(combined.encode('utf-8')).hexdigest()[:12]

def now_iso() -> str:
    """Get current timestamp in ISO format."""
    return datetime.now(timezone.utc).isoformat()

class RawReportRepository:
    """Repository for raw_reports table operations."""
    
    def __init__(self, db_manager: DatabaseManager):
        self.db = db_manager
    
    def find_by_url(self, url: str) -> Optional[RawReport]:
        """Find raw report by URL."""
        query = "SELECT * FROM raw_reports WHERE url = ?"
        results = self.db.execute_query(query, (url,))
        if results:
            return RawReport(**results[0])
        return None
    
    def create(self, raw_report: RawReport) -> RawReport:
        """Create new raw report."""
        query = """
            INSERT INTO raw_reports 
            (url, source, discovered_at, last_crawled_at, etag, change_hash, attempts, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            raw_report.url,
            raw_report.source,
            raw_report.discovered_at,
            raw_report.last_crawled_at,
            raw_report.etag,
            raw_report.change_hash,
            raw_report.attempts,
            raw_report.status
        )
        
        raw_report.id = self.db.insert_and_get_id(query, params)
        logger.debug(f"Created raw report {raw_report.id} for {raw_report.url}")
        return raw_report
    
    def update_crawl_status(self, raw_id: int, status: str, etag: Optional[str] = None, 
                           change_hash: Optional[str] = None, attempts: Optional[int] = None):
        """Update crawl status and metadata."""
        updates = ["last_crawled_at = ?", "status = ?"]
        params = [now_iso(), status]
        
        if etag is not None:
            updates.append("etag = ?")
            params.append(etag)
        
        if change_hash is not None:
            updates.append("change_hash = ?")
            params.append(change_hash)
        
        if attempts is not None:
            updates.append("attempts = ?")
            params.append(attempts)
        
        params.append(raw_id)
        query = f"UPDATE raw_reports SET {', '.join(updates)} WHERE id = ?"
        
        self.db.execute_update(query, tuple(params))
        logger.debug(f"Updated raw report {raw_id} status to {status}")
    
    def get_pending_reports(self, limit: int = 100) -> List[RawReport]:
        """Get reports that need processing."""
        query = """
            SELECT * FROM raw_reports 
            WHERE status IN ('new', 'updated') 
            ORDER BY discovered_at ASC 
            LIMIT ?
        """
        results = self.db.execute_query(query, (limit,))
        return [RawReport(**row) for row in results]

class ParsedReportRepository:
    """Repository for parsed_reports table operations."""
    
    def __init__(self, db_manager: DatabaseManager):
        self.db = db_manager
    
    def find_by_raw_id(self, raw_id: int) -> Optional[ParsedReport]:
        """Find parsed report by raw_id."""
        query = "SELECT * FROM parsed_reports WHERE raw_id = ?"
        results = self.db.execute_query(query, (raw_id,))
        if results:
            return ParsedReport(**results[0])
        return None
    
    def create_or_update(self, parsed_report: ParsedReport) -> ParsedReport:
        """Create or update parsed report."""
        existing = self.find_by_raw_id(parsed_report.raw_id)
        
        if existing:
            # Update existing
            query = """
                UPDATE parsed_reports 
                SET title = ?, author = ?, published_at = ?, word_count = ?, 
                    content_hash = ?, content = ?
                WHERE raw_id = ?
            """
            params = (
                parsed_report.title,
                parsed_report.author,
                parsed_report.published_at,
                parsed_report.word_count,
                parsed_report.content_hash,
                parsed_report.content,
                parsed_report.raw_id
            )
            self.db.execute_update(query, params)
            parsed_report.id = existing.id
            logger.debug(f"Updated parsed report {parsed_report.id}")
        else:
            # Create new
            query = """
                INSERT INTO parsed_reports 
                (raw_id, title, author, published_at, word_count, content_hash, content)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """
            params = (
                parsed_report.raw_id,
                parsed_report.title,
                parsed_report.author,
                parsed_report.published_at,
                parsed_report.word_count,
                parsed_report.content_hash,
                parsed_report.content
            )
            parsed_report.id = self.db.insert_and_get_id(query, params)
            logger.debug(f"Created parsed report {parsed_report.id}")
        
        return parsed_report

class SummaryRepository:
    """Repository for summaries table operations."""
    
    def __init__(self, db_manager: DatabaseManager):
        self.db = db_manager
    
    def find_by_parsed_id(self, parsed_id: int) -> Optional[Summary]:
        """Find summary by parsed_id."""
        query = "SELECT * FROM summaries WHERE parsed_id = ?"
        results = self.db.execute_query(query, (parsed_id,))
        if results:
            return Summary(**results[0])
        return None
    
    def create_or_update(self, summary: Summary) -> Summary:
        """Create or update summary."""
        existing = self.find_by_parsed_id(summary.parsed_id)
        
        if existing:
            # Update existing
            query = """
                UPDATE summaries 
                SET tldr = ?, takeaways_json = ?, key_quotes_json = ?, tags_json = ?, 
                    summary_hash = ?, quality_score = ?, synced_at = ?
                WHERE parsed_id = ?
            """
            params = (
                summary.tldr,
                summary.takeaways_json,
                summary.key_quotes_json,
                summary.tags_json,
                summary.summary_hash,
                summary.quality_score,
                summary.synced_at,
                summary.parsed_id
            )
            self.db.execute_update(query, params)
            summary.id = existing.id
            logger.debug(f"Updated summary {summary.id}")
        else:
            # Create new
            query = """
                INSERT INTO summaries 
                (parsed_id, tldr, takeaways_json, key_quotes_json, tags_json, 
                 summary_hash, quality_score, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """
            params = (
                summary.parsed_id,
                summary.tldr,
                summary.takeaways_json,
                summary.key_quotes_json,
                summary.tags_json,
                summary.summary_hash,
                summary.quality_score,
                summary.synced_at
            )
            summary.id = self.db.insert_and_get_id(query, params)
            logger.debug(f"Created summary {summary.id}")
        
        return summary

class ReportRepository:
    """Repository for final reports table operations."""
    
    def __init__(self, db_manager: DatabaseManager):
        self.db = db_manager
    
    def find_by_content_hash(self, content_hash: str) -> Optional[Report]:
        """Find report by content hash."""
        query = "SELECT * FROM reports WHERE content_hash = ?"
        results = self.db.execute_query(query, (content_hash,))
        if results:
            return Report(**results[0])
        return None
    
    def create_or_update_from_summary(self, summary: Summary, parsed: ParsedReport, 
                                    source: str) -> Report:
        """Create or update final report from summary and parsed data."""
        # Check if report already exists
        if parsed.content_hash:
            existing = self.find_by_content_hash(parsed.content_hash)
            if existing:
                logger.debug(f"Report with hash {parsed.content_hash} already exists")
                return existing
        
        # Create new report
        report = Report(
            summary_id=summary.id,
            title=parsed.title,
            source=source,
            tldr=summary.tldr,
            takeaways_json=summary.takeaways_json,
            key_quotes_json=summary.key_quotes_json,
            tags_json=summary.tags_json,
            content_hash=parsed.content_hash,
            created_at=now_iso()
        )
        
        query = """
            INSERT INTO reports 
            (summary_id, title, source, tldr, takeaways_json, key_quotes_json, 
             tags_json, content_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            report.summary_id,
            report.title,
            report.source,
            report.tldr,
            report.takeaways_json,
            report.key_quotes_json,
            report.tags_json,
            report.content_hash,
            report.created_at
        )
        
        report.id = self.db.insert_and_get_id(query, params)
        logger.info(f"Created final report {report.id}: {report.title}")
        return report

# Global database manager instance
db_manager = DatabaseManager()

# Repository instances
raw_reports = RawReportRepository(db_manager)
parsed_reports = ParsedReportRepository(db_manager)
summaries = SummaryRepository(db_manager)
reports = ReportRepository(db_manager)

if __name__ == '__main__':
    # Test database connection
    try:
        test_results = db_manager.execute_query("SELECT 1 as test")
        print(f"Database connection successful: {test_results}")
    except Exception as e:
        print(f"Database connection failed: {e}")

