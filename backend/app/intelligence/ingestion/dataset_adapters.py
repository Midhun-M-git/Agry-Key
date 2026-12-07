"""Extensible data.gov.in Dataset Adapters and Secret Redaction Utilities."""

from dataclasses import dataclass
from datetime import datetime
import re
from typing import Any, Dict, List, Optional


_API_KEY_PARAM_RE = re.compile(r"(api[-_]?key=)([^&\s\"']+)", flags=re.IGNORECASE)
_RESOURCE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{8,80}$")


def redact_secrets(text: Optional[str], secrets: Optional[List[Optional[str]]] = None) -> str:
    """Scrubs api-key query parameters and literal secret values from logs, errors, and reports."""
    if not text:
        return ""
    scrubbed = _API_KEY_PARAM_RE.sub(r"\1[REDACTED]", str(text))
    if secrets:
        for secret in secrets:
            s = (secret or "").strip()
            if s and len(s) >= 4:
                scrubbed = scrubbed.replace(s, "[REDACTED]")
    return scrubbed


def is_valid_resource_id(resource_id: Optional[str]) -> bool:
    if not resource_id:
        return False
    return bool(_RESOURCE_ID_RE.fullmatch(resource_id.strip()))


def _first_present(record: Dict[str, Any], keys: List[str]) -> Any:
    for k in keys:
        if k in record and record[k] not in (None, ""):
            return record[k]
    return None


def _parse_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


@dataclass
class DatasetAdapterSpec:
    category: str
    description: str
    resource_id_env: str
    implemented: bool = False
    notes: str = ""


class DataGovDatasetAdapter:
    """Base adapter interface for independent data.gov.in agricultural resources."""

    dataset_category: str = "generic"
    source_name: str = "data.gov.in"

    def map_record(
        self,
        raw: Dict[str, Any],
        fetched_at: datetime,
        resource_id: str,
        fallback_state: Optional[str] = None,
        fallback_district: Optional[str] = None,
    ) -> Dict[str, Any]:
        raise NotImplementedError


class AgmarknetMarketPriceAdapter(DataGovDatasetAdapter):
    """Maps AGMARKNET / data.gov.in daily variety-wise commodity price rows to MarketPriceTrend dicts."""

    dataset_category = "daily_mandi_prices"
    source_name = "Agmarknet Live API (data.gov.in)"

    # Agmarknet dataset 9ef84268-d588-465a-a308-a864a43d0070 reports prices in Rs/Quintal unless overridden.
    DEFAULT_UNIT_IF_UNSPECIFIED = "quintal"

    def map_record(
        self,
        raw: Dict[str, Any],
        fetched_at: datetime,
        resource_id: str,
        fallback_state: Optional[str] = None,
        fallback_district: Optional[str] = None,
    ) -> Dict[str, Any]:
        commodity = _first_present(raw, ["commodity", "Commodity", "commodity_name", "Commodity_Name"]) or ""
        variety = _first_present(raw, ["variety", "Variety"])
        grade = _first_present(raw, ["grade", "Grade"])
        state = _first_present(raw, ["state", "State"]) or fallback_state or ""
        district = _first_present(raw, ["district", "District"]) or fallback_district or ""
        market = _first_present(raw, ["market", "Market", "mandi_name", "Mandi_Name", "mandi"]) or ""
        arrival_date = _first_present(
            raw,
            ["arrival_date", "Arrival_Date", "price_date", "observation_date", "Reported_Date"],
        )
        modal = _parse_float(_first_present(raw, ["modal_price", "Modal_Price", "Modal_x0020_Price", "price"]))
        min_p = _parse_float(_first_present(raw, ["min_price", "Min_Price", "Min_x0020_Price", "minimum_price"]))
        max_p = _parse_float(_first_present(raw, ["max_price", "Max_Price", "Max_x0020_Price", "maximum_price"]))
        arrival_qty = _parse_float(
            _first_present(raw, ["arrival_quantity", "arrivals_in_qtl", "Arrivals", "arrival_qty", "Arrivals_in_Tonnes"])
        )
        arrival_unit = _first_present(raw, ["arrival_unit", "Arrival_Unit"]) or (
            "tonnes" if arrival_qty is not None else None
        )
        price_unit = _first_present(raw, ["price_unit", "Price_Unit", "unit", "Unit"]) or self.DEFAULT_UNIT_IF_UNSPECIFIED

        return {
            "commodity_name": str(commodity).strip(),
            "sector": str(_first_present(raw, ["sector", "Sector"]) or "CROP").strip().upper(),
            "state": str(state).strip(),
            "district": str(district).strip(),
            "mandi_name": str(market).strip(),
            "variety": str(variety).strip() if variety else None,
            "grade": str(grade).strip() if grade else None,
            "arrival_date": arrival_date,
            "observation_date": arrival_date,
            "arrival_quantity": arrival_qty,
            "arrival_unit": arrival_unit,
            "modal_price": modal,
            "min_price": min_p,
            "max_price": max_p,
            "price_unit": str(price_unit).strip().lower(),
            "official_source": self.source_name,
            "source_id": f"data_gov_in:{resource_id}",
            "resource_id": resource_id,
            "fetched_at": fetched_at,
            "is_live": True,
            "raw_record": raw,
        }


