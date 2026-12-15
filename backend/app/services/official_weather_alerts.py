"""Official NDMA SACHET (IMD / SDMA) CAP 1.2 public weather alerts client.

Fetches state-level (Kerala) or national CAP RSS listings from India's official
NDMA SACHET portal, parses individual CAP 1.2 XML alerts safely without external
entity resolution, drops expired alerts, and maps them to IMD-aligned severity
levels (RED, HEAT_STROKE, ORANGE, YELLOW, ADVISORY).

Strictly fails closed: returns status="unavailable" with an empty alerts list on
network, parse, or timeout errors. Never fabricates alerts.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import re
from time import monotonic
from typing import Any, Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET

import httpx

logger = logging.getLogger(__name__)

CAP_NS = {"cap": "urn:oasis:names:tc:emergency:cap:1.2"}
IST_TZ = timezone(timedelta(hours=5, minutes=30))

KERALA_RSS_URL = "https://sachet.ndma.gov.in/cap_public_website/rss/rss_kerala.xml"
INDIA_RSS_URL = "https://sachet.ndma.gov.in/cap_public_website/rss/rss_india.xml"
CAP_XML_BASE_URL = "https://sachet.ndma.gov.in/cap_public_website/FetchXMLFile"
SOURCE_LABEL = "NDMA SACHET / IMD-SDMA CAP 1.2"

_IDENTIFIER_RE = re.compile(r"FetchXMLFile\?identifier=([A-Za-z0-9_-]{6,64})")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
_UNSAFE_XML_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", flags=re.IGNORECASE)

_LEVEL_PRIORITY = {
    "NONE": -1,
    "ADVISORY": 0,
    "YELLOW": 1,
    "ORANGE": 2,
    "HEAT_STROKE": 3,
    "RED": 4,
}

_HEAT_KEYWORDS = (
    "heat wave",
    "heatwave",
    "heat stroke",
    "sunstroke",
    "warm night",
    "extreme heat",
    "ഉഷ്ണതരംഗ",
    "സൂര്യാഘാത",
)

# Simple bounded TTL cache (key: feed_url -> (expires_monotonic, parsed_alerts))
_feed_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
_CACHE_TTL_SECONDS = 600.0
_MAX_CACHE_ENTRIES = 8


def _pick_feed_url(state: str) -> Tuple[str, int]:
    norm = (state or "").strip().lower()
    if norm in ("kerala", "keralam"):
        return KERALA_RSS_URL, 6
    return INDIA_RSS_URL, 10


def extract_alert_identifiers(rss_html_or_xml: str, limit: int = 6) -> List[str]:
    """Extract unique, validated FetchXMLFile alert identifiers from a SACHET feed page."""
    seen: List[str] = []
    for match in _IDENTIFIER_RE.finditer(rss_html_or_xml or ""):
        ident = match.group(1)
        if ident not in seen and _SAFE_ID_RE.fullmatch(ident):
            seen.append(ident)
        if len(seen) >= limit:
            break
    return seen


def classify_alert_level(
    *,
    severity: str,
    event: str,
    headline_en: str,
    headline_ml: str,
) -> str:
    """Map CAP severity/event/headline into UI alert levels (RED/HEAT_STROKE/ORANGE/YELLOW/ADVISORY)."""
    sev = (severity or "").strip().lower()
    blob = " ".join((event or "", headline_en or "", headline_ml or "")).lower()

    if "red alert" in blob or "extremely heavy" in blob or sev == "extreme":
        if any(k in blob for k in _HEAT_KEYWORDS):
            return "HEAT_STROKE"
        return "RED"
    if any(k in blob for k in _HEAT_KEYWORDS):
        return "HEAT_STROKE"
    if "orange alert" in blob or "very heavy" in blob or sev == "severe":
        return "ORANGE"
    if "yellow alert" in blob or "heavy rain" in blob or "thunderstorm" in blob or sev == "moderate":
        return "YELLOW"
    return "ADVISORY"


def _parse_iso_dt(value: Optional[str]) -> Optional[datetime]:
    if not value or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=IST_TZ)


def _cap_text(parent: ET.Element, tag: str) -> str:
    el = parent.find(f"cap:{tag}", CAP_NS)
    if el is not None and el.text:
        return " ".join(el.text.strip().split())
    return ""


def parse_cap_alert_xml(xml_text: str) -> Optional[Dict[str, Any]]:
    """Safely parse one CAP 1.2 XML alert payload into a normalized dictionary."""
    if not xml_text or _UNSAFE_XML_RE.search(xml_text):
        return None
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None

    status = _cap_text(root, "status")
    if status and status.lower() != "actual":
        return None

    identifier = _cap_text(root, "identifier")
    sender = _cap_text(root, "sender")
    sent = _cap_text(root, "sent")
    infos = root.findall("cap:info", CAP_NS)
    if not infos:
        return None

    en_info: Optional[ET.Element] = None
    ml_info: Optional[ET.Element] = None
    for info in infos:
        lang = _cap_text(info, "language").lower()
        if lang.startswith("en") and en_info is None:
            en_info = info
        elif lang.startswith("ml") and ml_info is None:
            ml_info = info
    primary = en_info or infos[0]

    event = _cap_text(primary, "event")
    severity = _cap_text(primary, "severity")
    urgency = _cap_text(primary, "urgency")
    certainty = _cap_text(primary, "certainty")
    effective = _cap_text(primary, "effective")
    expires = _cap_text(primary, "expires")
    instruction = _cap_text(primary, "instruction")
    headline_en = _cap_text(en_info, "headline") if en_info is not None else _cap_text(primary, "headline")
    headline_ml = _cap_text(ml_info, "headline") if ml_info is not None else ""
    description_en = _cap_text(en_info, "description") if en_info is not None else ""
    description_ml = _cap_text(ml_info, "description") if ml_info is not None else ""

    area_el = primary.find("cap:area", CAP_NS)
    area_desc = _cap_text(area_el, "areaDesc") if area_el is not None else ""

    level = classify_alert_level(
        severity=severity,
        event=event,
        headline_en=headline_en,
        headline_ml=headline_ml,
    )

    return {
        "identifier": identifier,
        "sender": sender or "NDMA SACHET",
        "sent": sent or None,
        "event": event or "Weather Alert",
        "severity": severity or "Unknown",
        "urgency": urgency or None,
        "certainty": certainty or None,
        "alert_level": level,
        "effective": effective or None,
        "expires": expires or None,
        "area_desc": area_desc,
        "headline_en": headline_en or description_en or event,
        "headline_ml": headline_ml or description_ml or "",
        "instruction": instruction or None,
        "official_source": SOURCE_LABEL,
        "is_official": True,
    }


def _district_matches_area(district: str, state: str, area_desc: str) -> bool:
    if not area_desc:
        return False
    area_l = area_desc.lower()
    dist_l = (district or "").strip().lower()
    if dist_l:
        if dist_l in area_l:
            return True
        # Handle common Kerala alternate spelling in bulletins (e.g. Thrissur/Trichur, Palakkad/Palghat)
        aliases = {
            "palakkad": ("palakad", "palghat"),
            "thrissur": ("thirssur", "trichur"),
            "kozhikode": ("calicut",),
            "thiruvananthapuram": ("trivandrum",),
            "kannur": ("cannanore",),
            "alappuzha": ("alleppey",),
            "kollam": ("quilon",),
            "ernakulam": ("kochi", "cochin"),
        }
        if any(a in area_l for a in aliases.get(dist_l, ())):
            return True
        return False
    state_l = (state or "").strip().lower()
    return bool(state_l and state_l in area_l)


def filter_active_alerts(
    alerts: List[Dict[str, Any]],
    *,
    state: str,
    district: str,
    now: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Keep only non-expired alerts matching the requested district (or state if no district)."""
    ref_now = now or datetime.now(IST_TZ)
    active: List[Dict[str, Any]] = []
    for alert in alerts:
        exp_dt = _parse_iso_dt(alert.get("expires"))
        if exp_dt is not None and exp_dt < ref_now:
            continue
        if not _district_matches_area(district, state, str(alert.get("area_desc") or "")):
            continue
        active.append(alert)
    active.sort(key=lambda a: _LEVEL_PRIORITY.get(str(a.get("alert_level") or "ADVISORY"), 0), reverse=True)
    return active


