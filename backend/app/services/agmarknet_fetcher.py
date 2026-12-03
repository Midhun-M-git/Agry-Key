"""Agmarknet and State Agricultural Marketing Boards Mandi Price Ingestion Client."""

from datetime import datetime, timedelta, timezone
import logging
import os
import time
from typing import Any, Dict, List, Optional

try:
    import httpx
except ImportError:
    httpx = None

from app.core.config import settings
from app.intelligence.constants import DataQuality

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


class AgmarknetFetcher:
    """Ingestion client for Agmarknet / data.gov.in APMC mandi prices with retries and provenance."""

    def __init__(self, timeout_seconds: int = 10, max_retries: int = 3):
        self.timeout_seconds = timeout_seconds
        self.max_retries = max(1, max_retries)
        self.api_key = os.getenv("DATA_GOV_IN_API_KEY") or getattr(settings, "DATA_GOV_IN_API_KEY", "") or ""
        resource_id = getattr(settings, "DATA_GOV_IN_RESOURCE_ID", "9ef84268-d588-465a-a308-a864a43d0070")
        self.api_url = f"https://api.data.gov.in/resource/{resource_id}"

    @staticmethod
    def _parse_float(value: Any) -> Optional[float]:
        if value is None or value == "":
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _effective_api_key(self) -> str:
        return (os.getenv("DATA_GOV_IN_API_KEY") or self.api_key or getattr(settings, "DATA_GOV_IN_API_KEY", "") or "").strip()

    def fetch_from_data_gov_api(
        self,
        district: Optional[str] = None,
        state: Optional[str] = None,
        commodity: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """
        Queries the official data.gov.in AGMARKNET API with exponential backoff and 429 handling.
        Raises RateLimitError or TimeoutError/httpx.HTTPError on unrecovered transport failures
        when called directly by ingestors, or returns empty list if no key is configured.
        """
        api_key = self._effective_api_key()
        if not api_key or api_key == "sample_key" or httpx is None:
            return []

        params: Dict[str, Any] = {
            "api-key": api_key,
            "format": "json",
            "limit": limit,
            "offset": offset,
        }
        if state:
            params["filters[state]"] = state.strip()
        if district:
            params["filters[district]"] = district.strip()
        if commodity:
            params["filters[commodity]"] = commodity.strip()

        now = datetime.now(timezone.utc)
        last_exc: Optional[Exception] = None

        for attempt in range(self.max_retries):
            try:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    resp = client.get(self.api_url, params=params)
                if resp.status_code == 429:
                    retry_after = float(resp.headers.get("Retry-After", 2 ** attempt))
                    last_exc = RateLimitError(f"data.gov.in rate limited (429), retry_after={retry_after}s")
                    if attempt < self.max_retries - 1:
                        time.sleep(min(retry_after, 5.0))
                        continue
                    raise last_exc
                resp.raise_for_status()
                payload = resp.json()
                raw_records = payload.get("records", []) if isinstance(payload, dict) else []
                results: List[Dict[str, Any]] = []
                for r in raw_records:
                    if not isinstance(r, dict):
                        continue
                    modal = self._parse_float(r.get("modal_price"))
                    min_p = self._parse_float(r.get("min_price"))
                    max_p = self._parse_float(r.get("max_price"))
                    arrival_qty = self._parse_float(r.get("arrival_quantity") or r.get("arrivals_in_qtl") or r.get("arrivals"))
                    arrival_date = r.get("arrival_date") or r.get("price_date") or r.get("observation_date")
                    results.append({
                        "commodity_name": r.get("commodity") or r.get("commodity_name") or "",
                        "sector": "CROP",
                        "state": r.get("state") or state or "",
                        "district": r.get("district") or district or "",
                        "mandi_name": r.get("market") or r.get("mandi_name") or "",
                        "variety": r.get("variety"),
                        "grade": r.get("grade"),
                        "arrival_date": arrival_date,
                        "observation_date": arrival_date,
                        "arrival_quantity": arrival_qty,
                        "arrival_unit": r.get("arrival_unit") or ("tonnes" if arrival_qty is not None else None),
                        "modal_price": modal,
                        "min_price": min_p,
                        "max_price": max_p,
                        "price_unit": r.get("price_unit") or "quintal",
                        "official_source": "Agmarknet Live API (data.gov.in)",
                        "source_id": "data_gov_in_agmarknet",
                        "fetched_at": now,
                        "is_live": True,
                        "is_fresh": True,
                        "data_quality": DataQuality.LIVE.value,
                        "raw_record": r,
                    })
                return results
            except RateLimitError:
                raise
            except Exception as exc:
                last_exc = exc
                logger.warning(f"[AgmarknetFetcher] API attempt {attempt + 1}/{self.max_retries} failed: {exc}")
                if attempt < self.max_retries - 1:
                    time.sleep(min(2 ** attempt, 4.0))

        if last_exc is not None:
            raise last_exc
        return []

    def fetch_live_mandi_prices(
        self,
        district: Optional[str] = None,
        state: Optional[str] = None,
        commodity: Optional[str] = None,
        allow_archive_fallback: bool = True,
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
            logger.warning(f"[AgmarknetFetcher] Live API request failed: {e}")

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
        return (now - fetched_at) < timedelta(hours=max_age_hours)


agmarknet_fetcher = AgmarknetFetcher()
