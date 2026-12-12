"""Live PPAC petrol/diesel retail price source.

PPAC publishes a daily PDF ("DailyPriceMSHSD_Metro") on its RSP page containing
metro-city petrol and diesel prices. This module discovers the latest PDF link,
downloads it, parses the price table with pdfplumber, and emits records compatible
with FuelIngestor.ingest_records.

Coverage note: PPAC metro data covers Delhi, Mumbai, Chennai and Kolkata only.
Districts outside those states simply have no fuel rows — consumers must treat
missing fuel data as UNAVAILABLE rather than guessing.
"""

import io
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import requests

logger = logging.getLogger(__name__)

PPAC_RSP_PAGE_URL = (
    "https://ppac.gov.in/retail-selling-price-rsp-of-petrol-diesel-and-domestic-lpg"
    "/rsp-of-petrol-and-diesel-in-metro-cities-since-16-6-2017"
)

# PPAC metro cities -> state (used for state-level fallback lookups).
CITY_TO_STATE = {
    "Delhi": "Delhi",
    "Mumbai": "Maharashtra",
    "Chennai": "Tamil Nadu",
    "Kolkata": "West Bengal",
}
CITIES = list(CITY_TO_STATE.keys())

_DATE_RE = re.compile(r"(\d{2}-[A-Za-z]{3}-\d{2})")
# PPAC PDF splits numbers across spaces, e.g. "1 02.12" -> 102.12, "9 5.20" -> 95.20
_PRICE_RE = re.compile(r"(\d\s\d{1,2}\.\d{2}|\d{2,3}\.\d{2})")
_PDF_LINK_RE = re.compile(r"https://ppac\.gov\.in/uploads/[^\"'<>\s]+\.pdf", re.IGNORECASE)

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _parse_ppac_date(raw: str) -> Optional[datetime]:
    """Parse '10-Dec-26' -> datetime(2026, 12, 10)."""
    try:
        day_s, mon_s, yr_s = raw.split("-")
        month = _MONTHS.get(mon_s.lower()[:3])
        if month is None:
            return None
        year = 2000 + int(yr_s)
        return datetime(year, month, int(day_s))
    except (ValueError, AttributeError):
        return None


def _norm_price(token: str) -> Optional[float]:
    try:
        return float(token.replace(" ", ""))
    except (TypeError, ValueError):
        return None


def parse_ppac_price_line(line: str) -> List[Dict[str, Any]]:
    """Parse one PDF text line into up to 4 city records (petrol+diesel pair).

    Expected shape:
      <date> <4 petrol prices> <date> <4 diesel prices>
    Returns [] for headers/blank lines.
    """
    dates = list(_DATE_RE.finditer(line))
    if len(dates) < 2:
        return []

    effective = _parse_ppac_date(dates[0].group(1))
    if effective is None:
        return []

    petrol_prices = [_norm_price(t) for t in _PRICE_RE.findall(line[dates[0].end():dates[1].start()])]
    diesel_prices = [_norm_price(t) for t in _PRICE_RE.findall(line[dates[1].end():])]
    if len(petrol_prices) != len(CITIES) or len(diesel_prices) != len(CITIES):
        return []
    if any(p is None or p <= 0 for p in petrol_prices + diesel_prices):
        return []

    iso_date = effective.date().isoformat()
    records = []
    for city, petrol, diesel in zip(CITIES, petrol_prices, diesel_prices):
        records.append({
            "state": CITY_TO_STATE[city],
            "district": city,
            "city": city,
            "petrol_rate_per_liter": petrol,
            "diesel_rate_per_liter": diesel,
            "effective_date": iso_date,
            "date": iso_date,
            "official_source": "PPAC (Petroleum Planning & Analysis Cell)",
            "source_record_id": f"ppac_{iso_date}_{city.lower()}",
        })
    return records


def parse_ppac_pdf_text(text: str) -> List[Dict[str, Any]]:
    """Parse extracted PDF text into deduplicated fuel records."""
    records: List[Dict[str, Any]] = []
    seen = set()
    for line in text.splitlines():
        for rec in parse_ppac_price_line(line):
            key = (rec["effective_date"], rec["city"])
            if key in seen:
                continue
            seen.add(key)
            records.append(rec)
    return records


def _find_latest_pdf_url(html: str) -> Optional[str]:
    """Find the metro daily price PDF link on the PPAC RSP page."""
    links = _PDF_LINK_RE.findall(html)
    if not links:
        return None
    # Prefer the metro daily price file; fall back to any uploads PDF.
    metro = [l for l in links if "DailyPrice" in l or "MSHSD" in l]
    return metro[0] if metro else links[-1]


def fetch_ppac_fuel_records(timeout: int = 60) -> List[Dict[str, Any]]:
    """Download the latest PPAC metro price PDF and return parsed records."""
    page = requests.get(PPAC_RSP_PAGE_URL, timeout=timeout, headers={"User-Agent": "Agry-Key/1.0"})
    page.raise_for_status()
    pdf_url = _find_latest_pdf_url(page.text)
    if not pdf_url:
        logger.warning("[PPAC] No daily price PDF link found on RSP page")
        return []

    pdf_resp = requests.get(pdf_url, timeout=timeout * 2, headers={"User-Agent": "Agry-Key/1.0"})
    pdf_resp.raise_for_status()

    import pdfplumber  # lazy import — heavy dependency

    records: List[Dict[str, Any]] = []
    with pdfplumber.open(io.BytesIO(pdf_resp.content)) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            records.extend(parse_ppac_pdf_text(text))
    logger.info(f"[PPAC] Parsed {len(records)} fuel price records from {pdf_url}")
    return records
