"""Runtime configuration for wasde-warehouse.

The only setting is where the local DuckDB database lives. Resolution order:
  1. ``WASDE_DB_PATH`` environment variable
  2. ``database.duckdb_path`` in a local ``config.json`` (or ``$WASDE_CONFIG_PATH``)
  3. default: ``./wasde_data.db``

Copy ``config.example.json`` to ``config.json`` to point the database wherever
you want. No API key is needed: WASDE reports come from the public USDA ESMIS
archive.
"""
from __future__ import annotations

import json
import os
from pathlib import Path


def _load_config_json() -> dict:
    candidates = [
        os.environ.get("WASDE_CONFIG_PATH"),
        "config.json",
        str(Path(__file__).resolve().parent.parent / "config.json"),
    ]
    for c in candidates:
        if c and Path(c).exists():
            try:
                return json.loads(Path(c).read_text())
            except json.JSONDecodeError:
                pass
    return {}


_cfg = _load_config_json()

WASDE_DB_PATH = (
    os.environ.get("WASDE_DB_PATH")
    or _cfg.get("database", {}).get("duckdb_path")
    or "wasde_data.db"
)
