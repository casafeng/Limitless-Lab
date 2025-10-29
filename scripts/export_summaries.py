#!/usr/bin/env python3
"""
Export summaries from the ReportLab database.

Usage:
    python scripts/export_summaries.py
    python scripts/export_summaries.py --since 2025-01-01 --min-quality 0.8 --format json
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from config import config, setup_logging
from db_utils import DatabaseManager

logger = setup_logging("export_summaries")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export report summaries.")
    parser.add_argument(
        "--since",
        dest="since",
        type=str,
        help="Filter summaries with published_at >= YYYY-MM-DD",
    )
    parser.add_argument(
        "--min-quality",
        dest="min_quality",
        type=float,
        default=0.0,
        help="Minimum quality score (0.0 - 1.0). Default: 0.0",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("csv", "json"),
        default="csv",
        help="Export format. Default: csv",
    )
    return parser.parse_args()


def fetch_summaries(db: DatabaseManager, since: str | None, min_quality: float) -> List[Dict[str, Any]]:
    base_query = """
        SELECT
            COALESCE(p.title, '') AS title,
            COALESCE(rr.source, '') AS source,
            COALESCE(rr.url, '') AS url,
            p.published_at AS published_at,
            s.parsed_id AS parsed_id,
            s.id AS summary_id,
            COALESCE(s.tldr, '') AS tldr,
            COALESCE(s.takeaways_json, '[]') AS takeaways_json,
            COALESCE(s.key_quotes_json, '[]') AS key_quotes_json,
            COALESCE(s.tags_json, '[]') AS tags_json,
            COALESCE(s.quality_score, 0.0) AS quality_score,
            s.synced_at AS synced_at
        FROM summaries s
        JOIN parsed_reports p ON p.id = s.parsed_id
        JOIN raw_reports rr ON rr.id = p.raw_id
        WHERE s.quality_score >= ?
    """

    params: List[Any] = [min_quality]

    if since:
        base_query += " AND p.published_at >= ?"
        params.append(since)

    base_query += """
        ORDER BY
            p.published_at DESC,
            s.id DESC
    """

    logger.debug("Executing export query with params %s", params)
    return db.execute_query(base_query, tuple(params))


def ensure_exports_dir() -> Path:
    exports_dir = (config.base_dir.parent / "exports").resolve()
    exports_dir.mkdir(parents=True, exist_ok=True)
    return exports_dir


def write_csv(records: List[Dict[str, Any]], output_path: Path) -> None:
    fieldnames = [
        "title",
        "source",
        "url",
        "published_at",
        "parsed_id",
        "summary_id",
        "tldr",
        "takeaways",
        "key_quotes",
        "tags",
        "quality_score",
        "synced_at",
    ]

    with output_path.open("w", newline="", encoding="utf-8") as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        for record in records:
            writer.writerow(
                {
                    "title": record["title"],
                    "source": record["source"],
                    "url": record["url"],
                    "published_at": record["published_at"],
                    "parsed_id": record["parsed_id"],
                    "summary_id": record["summary_id"],
                    "tldr": record["tldr"],
                    "takeaways": record["takeaways_json"],
                    "key_quotes": record["key_quotes_json"],
                    "tags": record["tags_json"],
                    "quality_score": record["quality_score"],
                    "synced_at": record["synced_at"],
                }
            )


def build_summary_json(row: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a database row into structured summary JSON."""
    try:
        takeaways = json.loads(row["takeaways_json"]) if row["takeaways_json"] else []
    except json.JSONDecodeError:
        takeaways = []

    try:
        key_quotes = json.loads(row["key_quotes_json"]) if row["key_quotes_json"] else []
    except json.JSONDecodeError:
        key_quotes = []

    try:
        tags = json.loads(row["tags_json"]) if row["tags_json"] else []
    except json.JSONDecodeError:
        tags = []

    return {
        "title": row["title"],
        "summary": {
            "tldr": row["tldr"],
            "takeaways": takeaways,
            "key_quotes": key_quotes,
            "tags": tags,
            "graphs": [],
        }
        ,
        "quality_score": row["quality_score"],
        "source": {
            "parsed_id": row["parsed_id"],
            "url": row["url"],
            "published_at": row["published_at"],
        },
    }


def write_json(records: List[Dict[str, Any]], output_path: Path) -> None:
    payload = [build_summary_json(record) for record in records]

    with output_path.open("w", encoding="utf-8") as jsonfile:
        json.dump(payload, jsonfile, indent=2, ensure_ascii=False)


def main() -> None:
    args = parse_args()

    if args.min_quality < 0.0 or args.min_quality > 1.0:
        raise ValueError("--min-quality must be between 0.0 and 1.0")

    if args.since:
        try:
            datetime.strptime(args.since, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("--since must be in YYYY-MM-DD format") from exc

    logger.info(
        "Exporting summaries (since=%s, min_quality=%.2f, format=%s)",
        args.since or "N/A",
        args.min_quality,
        args.output_format,
    )

    db_manager = DatabaseManager()
    records = fetch_summaries(db_manager, args.since, args.min_quality)

    logger.info("Found %d summaries matching criteria", len(records))

    exports_dir = ensure_exports_dir()
    if args.output_format == "csv":
        output_filename = "summaries.csv"
    else:
        output_filename = "summaries_structured.json"

    output_path = exports_dir / output_filename

    if args.output_format == "csv":
        write_csv(records, output_path)
    else:
        write_json(records, output_path)

    logger.info("Export complete: %s", output_path)
    print(f"Exported {len(records)} summaries to {output_path}")


if __name__ == "__main__":
    main()
