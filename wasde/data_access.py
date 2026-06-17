"""High-level read interface for WASDE/PSD data."""
import logging
from datetime import datetime

import pandas as pd

from wasde.config_commodities import ETF_COMMODITY_MAP
from wasde.storage import get_connection

log = logging.getLogger(__name__)


class WASDEDataAccess:
    """Read-only access to WASDE agricultural supply/demand data."""

    def __init__(self, db_path: str | None = None):
        self._conn = get_connection(db_path)

    def disconnect(self) -> None:
        """Close DuckDB connection."""
        self._conn.close()

    # ── Core queries ─────────────────────────────────────────────

    def get_commodity_data(
        self,
        commodity: str,
        attribute: str = "Ending Stocks",
        period: str = "max",
    ) -> pd.DataFrame:
        """Get time series of an attribute for a US commodity.

        Args:
            commodity: e.g. "US_Corn", "US_Soybeans"
            attribute: e.g. "Ending Stocks", "Production"
            period: "max", "5y", "3y", "1y"

        Returns:
            DataFrame with report_date index, market_year columns, values.
        """
        date_filter = self._period_to_date(period)
        df = self._conn.execute(
            """SELECT report_date, market_year, value
               FROM observations
               WHERE commodity = ? AND attribute = ?
                 AND report_date >= ?
               ORDER BY report_date, market_year""",
            [commodity, attribute, date_filter],
        ).fetchdf()

        if df.empty:
            return df

        return df.pivot(
            index="report_date", columns="market_year", values="value",
        )

    def get_stocks_to_use(
        self,
        commodity: str,
        period: str = "max",
    ) -> pd.DataFrame:
        """Get stocks-to-use ratio time series.

        Returns DataFrame with report_date index, market_year columns.
        """
        date_filter = self._period_to_date(period)
        df = self._conn.execute(
            """SELECT report_date, market_year, stocks_to_use
               FROM computed_ratios
               WHERE commodity = ? AND report_date >= ?
                 AND stocks_to_use IS NOT NULL
               ORDER BY report_date, market_year""",
            [commodity, date_filter],
        ).fetchdf()

        if df.empty:
            return df

        return df.pivot(
            index="report_date", columns="market_year",
            values="stocks_to_use",
        )

    def get_revision_series(
        self,
        commodity: str,
        market_year: str,
    ) -> pd.DataFrame:
        """Get how estimates evolved across monthly reports for a crop year.

        Args:
            commodity: e.g. "US_Corn"
            market_year: e.g. "2025/26"

        Returns:
            DataFrame with report_date index, attribute columns.
        """
        df = self._conn.execute(
            """SELECT report_date, attribute, value
               FROM observations
               WHERE commodity = ? AND market_year = ?
               ORDER BY report_date, attribute""",
            [commodity, market_year],
        ).fetchdf()

        if df.empty:
            return df

        return df.pivot(
            index="report_date", columns="attribute", values="value",
        )

    def get_multiple_commodities(
        self,
        commodities: list[str],
        attribute: str = "Ending Stocks",
        period: str = "max",
    ) -> pd.DataFrame:
        """Get same attribute across multiple commodities.

        Returns DataFrame with report_date index, commodity columns.
        Uses the latest market_year projection per report.
        """
        date_filter = self._period_to_date(period)
        placeholders = ", ".join(["?"] * len(commodities))
        df = self._conn.execute(
            f"""SELECT o.commodity, o.report_date, o.value
                FROM observations o
                INNER JOIN (
                    SELECT commodity, report_date, MAX(market_year) AS my
                    FROM observations
                    WHERE commodity IN ({placeholders})
                      AND attribute = ?
                      AND report_date >= ?
                    GROUP BY commodity, report_date
                ) latest
                ON o.commodity = latest.commodity
                   AND o.report_date = latest.report_date
                   AND o.market_year = latest.my
                WHERE o.attribute = ?
                ORDER BY o.report_date""",
            [*commodities, attribute, date_filter, attribute],
        ).fetchdf()

        if df.empty:
            return df

        return df.pivot(
            index="report_date", columns="commodity", values="value",
        )

    # ── ETF linkage ──────────────────────────────────────────────

    def get_etf_linked_data(
        self,
        etf: str,
        attribute: str = "Ending Stocks",
        period: str = "max",
    ) -> pd.DataFrame:
        """Get attribute data for all commodities linked to an ETF.

        Args:
            etf: e.g. "CORN", "WEAT", "SOYB", "DBA"

        Returns:
            DataFrame with report_date index, commodity columns.
        """
        commodities = ETF_COMMODITY_MAP.get(etf, [])
        if not commodities:
            log.warning(f"No commodities mapped to ETF {etf}")
            return pd.DataFrame()

        # Filter to US commodities only for cleaner signals
        us_commodities = [c for c in commodities if c.startswith("US_")]
        if not us_commodities:
            us_commodities = commodities

        return self.get_multiple_commodities(
            us_commodities, attribute, period,
        )

    # ── World data ───────────────────────────────────────────────

    def get_world_data(
        self,
        commodity: str,
        country: str = "World",
        attribute: str = "Ending Stocks",
        period: str = "max",
    ) -> pd.DataFrame:
        """Get world supply/demand data by country."""
        date_filter = self._period_to_date(period)
        df = self._conn.execute(
            """SELECT report_date, market_year, value
               FROM world_observations
               WHERE commodity = ? AND country = ? AND attribute = ?
                 AND report_date >= ?
               ORDER BY report_date, market_year""",
            [commodity, country, attribute, date_filter],
        ).fetchdf()

        if df.empty:
            return df

        return df.pivot(
            index="report_date", columns="market_year", values="value",
        )

    # ── Publication dates ──────────────────────────────────────────

    def get_publication_dates(self) -> dict[datetime, datetime]:
        """Get mapping of report_date → publication_date.

        Returns dict where keys are report months (1st of month)
        and values are actual WASDE release dates from ESMIS API.
        Reports without a known pub_date are excluded.
        """
        df = self._conn.execute(
            """SELECT report_date, publication_date
               FROM update_log
               WHERE publication_date IS NOT NULL
               ORDER BY report_date"""
        ).fetchdf()

        return dict(zip(
            pd.to_datetime(df["report_date"]),
            pd.to_datetime(df["publication_date"]),
        ))

    # ── Metadata ─────────────────────────────────────────────────

    def get_available_commodities(self) -> pd.DataFrame:
        """List all commodities in the database with record counts."""
        return self._conn.execute(
            """SELECT commodity, COUNT(*) as records,
                      MIN(report_date) as first_report,
                      MAX(report_date) as last_report,
                      COUNT(DISTINCT market_year) as market_years
               FROM observations
               GROUP BY commodity
               ORDER BY commodity"""
        ).fetchdf()

    def get_system_stats(self) -> dict:
        """Get database statistics."""
        obs = self._conn.execute(
            "SELECT COUNT(*) FROM observations"
        ).fetchone()[0]
        world = self._conn.execute(
            "SELECT COUNT(*) FROM world_observations"
        ).fetchone()[0]
        ratios = self._conn.execute(
            "SELECT COUNT(*) FROM computed_ratios"
        ).fetchone()[0]
        reports = self._conn.execute(
            "SELECT COUNT(*) FROM update_log"
        ).fetchone()[0]
        dates = self._conn.execute(
            "SELECT MIN(report_date), MAX(report_date) FROM update_log"
        ).fetchone()
        commodities = self._conn.execute(
            "SELECT DISTINCT commodity FROM observations ORDER BY commodity"
        ).fetchdf()

        return {
            "observations": obs,
            "world_observations": world,
            "computed_ratios": ratios,
            "reports": reports,
            "date_range": (dates[0], dates[1]) if dates else (None, None),
            "commodities": list(commodities["commodity"]),
        }

    # ── Helpers ───────────────────────────────────────────────────

    @staticmethod
    def _period_to_date(period: str) -> datetime:
        """Convert period string to start date."""
        now = datetime.now()
        if period == "max":
            return datetime(2000, 1, 1)
        elif period == "1y":
            return datetime(now.year - 1, now.month, 1)
        elif period == "3y":
            return datetime(now.year - 3, now.month, 1)
        elif period == "5y":
            return datetime(now.year - 5, now.month, 1)
        elif period == "10y":
            return datetime(now.year - 10, now.month, 1)
        return datetime(2000, 1, 1)
