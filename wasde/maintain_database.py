#!/usr/bin/env python3
"""WASDE database maintenance — download, parse, and store reports.

Usage:
    python -m wasde.maintain_database [--fresh]
"""
import argparse
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from wasde import client, storage
from wasde.compute_ratios import compute_all_ratios

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger(__name__)

PROGRESS_FILE = Path(__file__).parent / "logs" / "update_progress.json"


def _load_progress() -> set[str]:
    """Load set of already-processed report filenames."""
    if PROGRESS_FILE.exists():
        data = json.loads(PROGRESS_FILE.read_text())
        return set(data.get("completed", []))
    return set()


def _save_progress(completed: set[str]) -> None:
    """Save progress checkpoint."""
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROGRESS_FILE.write_text(json.dumps({
        "completed": sorted(completed),
        "last_updated": datetime.now().isoformat(),
    }, indent=2))


def _extract_report_date(filename: str) -> datetime:
    """Extract date from filename like wasde0426.xls → 2026-04-01."""
    stem = filename.replace(".xls", "").replace("wasde", "")
    month = int(stem[:2])
    year = 2000 + int(stem[2:])
    return datetime(year, month, 1)


def _ingest_us_data(
    conn,
    commodity: str,
    df: pd.DataFrame,
    report_date: datetime,
) -> int:
    """Insert US commodity data into observations table."""
    records = 0
    # Year columns are everything except 'attribute'
    year_cols = [c for c in df.columns if c != "attribute"]

    for _, row in df.iterrows():
        attr = row["attribute"]
        for col in year_cols:
            val = row.get(col)
            if val is None or pd.isna(val):
                continue
            # Keep full column name as market_year
            # e.g. "2025/26 Apr", "2024/25 Est.", "2023/24"
            market_year = col
            conn.execute(
                """INSERT OR REPLACE INTO observations
                   (commodity, report_date, market_year, attribute, value)
                   VALUES (?, ?, ?, ?, ?)""",
                [commodity, report_date, market_year, attr, float(val)],
            )
            records += 1
    return records


