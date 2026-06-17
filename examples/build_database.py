"""Build (or update) the local WASDE DuckDB warehouse from the USDA ESMIS archive.

Run from the repo root:
    python -m examples.build_database

Downloads every WASDE XML report from the public ESMIS archive and stores the
parsed supply/demand observations into your DuckDB (path from config.json or
the WASDE_DB_PATH env var; default ./wasde_data.db). No API key is required.
The first full build takes a while; re-runs are incremental.
"""
from wasde.maintain_database import run


def main() -> None:
    run(fresh=False)


if __name__ == "__main__":
    main()
