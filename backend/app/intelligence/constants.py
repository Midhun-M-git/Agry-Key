"""Phase 1 Agricultural Data Intelligence constants, enums, and normalization registries."""

from enum import Enum
from typing import Dict, Tuple


class DataQuality(str, Enum):
    LIVE = "LIVE"
    HISTORICAL = "HISTORICAL"
    ESTIMATED = "ESTIMATED"
    FARMER_PROVIDED = "FARMER_PROVIDED"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"


class ValidationStatus(str, Enum):
    VALID = "VALID"
    FLAGGED = "FLAGGED"
    REJECTED = "REJECTED"


VALID_PRICE_UNITS = {
    "quintal": "quintal",
    "qtl": "quintal",
    "rs/quintal": "quintal",
    "inr/quintal": "quintal",
    "100kg": "quintal",
    "kg": "kg",
    "kilogram": "kg",
    "rs/kg": "kg",
    "tonne": "tonne",
    "ton": "tonne",
    "metric ton": "tonne",
    "piece": "piece",
    "nos": "piece",
    "number": "piece",
    "liter": "liter",
    "litre": "liter",
    "l": "liter",
    "dozen": "dozen",
}

VALID_COST_UNITS = {
    "inr/acre": "INR/acre",
    "rs/acre": "INR/acre",
    "inr/hectare": "INR/hectare",
    "rs/hectare": "INR/hectare",
    "inr/ha": "INR/hectare",
    "inr/kg": "INR/kg",
    "rs/kg": "INR/kg",
    "inr/quintal": "INR/quintal",
    "rs/quintal": "INR/quintal",
    "inr/day": "INR/day",
    "rs/day": "INR/day",
    "inr/liter": "INR/liter",
    "rs/liter": "INR/liter",
    "inr/unit": "INR/unit",
    "inr/bag": "INR/bag",
    "inr/kwh": "INR/kWh",
}

COMMODITY_ALIASES: Dict[str, str] = {
    "paddy(dhan)(common)": "Paddy (Dhan) Common",
    "paddy (dhan)(common)": "Paddy (Dhan) Common",
    "paddy (dhan) common": "Paddy (Dhan) Common",
    "paddy common": "Paddy (Dhan) Common",
    "paddy": "Paddy (Dhan) Common",
    # Keep milled "Rice" separate from unmilled "Paddy (Dhan) Common" so market prices are never conflated.
    "banana": "Banana",
    "banana - nendran": "Banana (Nendran)",
    "banana(nendran)": "Banana (Nendran)",
    "banana (nendran)": "Banana (Nendran)",
    "nendran banana": "Banana (Nendran)",
    "banana - green": "Banana (Green)",
    "coconut": "Coconut",
    "tender coconut": "Tender Coconut",
    "copra": "Coconut (Copra)",
    "coconut (copra)": "Coconut (Copra)",
    "black pepper": "Black Pepper",
    "pepper": "Black Pepper",
    "pepper garbled": "Black Pepper",
    "ginger(green)": "Ginger (Green)",
    "ginger (green)": "Ginger (Green)",
    "tapioca": "Cassava / Tapioca",
    "cassava / tapioca": "Cassava / Tapioca",
    # Align the price normaliser with the agronomic catalog
    # (agricultural_data_service maps peanut -> groundnut) so Groundnut
    # prices are not fragmented across spelling variants.
    "groundnut": "Groundnut",
    "peanut": "Groundnut",
    "peanuts": "Groundnut",
    "tomato": "Tomato",
    "onion": "Onion",
    "arecanut(betelnut/supari)": "Arecanut",
    "arecanut": "Arecanut",
    "rubber": "Natural Rubber",
    "natural rubber (rss-4)": "Natural Rubber (RSS-4)",
    "cardamom": "Cardamom",
}

# Exact source -> canonical location mappings (no broad fuzzy matching)
STATE_EXACT_ALIASES: Dict[str, str] = {
    "keralam": "Kerala",
}

DISTRICT_EXACT_ALIASES: Dict[str, str] = {
    "palakad": "Palakkad",
    "thirssur": "Thrissur",
    "kasargod": "Kasaragod",
    "kozhikode(calicut)": "Kozhikode",
}

# Exact canonical -> source API query mappings for data.gov.in
SOURCE_STATE_QUERY_MAP: Dict[str, str] = {
    "kerala": "Keralam",
    "keralam": "Keralam",
}

SOURCE_DISTRICT_QUERY_MAP: Dict[str, str] = {
    "palakkad": "Palakad",
    "thrissur": "Thirssur",
    "kasaragod": "Kasargod",
    "kozhikode": "Kozhikode(Calicut)",
    "palakad": "Palakad",
    "ernakulam": "Ernakulam",
}

# Reference district centroids used ONLY when exact farmer coordinates are unavailable
# (explicitly tagged spatial_precision="DISTRICT_CENTROID")
DISTRICT_CENTROIDS: Dict[str, Tuple[str, float, float]] = {
    "Palakkad": ("Kerala", 10.7867, 76.6547),
    "Thrissur": ("Kerala", 10.5276, 76.2144),
    "Ernakulam": ("Kerala", 9.9816, 76.2999),
    "Kozhikode": ("Kerala", 11.2588, 75.7804),
    "Wayanad": ("Kerala", 11.6854, 76.1320),
    "Kannur": ("Kerala", 11.8745, 75.3704),
    "Malappuram": ("Kerala", 11.0510, 76.0711),
    "Coimbatore": ("Tamil Nadu", 11.0168, 76.9558),
    "Madurai": ("Tamil Nadu", 9.9252, 78.1198),
    "Salem": ("Tamil Nadu", 11.6643, 78.1460),
    "Thanjavur": ("Tamil Nadu", 10.7870, 79.1378),
    "Tirunelveli": ("Tamil Nadu", 8.7139, 77.7567),
}

