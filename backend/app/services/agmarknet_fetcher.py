"""Agmarknet and official data.gov.in Mandi Price Ingestion Client."""

from datetime import datetime, timedelta, timezone
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

try:
    import httpx
except ImportError:
    httpx = None

from app.core.config import settings
from app.intelligence.constants import (
    DataQuality,
    SOURCE_DISTRICT_QUERY_MAP,
    SOURCE_STATE_QUERY_MAP,
)
from app.intelligence.ingestion.dataset_adapters import (
    AgmarknetMarketPriceAdapter,
    is_valid_resource_id,
    redact_secrets,
)

logger = logging.getLogger(__name__)

# Official APMC / Mandi archival reference baselines (2026-03-15 snapshot).
# Never tagged as LIVE or fresh.
PRIMARY_MANDI_DATASETS: List[Dict[str, Any]] = [
    # Kerala - Palakkad
    {"commodity_name": "Paddy (Dhan) Common", "sector": "CROP", "state": "Kerala", "district": "Palakkad", "mandi_name": "Palakkad APMC", "modal_price": 2820.0, "min_price": 2600.0, "max_price": 2950.0, "price_unit": "quintal"},
    {"commodity_name": "Coconut", "sector": "CROP", "state": "Kerala", "district": "Palakkad", "mandi_name": "Alathur Mandi", "modal_price": 32.0, "min_price": 28.0, "max_price": 35.0, "price_unit": "piece"},
    {"commodity_name": "Banana (Nendran)", "sector": "CROP", "state": "Kerala", "district": "Palakkad", "mandi_name": "Palakkad Mandi", "modal_price": 4200.0, "min_price": 3800.0, "max_price": 4500.0, "price_unit": "quintal"},
    {"commodity_name": "Raw Milk (Cow)", "sector": "DAIRY", "state": "Kerala", "district": "Palakkad", "mandi_name": "Milma Palakkad Union", "modal_price": 48.0, "min_price": 45.0, "max_price": 52.0, "price_unit": "liter"},
    {"commodity_name": "Eggs (Country)", "sector": "POULTRY", "state": "Kerala", "district": "Palakkad", "mandi_name": "Palakkad Wholesale", "modal_price": 6.8, "min_price": 6.0, "max_price": 7.5, "price_unit": "piece"},
    {"commodity_name": "Rohu / Freshwater Fish", "sector": "AQUACULTURE", "state": "Kerala", "district": "Palakkad", "mandi_name": "Matsyafed Palakkad", "modal_price": 180.0, "min_price": 160.0, "max_price": 210.0, "price_unit": "kg"},

    # Kerala - Thrissur
    {"commodity_name": "Paddy (Matta)", "sector": "CROP", "state": "Kerala", "district": "Thrissur", "mandi_name": "Thrissur APMC", "modal_price": 2850.0, "min_price": 2650.0, "max_price": 3000.0, "price_unit": "quintal"},
    {"commodity_name": "Nutmeg", "sector": "CROP", "state": "Kerala", "district": "Thrissur", "mandi_name": "Chalakudy Market", "modal_price": 450.0, "min_price": 400.0, "max_price": 500.0, "price_unit": "kg"},
    {"commodity_name": "Banana (Robusta)", "sector": "CROP", "state": "Kerala", "district": "Thrissur", "mandi_name": "Wadakkanchery Mandi", "modal_price": 2600.0, "min_price": 2300.0, "max_price": 2900.0, "price_unit": "quintal"},

    # Kerala - Ernakulam / Kochi
    {"commodity_name": "Pineapple (Vazhakulam)", "sector": "CROP", "state": "Kerala", "district": "Ernakulam", "mandi_name": "Vazhakulam Pineapple Market", "modal_price": 3800.0, "min_price": 3200.0, "max_price": 4400.0, "price_unit": "quintal"},
    {"commodity_name": "Black Tiger Shrimp", "sector": "AQUACULTURE", "state": "Kerala", "district": "Ernakulam", "mandi_name": "Cochin Fisheries Harbour", "modal_price": 420.0, "min_price": 380.0, "max_price": 480.0, "price_unit": "kg"},
    {"commodity_name": "Ginger (Green)", "sector": "CROP", "state": "Kerala", "district": "Ernakulam", "mandi_name": "Aluva Market", "modal_price": 6800.0, "min_price": 6200.0, "max_price": 7400.0, "price_unit": "quintal"},

    # Kerala - Wayanad
    {"commodity_name": "Robusta Coffee", "sector": "CROP", "state": "Kerala", "district": "Wayanad", "mandi_name": "Kalpetta Mandi", "modal_price": 185.0, "min_price": 170.0, "max_price": 205.0, "price_unit": "kg"},
    {"commodity_name": "Black Pepper", "sector": "CROP", "state": "Kerala", "district": "Wayanad", "mandi_name": "Sulthan Bathery Market", "modal_price": 620.0, "min_price": 580.0, "max_price": 670.0, "price_unit": "kg"},
    {"commodity_name": "Cardamom (Small)", "sector": "CROP", "state": "Kerala", "district": "Wayanad", "mandi_name": "Mananthavady Spices Market", "modal_price": 1650.0, "min_price": 1500.0, "max_price": 1800.0, "price_unit": "kg"},

    # Kerala - Kozhikode
    {"commodity_name": "Coconut (Copra)", "sector": "CROP", "state": "Kerala", "district": "Kozhikode", "mandi_name": "Vengeri Kozhikode APMC", "modal_price": 9400.0, "min_price": 8900.0, "max_price": 9800.0, "price_unit": "quintal"},
    {"commodity_name": "Arecanut", "sector": "CROP", "state": "Kerala", "district": "Kozhikode", "mandi_name": "Kozhikode Market", "modal_price": 32000.0, "min_price": 29000.0, "max_price": 34500.0, "price_unit": "quintal"},

    # Kerala - Kottayam
    {"commodity_name": "Natural Rubber (RSS-4)", "sector": "CROP", "state": "Kerala", "district": "Kottayam", "mandi_name": "Rubber Board Kottayam", "modal_price": 19200.0, "min_price": 18500.0, "max_price": 19800.0, "price_unit": "quintal"},
    {"commodity_name": "Cassava / Tapioca", "sector": "CROP", "state": "Kerala", "district": "Kottayam", "mandi_name": "Changanassery Mandi", "modal_price": 1800.0, "min_price": 1500.0, "max_price": 2100.0, "price_unit": "quintal"},

    # Kerala - Idukki
    {"commodity_name": "Cardamom", "sector": "CROP", "state": "Kerala", "district": "Idukki", "mandi_name": "Spices Park Bodinayakanur / Vandanmedu", "modal_price": 1850.0, "min_price": 1650.0, "max_price": 2100.0, "price_unit": "kg"},
    {"commodity_name": "Tea (CTC)", "sector": "CROP", "state": "Kerala", "district": "Idukki", "mandi_name": "Munnar Auction Center", "modal_price": 145.0, "min_price": 125.0, "max_price": 170.0, "price_unit": "kg"},

    # Kerala - Malappuram
    {"commodity_name": "Plantain (Banana)", "sector": "CROP", "state": "Kerala", "district": "Malappuram", "mandi_name": "Manjeri Wholesale Market", "modal_price": 3900.0, "min_price": 3500.0, "max_price": 4300.0, "price_unit": "quintal"},
    {"commodity_name": "Coconut Raw", "sector": "CROP", "state": "Kerala", "district": "Malappuram", "mandi_name": "Tirur APMC", "modal_price": 33.0, "min_price": 29.0, "max_price": 36.0, "price_unit": "piece"},

    # Kerala - Kannur
    {"commodity_name": "Cashew Nut (Raw)", "sector": "CROP", "state": "Kerala", "district": "Kannur", "mandi_name": "Iritty Cashew Market", "modal_price": 11500.0, "min_price": 10500.0, "max_price": 12500.0, "price_unit": "quintal"},
    {"commodity_name": "Pepper (Black)", "sector": "CROP", "state": "Kerala", "district": "Kannur", "mandi_name": "Taliparamba Mandi", "modal_price": 615.0, "min_price": 570.0, "max_price": 660.0, "price_unit": "kg"},

    # Kerala - Thiruvananthapuram
    {"commodity_name": "Red Amaranthus", "sector": "CROP", "state": "Kerala", "district": "Thiruvananthapuram", "mandi_name": "Chalakkal Vegetable Market", "modal_price": 2400.0, "min_price": 2000.0, "max_price": 2800.0, "price_unit": "quintal"},
    {"commodity_name": "Marine Fish (Mackerel)", "sector": "AQUACULTURE", "state": "Kerala", "district": "Thiruvananthapuram", "mandi_name": "Vizhinjam Fish Harbour", "modal_price": 160.0, "min_price": 140.0, "max_price": 190.0, "price_unit": "kg"},

    # Tamil Nadu - Coimbatore
    {"commodity_name": "Coconut", "sector": "CROP", "state": "Tamil Nadu", "district": "Coimbatore", "mandi_name": "Pollachi APMC", "modal_price": 36.0, "min_price": 32.0, "max_price": 40.0, "price_unit": "piece"},
    {"commodity_name": "Cotton (Kapas)", "sector": "CROP", "state": "Tamil Nadu", "district": "Coimbatore", "mandi_name": "Coimbatore Regulated Market", "modal_price": 7450.0, "min_price": 7000.0, "max_price": 7800.0, "price_unit": "quintal"},
    {"commodity_name": "Maize", "sector": "CROP", "state": "Tamil Nadu", "district": "Coimbatore", "mandi_name": "Sulur Market", "modal_price": 2350.0, "min_price": 2100.0, "max_price": 2500.0, "price_unit": "quintal"},
    {"commodity_name": "Tomato", "sector": "CROP", "state": "Tamil Nadu", "district": "Coimbatore", "mandi_name": "Mettupalayam Market", "modal_price": 2400.0, "min_price": 1900.0, "max_price": 2700.0, "price_unit": "quintal"},
    {"commodity_name": "Onion (Small)", "sector": "CROP", "state": "Tamil Nadu", "district": "Coimbatore", "mandi_name": "Coimbatore Wholesale Market", "modal_price": 3800.0, "min_price": 3400.0, "max_price": 4200.0, "price_unit": "quintal"},

    # Tamil Nadu - Madurai
    {"commodity_name": "Jasmine (Malli)", "sector": "CROP", "state": "Tamil Nadu", "district": "Madurai", "mandi_name": "Madurai Flower Market", "modal_price": 450.0, "min_price": 350.0, "max_price": 600.0, "price_unit": "kg"},
    {"commodity_name": "Paddy (Ponni)", "sector": "CROP", "state": "Tamil Nadu", "district": "Madurai", "mandi_name": "Madurai Regulated Market", "modal_price": 2750.0, "min_price": 2550.0, "max_price": 2900.0, "price_unit": "quintal"},

    # Karnataka - Bengaluru / Mysore
    {"commodity_name": "Tomato (Hybrid)", "sector": "CROP", "state": "Karnataka", "district": "Bengaluru", "mandi_name": "Kolar APMC Mandi", "modal_price": 1850.0, "min_price": 1500.0, "max_price": 2200.0, "price_unit": "quintal"},
    {"commodity_name": "Ragi (Finger Millet)", "sector": "CROP", "state": "Karnataka", "district": "Mysuru", "mandi_name": "Mysore APMC Bandipalya", "modal_price": 3400.0, "min_price": 3100.0, "max_price": 3650.0, "price_unit": "quintal"},

    # Maharashtra - Nashik / Pune
    {"commodity_name": "Onion (Nashik Red)", "sector": "CROP", "state": "Maharashtra", "district": "Nashik", "mandi_name": "Lasalgaon APMC", "modal_price": 2450.0, "min_price": 1800.0, "max_price": 2900.0, "price_unit": "quintal"},
    {"commodity_name": "Soyabean", "sector": "CROP", "state": "Maharashtra", "district": "Pune", "mandi_name": "Gultekdi Pune APMC", "modal_price": 4850.0, "min_price": 4500.0, "max_price": 5200.0, "price_unit": "quintal"},
]