FUTURE_DATASET_ADAPTERS: Dict[str, DatasetAdapterSpec] = {
    "daily_mandi_prices": DatasetAdapterSpec(
        category="daily_mandi_prices",
        description="Variety-wise daily market prices (AGMARKNET / data.gov.in)",
        resource_id_env="DATA_GOV_IN_RESOURCE_ID",
        implemented=True,
        notes="Active in Phase 2.5 via AgmarknetMarketPriceAdapter.",
    ),
    "daily_mandi_arrivals": DatasetAdapterSpec(
        category="daily_mandi_arrivals",
        description="Daily mandi arrivals quantity dataset",
        resource_id_env="DATA_GOV_IN_ARRIVALS_RESOURCE_ID",
        implemented=False,
        notes="Planned adapter slot; requires dedicated resource ID and arrival schema validation.",
    ),
    "historical_rainfall": DatasetAdapterSpec(
        category="historical_rainfall",
        description="District-level historical rainfall records (IMD / Open-Meteo)",
        resource_id_env="OPEN_METEO_ARCHIVE_URL",
        implemented=True,
        notes="Active via WeatherIngestor (Phase 1).",
    ),
    "district_crop_production": DatasetAdapterSpec(
        category="district_crop_production",
        description="District-level crop area and production statistics (DES / data.gov.in)",
        resource_id_env="DATA_GOV_IN_CROP_PRODUCTION_RESOURCE_ID",
        implemented=True,
        notes="Active via CropProductionCsvAdapter & ProductionIngestor (M6.2).",
    ),
    "crop_yield_stats": DatasetAdapterSpec(
        category="crop_yield_stats",
        description="Official crop yield benchmarks by district and season",
        resource_id_env="DATA_GOV_IN_CROP_YIELD_RESOURCE_ID",
        implemented=True,
        notes="Active via ProductionIngestor calculated & reported yields (M6.2).",
    ),
    "fuel_prices": DatasetAdapterSpec(
        category="fuel_prices",
        description="PPAC state/district diesel and petrol retail prices",
        resource_id_env="PPAC_FUEL_SOURCE",
        implemented=True,
        notes="Active via FuelPriceCsvAdapter & FuelIngestor (M6.2).",
    ),
    "soil_spatial": DatasetAdapterSpec(
        category="soil_spatial",
        description="ISRIC SoilGrids v2.0 250m spatial soil property fallback",
        resource_id_env="SOILGRIDS_V2_API",
        implemented=True,
        notes="Active via SoilGridsAdapter & SoilIngestor (M6.2).",
    ),
    "cultivation_costs": DatasetAdapterSpec(
        category="cultivation_costs",
        description="Official cost of cultivation / CACP / State Agriculture cost datasets",
        resource_id_env="COST_INGESTION_SOURCE",
        implemented=True,
        notes="CSV adapter active via CostIngestor (Phase 1).",
    ),
    "soil_characteristics": DatasetAdapterSpec(
        category="soil_characteristics",
        description="District soil surveys and Soil Health Card aggregates",
        resource_id_env="REGIONAL_SOIL_SURVEY",
        implemented=True,
        notes="Active via DistrictRegionRegistry & FarmerSoilHealthCard.",
    ),
}

