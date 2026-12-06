# wasde-warehouse

> **Not maintained.** This repository is no longer maintained (December 2026). The code stays available as-is for reference; issues and pull requests are not monitored.

Build your own local **USDA WASDE** agricultural supply/demand database in
DuckDB, downloaded straight from the public USDA ESMIS archive. **No API key
required.** Covers US and World estimates for corn, wheat, soybeans, rice,
cotton, sugar, and the other major commodities, with full revision history.

## What is WASDE?

The World Agricultural Supply and Demand Estimates is the USDA's monthly
benchmark report for global crop supply, demand, and ending stocks. It moves
agricultural markets. This tool turns the report archive into a queryable local
time series so you can track estimates and how they get revised over time.

## What it does

- Discovers every WASDE release from the **USDA ESMIS** REST API + archive (no key).
- Downloads and parses the XML reports into tidy supply/demand observations.
- Stores them in a local **DuckDB** database (US + World tables + computed ratios).
- Tracks **revisions**: the same market year across report dates shows how each
  estimate evolved.
- Read-only query API (`WASDEDataAccess`) for time series, revisions, and
  ETF-linked commodity groups.

## Install

```bash
git clone https://github.com/dfdamiao/wasde-warehouse.git
cd wasde-warehouse
pip install -e .
# or: pip install -r requirements.txt
```

Python >= 3.11.

## Configure (where the database goes)

No credentials needed. The only setting is the database path:

```bash
cp config.example.json config.json     # then edit "database.duckdb_path"
```

Or set `WASDE_DB_PATH` in the environment. Default: `./wasde_data.db`.

## Quick start

```bash
# 1) Build the database (downloads + parses the ESMIS archive; first run is slow).
python -m examples.build_database

# 2) Query it.
python -m examples.query_example
```

## Querying

```python
from wasde.data_access import WASDEDataAccess

wa = WASDEDataAccess()
try:
    stats = wa.get_system_stats()                       # row counts, date range
    corn  = wa.get_stocks_to_use("US_Corn")             # stocks-to-use time series
    rev   = wa.get_revision_series("US_Corn", "2025/26") # how the estimate was revised
    group = wa.get_etf_linked_data("CORN")              # commodities behind an ag ETF
    world = wa.get_world_data("World_Wheat")
finally:
    wa.disconnect()
```

## Database schema

A single DuckDB file with four tables:

- **`observations`** — US supply/demand, keyed by `(commodity, report_date, market_year, attribute)`.
- **`world_observations`** — World/country breakdowns.
- **`computed_ratios`** — derived metrics (stocks-to-use, revision deltas).
- **`update_log`** — ingestion bookkeeping.

`report_date` is the WASDE release month; `publication_date` is the exact ESMIS
release day; `market_year` is the crop year (e.g. `"2025/26"`).

## Commands

```bash
python -m wasde.maintain_database            # incremental update
python -m wasde.maintain_database --fresh    # re-download everything
```

## Data source

USDA ESMIS (https://esmis.nal.usda.gov), publication 1659 "World Agricultural
Supply and Demand Estimates". Public archive, no authentication.

## License

MIT, see [LICENSE](LICENSE).