class RateLimitError(RuntimeError):
    """Raised when an external data provider responds with HTTP 429 after retries."""


class DataGovApiError(RuntimeError):
    """Structured error from data.gov.in client with redacted error details."""

    def __init__(self, message: str, error_type: str = "API_ERROR", status_code: Optional[int] = None):
        super().__init__(redact_secrets(message))
        self.error_type = error_type
        self.status_code = status_code


class AgmarknetFetcher:
    """Official data.gov.in AGMARKNET client with pagination, retries, rate-limiting, and secret redaction."""

    def __init__(
        self,
        timeout_seconds: Optional[float] = None,
        max_retries: int = 3,
        adapter: Optional[AgmarknetMarketPriceAdapter] = None,
    ):
        self.timeout_seconds = float(timeout_seconds or getattr(settings, "DATA_GOV_IN_TIMEOUT_SECONDS", 15.0))
        self.max_retries = max(1, max_retries)
        self.api_key: Optional[str] = None
        self.resource_id: Optional[str] = None
        self.base_url = getattr(settings, "DATA_GOV_IN_BASE_URL", "https://api.data.gov.in/resource").rstrip("/")
        self.adapter = adapter or AgmarknetMarketPriceAdapter()

    @property
    def api_url(self) -> str:
        rid = self._effective_resource_id()
        return f"{self.base_url}/{rid}"

    def _effective_api_key(self) -> str:
        raw = (
            self.api_key
            if self.api_key is not None
            else (os.getenv("DATA_GOV_IN_API_KEY") or getattr(settings, "DATA_GOV_IN_API_KEY", "") or "")
        )
        return raw.strip()

    def _effective_resource_id(self) -> str:
        raw = (
            self.resource_id
            if self.resource_id is not None
            else (os.getenv("DATA_GOV_IN_RESOURCE_ID") or getattr(settings, "DATA_GOV_IN_RESOURCE_ID", "") or "")
        )
        return raw.strip()

    def is_configured(self) -> bool:
        key = self._effective_api_key()
        rid = self._effective_resource_id()
        return bool(key and key != "sample_key" and is_valid_resource_id(rid))

    def fetch_page(
        self,
        offset: int = 0,
        limit: int = 100,
        district: Optional[str] = None,
        state: Optional[str] = None,
        commodity: Optional[str] = None,
        arrival_date: Optional[str] = None,
        exact_filters: bool = True,
    ) -> Dict[str, Any]:
        """
        Fetches a single paginated slice from data.gov.in with full error handling,
        schema introspection, retry backoff, and strict secret redaction.
        """
        api_key = self._effective_api_key()
        resource_id = self._effective_resource_id()

        if not api_key or api_key == "sample_key":
            return {
                "status": "skipped",
                "http_status": None,
                "error_type": "CONFIG_MISSING",
                "error_message": "DATA_GOV_IN_API_KEY is not configured.",
                "resource_id": resource_id,
                "offset": offset,
                "limit": limit,
                "total": None,
                "count": 0,
                "has_more": False,
                "discovered_fields": [],
                "records": [],
            }

        if not resource_id:
            return {
                "status": "skipped",
                "http_status": None,
                "error_type": "RESOURCE_ID_MISSING",
                "error_message": "DATA_GOV_IN_RESOURCE_ID is not configured.",
                "resource_id": "",
                "offset": offset,
                "limit": limit,
                "total": None,
                "count": 0,
                "has_more": False,
                "discovered_fields": [],
                "records": [],
            }

        if not is_valid_resource_id(resource_id):
            return {
                "status": "error",
                "http_status": None,
                "error_type": "INVALID_RESOURCE_ID",
                "error_message": f"Invalid DATA_GOV_IN_RESOURCE_ID format: '{resource_id}'.",
                "resource_id": resource_id,
                "offset": offset,
                "limit": limit,
                "total": None,
                "count": 0,
                "has_more": False,
                "discovered_fields": [],
                "records": [],
            }

        if httpx is None:
            return {
                "status": "error",
                "http_status": None,
                "error_type": "MISSING_DEPENDENCY",
                "error_message": "httpx is required for data.gov.in HTTP requests.",
                "resource_id": resource_id,
                "offset": offset,
                "limit": limit,
                "total": None,
                "count": 0,
                "has_more": False,
                "discovered_fields": [],
                "records": [],
            }

        url = f"{self.base_url}/{resource_id}"
        params: Dict[str, Any] = {
            "api-key": api_key,
            "format": "json",
            "limit": max(1, int(limit)),
            "offset": max(0, int(offset)),
        }
        state_key = "filters[state.keyword]" if exact_filters else "filters[state]"
        district_key = "filters[district.keyword]" if exact_filters else "filters[district]"
        date_key = "filters[arrival_date.keyword]" if exact_filters else "filters[arrival_date]"

        if state and state.strip():
            raw_s = state.strip()
            params[state_key] = SOURCE_STATE_QUERY_MAP.get(raw_s.lower(), raw_s)
        if district and district.strip():
            raw_d = district.strip()
            params[district_key] = SOURCE_DISTRICT_QUERY_MAP.get(raw_d.lower(), raw_d)
        if commodity and commodity.strip():
            params["filters[commodity]"] = commodity.strip()
        if arrival_date and arrival_date.strip():
            params[date_key] = arrival_date.strip()

        now = datetime.now(timezone.utc)
        last_error_type = "API_ERROR"
        last_error_msg = "Unknown API error"
        last_status: Optional[int] = None

        for attempt in range(self.max_retries):
            try:
                headers = {
                    "User-Agent": "Mozilla/5.0 (compatible; AgryKey-DataClient/1.0)",
                    "Accept": "application/json",
                }
                with httpx.Client(timeout=self.timeout_seconds, headers=headers) as client:
                    resp = client.get(url, params=params)
                last_status = resp.status_code

                # Fail fast on auth or missing resource
                if resp.status_code in (401, 403):
                    msg = redact_secrets(
                        f"Authentication/authorization rejected by data.gov.in (HTTP {resp.status_code}).",
                        [api_key],
                    )
                    return {
                        "status": "error",
                        "http_status": resp.status_code,
                        "error_type": "AUTH_ERROR",
                        "error_message": msg,
                        "resource_id": resource_id,
                        "offset": offset,
                        "limit": limit,
                        "total": None,
                        "count": 0,
                        "has_more": False,
                        "discovered_fields": [],
                        "records": [],
                    }

                if resp.status_code == 404:
                    return {
                        "status": "error",
                        "http_status": 404,
                        "error_type": "NOT_FOUND",
                        "error_message": f"Resource '{resource_id}' not found on data.gov.in (HTTP 404).",
                        "resource_id": resource_id,
                        "offset": offset,
                        "limit": limit,
                        "total": None,
                        "count": 0,
                        "has_more": False,
                        "discovered_fields": [],
                        "records": [],
                    }

                if resp.status_code == 429:
                    retry_after = 2 ** attempt
                    try:
                        retry_after = float(resp.headers.get("Retry-After", retry_after))
                    except (TypeError, ValueError):
                        retry_after = 2 ** attempt
                    last_error_type = "RATE_LIMIT"
                    last_error_msg = f"data.gov.in rate limited (429), retry_after={retry_after}s"
                    if attempt < self.max_retries - 1:
                        time.sleep(min(retry_after, 5.0))
                        continue
                    return {
                        "status": "error",
                        "http_status": 429,
                        "error_type": last_error_type,
                        "error_message": redact_secrets(last_error_msg, [api_key]),
                        "resource_id": resource_id,
                        "offset": offset,
                        "limit": limit,
                        "total": None,
                        "count": 0,
                        "has_more": False,
                        "discovered_fields": [],
                        "records": [],
                    }

                if resp.status_code >= 500:
                    last_error_type = "SERVER_ERROR"
                    last_error_msg = f"data.gov.in server error (HTTP {resp.status_code})."
                    if attempt < self.max_retries - 1:
                        time.sleep(min(2 ** attempt, 4.0))
                        continue
                    return {
                        "status": "error",
                        "http_status": resp.status_code,
                        "error_type": last_error_type,
                        "error_message": redact_secrets(last_error_msg, [api_key]),
                        "resource_id": resource_id,
                        "offset": offset,
                        "limit": limit,
                        "total": None,
                        "count": 0,
                        "has_more": False,
                        "discovered_fields": [],
                        "records": [],
                    }

                if resp.status_code >= 400:
                    return {
                        "status": "error",
                        "http_status": resp.status_code,
                        "error_type": "HTTP_ERROR",
                        "error_message": redact_secrets(f"Unexpected HTTP {resp.status_code} from data.gov.in.", [api_key]),
                        "resource_id": resource_id,
                        "offset": offset,
                        "limit": limit,
                        "total": None,
                        "count": 0,
                        "has_more": False,
                        "discovered_fields": [],
                        "records": [],
                    }

                try:
                    payload = resp.json()
                except (ValueError, json.JSONDecodeError) as json_err:
                    return {
                        "status": "error",
                        "http_status": resp.status_code,
                        "error_type": "INVALID_JSON",
                        "error_message": redact_secrets(f"Invalid JSON from data.gov.in: {json_err}", [api_key]),
                        "resource_id": resource_id,
                        "offset": offset,
                        "limit": limit,
                        "total": None,
                        "count": 0,
                        "has_more": False,
                        "discovered_fields": [],
                        "records": [],
                    }

                if not isinstance(payload, dict):
                    return {
                        "status": "error",
                        "http_status": resp.status_code,
                        "error_type": "INVALID_JSON",
                        "error_message": "Expected JSON object payload from data.gov.in.",
                        "resource_id": resource_id,
                        "offset": offset,
                        "limit": limit,
                        "total": None,
                        "count": 0,
                        "has_more": False,
                        "discovered_fields": [],
                        "records": [],
                    }

                raw_records = payload.get("records", [])
                if not isinstance(raw_records, list):
                    raw_records = []

                total_raw = payload.get("total")
                try:
                    total_count = int(total_raw) if total_raw is not None else None
                except (TypeError, ValueError):
                    total_count = None

                discovered_fields: List[str] = []
                mapped_records: List[Dict[str, Any]] = []
                for r in raw_records:
                    if not isinstance(r, dict):
                        continue
                    if not discovered_fields:
                        discovered_fields = sorted(str(k) for k in r.keys())
                    mapped_records.append(
                        self.adapter.map_record(
                            raw=r,
                            fetched_at=now,
                            resource_id=resource_id,
                            fallback_state=state,
                            fallback_district=district,
                        )
                    )

                rec_count = len(mapped_records)
                if rec_count == 0:
                    has_more = False
                elif total_count is not None:
                    has_more = (offset + rec_count) < total_count
                else:
                    has_more = rec_count >= limit

                return {
                    "status": "ok",
                    "http_status": resp.status_code,
                    "error_type": None,
                    "error_message": None,
                    "resource_id": resource_id,
                    "offset": offset,
                    "limit": limit,
                    "total": total_count,
                    "count": rec_count,
                    "has_more": has_more,
                    "discovered_fields": discovered_fields,
                    "records": mapped_records,
                }
            except Exception as exc:
                is_timeout = "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower()
                last_error_type = "TIMEOUT" if is_timeout else "CONNECTION_ERROR"
                last_error_msg = redact_secrets(str(exc), [api_key])
                logger.warning(f"[AgmarknetFetcher] Attempt {attempt + 1}/{self.max_retries} failed ({last_error_type}): {last_error_msg}")
                if attempt < self.max_retries - 1:
                    time.sleep(min(2 ** attempt, 4.0))

        return {
            "status": "error",
            "http_status": last_status,
            "error_type": last_error_type,
            "error_message": redact_secrets(last_error_msg, [api_key]),
            "resource_id": resource_id,
            "offset": offset,
            "limit": limit,
            "total": None,
            "count": 0,
            "has_more": False,
            "discovered_fields": [],
            "records": [],
        }

    def fetch_from_data_gov_api(
        self,
        district: Optional[str] = None,
        state: Optional[str] = None,
        commodity: Optional[str] = None,
        arrival_date: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """Backward-compatible single-page fetch that raises RateLimitError/DataGovApiError on transport failures."""
        page = self.fetch_page(
            offset=offset,
            limit=limit,
            district=district,
            state=state,
            commodity=commodity,
            arrival_date=arrival_date,
        )
        if page["status"] == "skipped":
            return []
        if page["status"] == "error":
            if page["error_type"] == "RATE_LIMIT":
                raise RateLimitError(page["error_message"])
            raise DataGovApiError(
                page["error_message"] or "data.gov.in API request failed",
                error_type=page["error_type"] or "API_ERROR",
                status_code=page["http_status"],
            )
        return page["records"]

    def test_connectivity(
        self,
        state: Optional[str] = None,
        district: Optional[str] = None,
        limit: int = 10,
    ) -> Dict[str, Any]:
        """Tests live connectivity with a small request (limit=10) and reports redacted status & schema."""
        page = self.fetch_page(offset=0, limit=limit, district=district, state=state)
        return {
            "configured": self.is_configured(),
            "status": page["status"],
            "http_status": page["http_status"],
            "error_type": page["error_type"],
            "error_message": page["error_message"],
            "resource_id": page["resource_id"],
            "total_remote_records": page["total"],
            "sample_count": page["count"],
            "discovered_fields": page["discovered_fields"],
        }

    def fetch_live_mandi_prices(
        self,
        district: Optional[str] = None,
        state: Optional[str] = None,
        commodity: Optional[str] = None,
        allow_archive_fallback: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        Fetches normalized mandi prices from data.gov.in if configured.
        If unavailable and allow_archive_fallback is True, returns archival benchmark entries
        strictly marked is_live=False, is_fresh=False, data_quality="STALE" (never labeled LIVE).
        """
        try:
            live_records = self.fetch_from_data_gov_api(
                district=district,
                state=state,
                commodity=commodity,
            )
            if live_records:
                return live_records
        except Exception as e:
            logger.warning(f"[AgmarknetFetcher] Live API request failed: {redact_secrets(str(e), [self._effective_api_key()])}")

        if not allow_archive_fallback:
            return []

        results: List[Dict[str, Any]] = []
        clean_dist = district.strip().lower() if district else ""
        clean_state = state.strip().lower() if state else ""
        clean_comm = commodity.strip().lower() if commodity else ""

        for record in PRIMARY_MANDI_DATASETS:
            r_dist = record["district"].lower()
            r_state = record["state"].lower()
            r_comm = record["commodity_name"].lower()

            if clean_state and clean_state != r_state:
                continue
            if clean_dist and clean_dist not in r_dist and r_dist not in clean_dist:
                continue
            if clean_comm and clean_comm not in r_comm and r_comm not in clean_comm:
                continue

            entry = dict(record)
            entry["variety"] = None
            entry["grade"] = None
            entry["arrival_date"] = "2026-03-15"
            entry["observation_date"] = "2026-03-15"
            entry["arrival_quantity"] = None
            entry["official_source"] = "Agmarknet APMC Portal / State Marketing Board (Benchmark Archive)"
            entry["source_id"] = "agmarknet_archive_2026_03_15"
            entry["fetched_at"] = None
            entry["is_live"] = False
            entry["is_fresh"] = False
            entry["data_quality"] = DataQuality.STALE.value
            results.append(entry)

        return results

    def is_data_fresh(self, fetched_at: Optional[datetime], max_age_hours: int = 24) -> bool:
        """Verifies that the mandi price timestamp is present and less than max_age_hours old."""
        if fetched_at is None:
            return False
        now = datetime.now(timezone.utc)
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=timezone.utc)
        return timedelta(0) <= now - fetched_at <= timedelta(hours=max_age_hours)


agmarknet_fetcher = AgmarknetFetcher()