def highest_alert_level(alerts: List[Dict[str, Any]]) -> str:
    if not alerts:
        return "NONE"
    return max(
        (str(a.get("alert_level") or "ADVISORY") for a in alerts),
        key=lambda lvl: _LEVEL_PRIORITY.get(lvl, -1),
    )


async def fetch_official_weather_alerts(
    *,
    state: str = "Kerala",
    district: str = "",
    timeout_seconds: float = 4.0,
) -> Dict[str, Any]:
    """Fetch active official NDMA SACHET / IMD-SDMA CAP alerts for a district."""
    feed_url, max_items = _pick_feed_url(state)
    cached = _feed_cache.get(feed_url)
    parsed_all: Optional[List[Dict[str, Any]]] = None

    if cached is not None and cached[0] > monotonic():
        parsed_all = cached[1]
    else:
        try:
            async with httpx.AsyncClient(
                timeout=timeout_seconds,
                headers={"User-Agent": "AgryKey-Agriculture/1.0 (https://agrykey.in)"},
            ) as client:
                rss_resp = await client.get(feed_url)
                rss_resp.raise_for_status()
                ids = extract_alert_identifiers(rss_resp.text, limit=max_items)

                async def _fetch_one(ident: str) -> Optional[Dict[str, Any]]:
                    if not _SAFE_ID_RE.fullmatch(ident):
                        return None
                    try:
                        resp = await client.get(CAP_XML_BASE_URL, params={"identifier": ident})
                        resp.raise_for_status()
                        return parse_cap_alert_xml(resp.text)
                    except httpx.HTTPError:
                        return None

                fetched = await asyncio.gather(*(_fetch_one(i) for i in ids))
                parsed_all = [item for item in fetched if item is not None]
                if len(_feed_cache) >= _MAX_CACHE_ENTRIES:
                    _feed_cache.pop(next(iter(_feed_cache)))
                _feed_cache[feed_url] = (monotonic() + _CACHE_TTL_SECONDS, parsed_all)
        except Exception as exc:
            logger.warning("[OfficialWeatherAlerts] NDMA SACHET fetch failed: %s", exc)
            return {
                "status": "unavailable",
                "source": SOURCE_LABEL,
                "state": state,
                "district": district,
                "highest_level": "NONE",
                "alerts": [],
            }

    active = filter_active_alerts(parsed_all, state=state, district=district)
    return {
        "status": "available",
        "source": SOURCE_LABEL,
        "state": state,
        "district": district,
        "highest_level": highest_alert_level(active),
        "alerts": active,
    }
