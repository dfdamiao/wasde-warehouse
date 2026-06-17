"""Query the WASDE warehouse a few ways. Build it first with
`python -m examples.build_database`.

    python -m examples.query_example
"""
from wasde.data_access import WASDEDataAccess


def main() -> None:
    wa = WASDEDataAccess()
    try:
        print("System stats:", wa.get_system_stats())

        print("\nAvailable commodities:")
        print(wa.get_available_commodities())

        # Stocks-to-use time series for US corn (a key supply/demand ratio).
        print("\nUS corn stocks-to-use (most recent rows):")
        print(wa.get_stocks_to_use("US_Corn").tail())

        # Every commodity linked to the CORN ETF.
        print("\nCORN-ETF linked data (head):")
        print(wa.get_etf_linked_data("CORN").head())
    finally:
        wa.disconnect()


if __name__ == "__main__":
    main()
