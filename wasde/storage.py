"""DuckDB storage layer for WASDE data."""
import logging
from pathlib import Path

import duckdb

from wasde.settings import WASDE_DB_PATH

log = logging.getLogger(__name__)


def get_connection(db_path: str | None = None) -> duckdb.DuckDBPyConnection:
    """Open DuckDB connection and ensure schema exists."""
    path = db_path or WASDE_DB_PATH
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(path)
    _init_schema(conn)
    return conn


def _init_schema(conn: duckdb.DuckDBPyConnection) -> None:
    """Create tables if they don't exist."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS observations (
            commodity    VARCHAR,
            report_date  DATE,
            market_year  VARCHAR,
            attribute    VARCHAR,
            value        DOUBLE,
            PRIMARY KEY (commodity, report_date, market_year, attribute)
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_obs_commodity
        ON observations(commodity)
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_obs_date
        ON observations(report_date)
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS world_observations (
            commodity    VARCHAR,
            report_date  DATE,
            market_year  VARCHAR,
            country      VARCHAR,
            attribute    VARCHAR,
            value        DOUBLE,
            PRIMARY KEY (commodity, report_date, market_year,
                         country, attribute)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS computed_ratios (
            commodity        VARCHAR,
            report_date      DATE,
            market_year      VARCHAR,
            stocks_to_use    DOUBLE,
            ending_stocks    DOUBLE,
            production       DOUBLE,
            exports          DOUBLE,
            PRIMARY KEY (commodity, report_date, market_year)
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS update_log (
            report_date       DATE PRIMARY KEY,
            file_name         VARCHAR,
            ingested_at       TIMESTAMP DEFAULT current_timestamp,
            records           INTEGER,
            publication_date  DATE
        )
    """)
    # Migration: add publication_date to existing DBs
    try:
        conn.execute(
            "ALTER TABLE update_log ADD COLUMN publication_date DATE"
        )
        log.info("Added publication_date column to update_log")
    except Exception:
        pass  # column already exists
    log.debug("WASDE schema initialized")
