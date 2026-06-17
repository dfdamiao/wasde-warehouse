"""Compute derived ratios from WASDE observations."""
import logging

import duckdb

log = logging.getLogger(__name__)


def compute_all_ratios(conn: duckdb.DuckDBPyConnection) -> int:
    """Compute stocks-to-use ratios and store in computed_ratios table.

    Returns number of rows inserted.
    """
    conn.execute("DELETE FROM computed_ratios")

    # Stocks-to-use = Ending Stocks / Use (prefer "Use, Total", then
    # "Domestic, Total"). Use subqueries to avoid join fan-out.
    conn.execute("""
        INSERT INTO computed_ratios (
            commodity, report_date, market_year,
            stocks_to_use, ending_stocks, production, exports
        )
        SELECT
            es.commodity,
            es.report_date,
            es.market_year,
            CASE WHEN use_val > 0
                 THEN es.value / use_val
                 ELSE NULL
            END AS stocks_to_use,
            es.value AS ending_stocks,
            (SELECT o.value FROM observations o
             WHERE o.commodity = es.commodity
               AND o.report_date = es.report_date
               AND o.market_year = es.market_year
               AND o.attribute = 'Production'
             LIMIT 1) AS production,
            (SELECT o.value FROM observations o
             WHERE o.commodity = es.commodity
               AND o.report_date = es.report_date
               AND o.market_year = es.market_year
               AND o.attribute = 'Exports'
             LIMIT 1) AS exports
        FROM observations es
        CROSS JOIN LATERAL (
            SELECT COALESCE(
                (SELECT o.value FROM observations o
                 WHERE o.commodity = es.commodity
                   AND o.report_date = es.report_date
                   AND o.market_year = es.market_year
                   AND o.attribute = 'Use, Total'
                 LIMIT 1),
                (SELECT o.value FROM observations o
                 WHERE o.commodity = es.commodity
                   AND o.report_date = es.report_date
                   AND o.market_year = es.market_year
                   AND o.attribute = 'Domestic, Total'
                 LIMIT 1)
            ) AS use_val
        ) use_sub
        WHERE es.attribute = 'Ending Stocks'
    """)

    result = conn.execute("SELECT COUNT(*) FROM computed_ratios").fetchone()
    count = result[0] if result else 0
    log.info(f"Computed {count} ratio records")
    return count