def _ingest_world_data(
    conn,
    commodity: str,
    df: pd.DataFrame,
    report_date: datetime,
) -> int:
    """Insert World commodity data into world_observations table."""
    records = 0
    year_cols = [
        c for c in df.columns if c not in ("attribute", "country")
    ]

    for _, row in df.iterrows():
        attr = row["attribute"]
        country = row["country"]
        for col in year_cols:
            val = row.get(col)
            if val is None or pd.isna(val):
                continue
            market_year = col  # full column: "2025/26 Apr", "2024/25 Est."
            conn.execute(
                """INSERT OR REPLACE INTO world_observations
                   (commodity, report_date, market_year, country,
                    attribute, value)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                [commodity, report_date, market_year, country,
                 attr, float(val)],
            )
            records += 1
    return records


def backfill_publication_dates() -> None:
    """Backfill publication_date from ESMIS API for existing reports."""
    log.info("Backfilling publication dates from ESMIS API...")
    reports = client.get_available_reports()
    conn = storage.get_connection()

    updated = 0
    for report in reports:
        pub_date = report.get("pub_date")
        if pub_date is None:
            continue
        report_date = report["date"]
        # Check if row exists and needs update
        row = conn.execute(
            """SELECT publication_date FROM update_log
               WHERE report_date = ?""",
            [report_date],
        ).fetchone()
        if row is not None and row[0] is None:
            conn.execute(
                """UPDATE update_log
                   SET publication_date = ?
                   WHERE report_date = ?""",
                [pub_date, report_date],
            )
            updated += 1

    # Report results
    total = conn.execute(
        "SELECT COUNT(*) FROM update_log WHERE publication_date IS NOT NULL"
    ).fetchone()[0]
    missing = conn.execute(
        "SELECT COUNT(*) FROM update_log WHERE publication_date IS NULL"
    ).fetchone()[0]
    conn.close()

    log.info(f"Updated {updated} publication dates")
    log.info(f"Total with pub_date: {total}, missing: {missing}")


def run(fresh: bool = False) -> None:
    """Main maintenance pipeline."""
    log.info("=" * 60)
    log.info("WASDE Database Maintenance")
    log.info("=" * 60)

    # Phase 1: Discover reports
    log.info("Phase 1: Discovering available reports...")
    reports = client.get_available_reports()
    log.info(f"Found {len(reports)} reports on Cornell")

    if not reports:
        log.error("No reports found — check network connectivity")
        return

    # Phase 2: Download + Parse + Ingest
    log.info("Phase 2: Download, parse, and ingest...")
    conn = storage.get_connection()

    completed = set() if fresh else _load_progress()
    # Also check DB for already-ingested reports
    db_ingested = set()
    try:
        rows = conn.execute(
            "SELECT file_name FROM update_log"
        ).fetchall()
        db_ingested = {r[0] for r in rows}
    except Exception:
        pass

    total_records = 0
    new_reports = 0

    for report in reports:
        filename = report["filename"]

        if not fresh and filename in db_ingested:
            log.debug(f"Already in DB: {filename}")
            continue

        try:
            # Download
            filepath = client.download_report(
                report["xml_url"], filename, force=fresh,
            )

            # Parse
            parsed = client.parse_report(filepath)
            if not parsed:
                log.warning(f"No data parsed from {filename}")
                continue

            # Ingest
            report_date = report["date"]
            records = 0

            for commodity_key, df in parsed.items():
                if "country" in df.columns:
                    records += _ingest_world_data(
                        conn, commodity_key, df, report_date,
                    )
                else:
                    records += _ingest_us_data(
                        conn, commodity_key, df, report_date,
                    )

            # Log in update_log (with publication_date if available)
            pub_date = report.get("pub_date")
            conn.execute(
                """INSERT OR REPLACE INTO update_log
                   (report_date, file_name, records, publication_date)
                   VALUES (?, ?, ?, ?)""",
                [report_date, filename, records, pub_date],
            )

            total_records += records
            new_reports += 1
            completed.add(filename)
            _save_progress(completed)
            log.info(
                f"  {filename}: {len(parsed)} commodities, "
                f"{records} records"
            )

        except Exception:
            log.exception(f"Failed to process {filename}")
            continue

    # Phase 3: Compute ratios
    log.info("Phase 3: Computing ratios...")
    ratio_count = compute_all_ratios(conn)

    # Final report
    stats = _get_stats(conn)
    conn.close()

    log.info("=" * 60)
    log.info("WASDE Maintenance Complete")
    log.info(f"  New reports ingested: {new_reports}")
    log.info(f"  New records: {total_records}")
    log.info(f"  Ratio records: {ratio_count}")
    log.info(f"  Total observations: {stats['observations']}")
    log.info(f"  Total world observations: {stats['world_observations']}")
    log.info(f"  Reports in DB: {stats['reports']}")
    log.info(f"  Date range: {stats['min_date']} → {stats['max_date']}")
    log.info("=" * 60)


def _get_stats(conn) -> dict:
    """Get database statistics."""
    obs = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    world = conn.execute(
        "SELECT COUNT(*) FROM world_observations"
    ).fetchone()[0]
    reports = conn.execute("SELECT COUNT(*) FROM update_log").fetchone()[0]
    dates = conn.execute(
        "SELECT MIN(report_date), MAX(report_date) FROM update_log"
    ).fetchone()
    return {
        "observations": obs,
        "world_observations": world,
        "reports": reports,
        "min_date": dates[0] if dates else None,
        "max_date": dates[1] if dates else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="WASDE database maintenance")
    parser.add_argument(
        "--fresh", action="store_true",
        help="Force re-download and re-ingest all reports",
    )
    parser.add_argument(
        "--backfill-pubdates", action="store_true",
        help="Backfill publication dates from ESMIS API",
    )
    args = parser.parse_args()

    if args.backfill_pubdates:
        backfill_publication_dates()
    else:
        run(fresh=args.fresh)
