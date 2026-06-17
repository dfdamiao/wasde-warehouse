"""WASDE commodity configuration — sheet mappings, ETF links, attribute names."""

# XLS sheet name → commodity key
SHEET_MAP: dict[str, str] = {
    "Page 11": "US_Wheat",
    "Page 12": "US_Corn",
    "Page 13": "US_Sorghum_Barley_Oats",
    "Page 14": "US_Rice",
    "Page 15": "US_Soybeans",
    "Page 16": "US_Sugar",
    "Page 17": "US_Cotton",
    "Page 18": "World_Wheat",
    "Page 20": "World_Coarse_Grain",
    "Page 22": "World_Corn",
    "Page 24": "World_Rice",
    "Page 26": "World_Cotton",
    "Page 28": "World_Soybeans",
}

# Commodity key → related ETFs
# Active only: BAL/COTN delisted, NIB/JO/COW/RJA delisted or illiquid
COMMODITY_ETF_MAP: dict[str, list[str]] = {
    "US_Wheat": ["WEAT", "DBA", "TAGS"],
    "US_Corn": ["CORN", "DBA", "TAGS"],
    "US_Soybeans": ["SOYB", "DBA", "TAGS"],
    # US_Rice: no rice ETF exists — excluded
    "US_Cotton": ["COTN.MI", "DBA"],
    "US_Sugar": ["CANE", "DBA", "TAGS"],
    # US_Sorghum_Barley_Oats: not in any ETF index — excluded
    "World_Wheat": ["WEAT", "DBA"],
    "World_Corn": ["CORN", "DBA"],
    "World_Soybeans": ["SOYB", "DBA"],
    # World_Rice: no rice ETF — excluded
    "World_Cotton": ["COTN.MI", "DBA"],
    # World_Coarse_Grain: too broad, no direct ETF — excluded
}
# MOO (VanEck Agribusiness) tracks ag companies not commodity prices — excluded

# ETF → list of commodity keys (reverse lookup)
ETF_COMMODITY_MAP: dict[str, list[str]] = {}
for _commodity, _etfs in COMMODITY_ETF_MAP.items():
    for _etf in _etfs:
        ETF_COMMODITY_MAP.setdefault(_etf, []).append(_commodity)

# Canonical attribute names (rows in WASDE tables)
US_ATTRIBUTES = [
    "Area Planted",
    "Area Harvested",
    "Yield per Harvested Acre",
    "Beginning Stocks",
    "Production",
    "Imports",
    "Supply, Total",
    "Food",
    "Seed",
    "Feed and Residual",
    "Domestic, Total",
    "Exports",
    "Use, Total",
    "Ending Stocks",
    "Avg. Farm Price",
]

WORLD_ATTRIBUTES = [
    "Beginning Stocks",
    "Production",
    "Imports",
    "Domestic Feed",
    "Domestic Total",
    "Exports",
    "Ending Stocks",
]

# Countries in World sheets (order varies slightly by commodity)
WORLD_COUNTRIES_WHEAT = [
    "World", "World Less China", "United States", "Total Foreign",
    "Major Exporters", "Argentina", "Australia", "Canada",
    "European Union", "Russia", "Ukraine",
    "Major Importers", "Bangladesh", "Brazil", "China", "Japan",
    "N. Africa", "Nigeria", "Sel. Mideast", "Southeast Asia",
    "India", "Kazakhstan", "United Kingdom",
]

WORLD_COUNTRIES_CORN = [
    "World", "World Less China", "United States", "Total Foreign",
    "Major Exporters", "Argentina", "Brazil", "Russia",
    "South Africa", "Ukraine",
    "Major Importers", "Egypt", "European Union", "Japan",
    "Mexico", "Southeast Asia", "South Korea", "Canada", "China",
]
