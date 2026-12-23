"""Voice-query intelligence layer.

Turns any free-form farmer question (any phrasing, en/ml/ta/hi) into a grounded,
spoken-friendly answer by combining:
  1. Multilingual intent classification (keyword scoring, no hardcoded commands).
  2. Real data tools: mandi prices, harvest price forecast, crop-profit optimizer,
     weather baseline, government schemes.
  3. LLM phrasing in the user's language, with honest "data unavailable" fallbacks.
"""

import json
import re
from typing import Any, Dict, List, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.agents.llm_client import llm_client
from app.intelligence.constants import DISTRICT_CENTROIDS, ValidationStatus
from app.intelligence.processing.normalizer import normalize_commodity_name, normalize_district_name
from app.models.climate import WeatherObservation
from app.models.economics import MarketPriceTrend
from app.models.forecasting import ForecastModelVersion
from app.models.scheme import Scheme
from app.services.agmarknet_fetcher import agmarknet_fetcher
from app.services.data_fetcher import data_fetcher_service

# ---------------------------------------------------------------------------
# Language detection (script-based, works regardless of phrasing)
# ---------------------------------------------------------------------------

def detect_language(text: str) -> str:
    """Best-effort language detection from Unicode script ranges."""
    if not text:
        return "en"
    for ch in text:
        o = ord(ch)
        if 0x0D00 <= o <= 0x0D7F:
            return "ml"
        if 0x0B80 <= o <= 0x0BFF:
            return "ta"
        if 0x0900 <= o <= 0x097F:
            return "hi"
    return "en"


# ---------------------------------------------------------------------------
# Intent classification — keyword scoring across en/ml/ta/hi so synonyms and
# varied phrasing all map to the same intent.
# ---------------------------------------------------------------------------

_INTENT_KEYWORDS: Dict[str, List[str]] = {
    "market_price": [
        "price", "prices", "rate", "rates", " mandi", "mandi", "market", "markets",
        "how much", "cost of", "sell", "selling price", "current rate",
        "വില", "വിലകൾ", "വിപണി", "മാർക്കറ്റ്", "ചന്ത", "നിരക്ക്",
        "விலை", "விலைகள்", "சந்தை", "மண்டி",
        "भाव", "मंडी", "दाम", "रेट",
    ],
    "price_forecast": [
        "forecast", "predict", "prediction", "future price", "next month",
        "next week", "upcoming", "will price", "price going", "harvest price",
        "going to be", "expect", "outlook", "trend", "tomorrow",
        "പ്രവചനം", "വില പ്രവചനം", "ഭാവി", "ഭാവിവില", "ഭാവി വില",
        "അടുത്ത മാസം", "വരും മാസം", "നാളത്തെ വില", "നാളെ വില",
        "പ്രതീക്ഷിക്കുന്ന വില", "വില കൂട", "വില കുറ",
        "முன்னறிவிப்பு", "கணிப்பு", "எதிர்கால",
        "भविष्यवाणी", "पूर्वानुमान", "अगला",
    ],
    "best_crop": [
        "best crop", "which crop", "what crop", "suggest", "recommend",
        "recommendation", "what to grow", "what should i grow", "what to plant",
        "which is better", "more profit", "profitable", "earn", "income",
        "best option", "choose", "suitable crop", "advice",
        "ഏത് വിള", "എന്ത് വിള", "ഏത് കൃഷി", "എന്ത് കൃഷി", "മികച്ച വിള",
        "ലാഭം", "കൃഷി ചെയ്യാം", "നടാം", "ഉപദേശം",
        "எந்த பயிர்", "பரிந்துரை", "சிறந்த", "லாபம்", "ஆலோசனை",
        "कौन सी फसल", "सबसे अच्छी", "मुनाफ़ा", "सलाह", "बढ़त",
    ],
    "land_suitability": [
        "suitable", "suitability", "can i grow", "is this land", "my land",
        "soil", "this plot", "my farm", "my field", "fit for",
        "മണ്ണ്", "ഭൂമി", "അനുയോജ്യം", "അനുയോജ്യമാണോ", "കൃഷിയിടം", "നടാൻ കഴിയുമോ",
        "பொருத்தமான", "நிலம்", "வளர்க்க", "மண்",
        "उपयुक्त", "ज़मीन", "मिट्टी", "उगाना", "खेत",
    ],
    "weather": [
        "weather", "rain", "rainfall", "forecast", "temperature", "climate",
        "will it rain", "monsoon", "humidity", "wind", "storm", "drought",
        "കാലാവസ്ഥ", "മഴ", "ചൂട്", "താപനില", "വെയിൽ", "ഈർപ്പം",
        "കാറ്റ്", "വേനൽ", "മൺസൂൺ", "കൊടുങ്കാറ്റ്", "വെള്ളപ്പൊക്കം", "ഉഷ്ണതരംഗം",
        "வானிலை", "மழை", "வெப்பம்", "புயல்", "காலநிலை",
        "मौसम", "बारिश", "तापमान", "चक्रवात", "जलवायु",
    ],
    "scheme": [
        "scheme", "subsidy", "subsidies", "government scheme", "pmkisan",
        "kisan", "benefit", "welfare", "grant", "loan", "insurance",
        "pm-kisan", "fasal", "crop insurance",
        "പദ്ധതി", "സബ്സിഡി", "സർക്കാർ",
        "திட்டம்", "மானியம்", "அரசு",
        "योजना", "सब्सिडी", "सरकार", "अनुदान", "किसान",
    ],
}

# Priority order for tie-breaking when several intents score.
_INTENT_ORDER = [
    "market_price", "price_forecast", "best_crop", "land_suitability",
    "weather", "scheme",
]

# Multi-word names MUST come before single words so e.g. "black pepper" wins over "pepper"
# and "cluster beans" wins over "beans". ASCII entries use whole-word regex matching so
# e.g. "rice" never matches inside "price".
_COMMON_CROPS = [
    "cluster beans", "black pepper", "finger millet", "ladies finger",
    "bottle gourd", "bitter gourd", "snake gourd", "elephant yam",
    "green chilli", "bengal gram", "black gram", "green gram", "red gram",
    "paddy", "rice", "banana", "plantain", "coconut", "copra", "rubber",
    "pepper", "pineapple", "ginger", "turmeric", "tapioca", "yams",
    "vegetables", "vegetable", "tomato", "onion", "potato", "bhindi",
    "brinjal", "cabbage", "carrot", "cucumber", "pumpkin", "drumstick",
    "beans", "maize", "corn", "ragi", "jowar", "bajra", "wheat", "barley",
    "sugarcane", "cowpea", "greengram", "pulses", "cotton", "groundnut",
    "mustard", "sesamum", "coffee", "tea", "cardamom", "arecanut", "cocoa",
    "cashew", "millet", "papaya", "lemon",
    # Indic crop names
    "padippura", "padippu", "vaazhai", "thengu", "paruthi", "milagu",
    "nellikai", "panchamirtham", "valli", "keppai",
]


# Malayalam/Tamil/Hindi script aliases mapped to canonical English crop names.
# Multi-character/more-specific entries appear before shorter stems (e.g. കുരുമുളക് before മുളക്).
_INDIC_CROP_ALIASES: List[tuple[str, str]] = [
    # Malayalam
    ("നേന്ത്രപ്പഴം", "banana"),
    ("വാഴപ്പഴം", "banana"),
    ("നേന്ത്രൻ", "banana"),
    ("വാഴ", "banana"),
    ("ഇളനീർ", "tender coconut"),
    ("കൊപ്ര", "copra"),
    ("തെങ്ങിന്റെ", "coconut"),
    ("തെങ്ങിൻ", "coconut"),
    ("തെങ്ങ്", "coconut"),
    ("തേങ്ങ", "coconut"),
    ("നെല്ലിന്റെ", "paddy"),
    ("നെല്ലിന്", "paddy"),
    ("നെല്ല്", "paddy"),
    ("നെൽ", "paddy"),
    ("അരി", "rice"),
    ("ഇഞ്ചി", "ginger"),
    ("മരച്ചീനി", "tapioca"),
    ("കപ്പ", "tapioca"),
    ("നിലക്കടല", "groundnut"),
    ("കുരുമുളകിന്റെ", "black pepper"),
    ("കുരുമുളകിന്", "black pepper"),
    ("കുരുമുളക്", "black pepper"),
    ("മുളകിന്റെ", "chilli"),
    ("മുളക്", "chilli"),
    ("റബ്ബറിന്റെ", "rubber"),
    ("റബ്ബർ", "rubber"),
    ("റബറിന്റെ", "rubber"),
    ("റബർ", "rubber"),
    ("ഏലക്കായ്", "cardamom"),
    ("ഏലം", "cardamom"),
    ("അടക്ക", "arecanut"),
    ("കവുങ്ങ്", "arecanut"),
    ("തക്കാളി", "tomato"),
    ("സവാള", "onion"),
    ("ഉള്ളി", "onion"),
    ("മഞ്ഞളിന്റെ", "turmeric"),
    ("മഞ്ഞൾ", "turmeric"),
    ("പച്ചക്കറി", "vegetables"),
    ("കൈതച്ചക്ക", "pineapple"),
    ("ഉരുളക്കിഴങ്ങ്", "potato"),
    ("കാപ്പി", "coffee"),
    ("കശുവണ്ടി", "cashew"),
    ("കൊക്കോ", "cocoa"),
    ("പയർ", "cowpea"),
    ("വെണ്ടക്ക", "bhindi"),
    ("വെണ്ട", "bhindi"),
    # Tamil
    ("வாழை", "banana"),
    ("தென்னை", "coconut"),
    ("தேங்காய்", "coconut"),
    ("நெல்", "paddy"),
    ("இஞ்சி", "ginger"),
    ("மரவள்ளி", "tapioca"),
    ("நிலக்கடலை", "groundnut"),
    ("மிளகு", "black pepper"),
    ("தக்காளி", "tomato"),
    ("வெங்காயம்", "onion"),
    ("மஞ்சள்", "turmeric"),
    # Hindi
    ("केला", "banana"),
    ("नारियल", "coconut"),
    ("धान", "paddy"),
    ("अदरक", "ginger"),
    ("मूंगफली", "groundnut"),
    ("काली मिर्च", "black pepper"),
    ("टमाटर", "tomato"),
    ("प्याज", "onion"),
    ("हल्दी", "turmeric"),
]


def _score(text: str, keywords: List[str]) -> int:
    # Multi-word phrases carry more signal than single tokens.
    return sum(2 if " " in kw.strip() else 1 for kw in keywords if kw in text)


def classify_intent(question: str) -> str:
    """Classify a free-form question into an intent using multilingual keywords."""
    t = question.lower()
    scores = {intent: _score(t, kws) for intent, kws in _INTENT_KEYWORDS.items()}
    best_score = max(scores.values())
    if best_score <= 0:
        return "general"
    # Deterministic tie-break by priority order (forecast beats plain price, etc.)
    for intent in _INTENT_ORDER:
        if scores[intent] == best_score:
            return intent
    return "general"


def extract_crop(question: str) -> Optional[str]:
    """Best-effort crop/commodity extraction from the question text."""
    t = question.lower()
    for alias, canonical in _INDIC_CROP_ALIASES:
        if alias in t:
            return canonical
    for crop in _COMMON_CROPS:
        if crop.isascii():
            if re.search(rf"\b{re.escape(crop)}\b", t):
                return crop
        elif crop in t:
            return crop
    # Fall back: commodity phrase after "price/rate/market/cost of|for ..."
    m = re.search(
        r"(?:price|prices|rate|rates|market|cost)\s+(?:of|for)\s+([a-zA-Z][a-zA-Z\s-]{1,40}?)"
        r"(?:\s+(?:in|at|near|from|today|tomorrow|right\s+now)\b|[?.!,]|$)",
        t,
    )
    if m:
        candidate = " ".join(m.group(1).split()).strip("-")
        if candidate:
            return candidate
    return None


def _infer_forecast_horizon(question: str) -> int:
    """Infer monthly forecast horizon from English or Malayalam phrasing."""
    t = (question or "").lower()
    if any(tok in t for tok in (
        "6 month", "six month", "6-month", "half year", "harvest", "season",
        "ആറ് മാസം", "ആറുമാസം", "വിളവെടുപ്പ്", "സീസൺ",
    )):
        return 6
    if any(tok in t for tok in (
        "3 month", "three month", "3-month", "quarter",
        "മൂന്ന് മാസം", "മൂന്നുമാസം",
    )):
        return 3
    return 1


def _is_available_payload(result: Any) -> bool:
    """True only when a service dict represents actual available data."""
    if not isinstance(result, dict) or not result:
        return False
    status = str(result.get("status") or "").strip().lower()
    if status in ("unavailable", "insufficient_data", "error", "none"):
        return False
    return bool(status)


def _lookup_district_centroid(district: str) -> Optional[tuple[float, float]]:
    if not district.strip():
        return None
    norm = normalize_district_name(district.strip())
    for key in (norm, district.strip().title()):
        entry = DISTRICT_CENTROIDS.get(key)
        if entry:
            return (float(entry[1]), float(entry[2]))
    return None


# ---------------------------------------------------------------------------
# Data tools
# ---------------------------------------------------------------------------

def _latest_mandi_prices(db: Session, district: str, state: str, crop: Optional[str], limit: int = 5) -> List[Dict[str, Any]]:
    query = db.query(MarketPriceTrend).filter(
        (MarketPriceTrend.source_id.is_(None)) | (MarketPriceTrend.source_id != "demo_seed"),
        MarketPriceTrend.validation_status != ValidationStatus.REJECTED.value,
    )
    if district:
        norm_district = normalize_district_name(district.strip())
        query = query.filter(MarketPriceTrend.district.ilike(f"%{norm_district}%"))
    if state and state.strip().lower() not in ("india", "unknown"):
        query = query.filter(MarketPriceTrend.state.ilike(f"%{state.strip()}%"))
    if crop:
        norm_crop = normalize_commodity_name(crop)
        if norm_crop and norm_crop.lower() != crop.lower():
            query = query.filter(
                or_(
                    MarketPriceTrend.commodity_name.ilike(f"%{crop}%"),
                    MarketPriceTrend.commodity_name.ilike(f"%{norm_crop}%"),
                )
            )
        else:
            query = query.filter(MarketPriceTrend.commodity_name.ilike(f"%{crop}%"))

    rows = query.order_by(
        MarketPriceTrend.observation_date.desc(),
        MarketPriceTrend.fetched_at.desc(),
    ).limit(50).all()

    seen = set()
    out = []
    for r in rows:
        key = (r.commodity_name.lower(), (r.mandi_name or "").lower(), (r.variety or "").lower())
        if key in seen:
            continue
        seen.add(key)
        price = None
        for attr in ("modal_price", "max_price", "min_price"):
            v = getattr(r, attr, None)
            if v is not None:
                price = float(v)
                break
        out.append({
            "commodity": r.commodity_name,
            "mandi": r.mandi_name,
            "district": r.district,
            "price_inr_per_quintal": price,
            "observation_date": str(r.observation_date) if r.observation_date else None,
        })
        if len(out) >= limit:
            break
    return out


def _fetch_market_facts(db: Session, district: str, state: str, crop: Optional[str]) -> Dict[str, Any]:
    if not district.strip():
        return {"prices": [], "data_quality": "unavailable", "note": "no_farm_district"}
    facts = _latest_mandi_prices(db, district, state, crop)
    source = "database"
    if not facts:
        live = agmarknet_fetcher.fetch_live_mandi_prices(district=district or None, state=state or None, commodity=crop)
        live = [i for i in live if (i.get("district") or "").strip().casefold() == district.strip().casefold()]
        if crop:
            c = crop.lower()
            live = [i for i in live if c in i.get("commodity_name", "").lower() or i.get("commodity_name", "").lower() in c]
        facts = [{
            "commodity": i.get("commodity_name"),
            "mandi": i.get("market") or i.get("mandi"),
            "district": i.get("district"),
            "price_inr_per_quintal": i.get("modal_price") or i.get("max_price") or i.get("min_price"),
            "observation_date": i.get("arrival_date"),
        } for i in live[:5]]
        source = "agmarknet"
    return {"prices": facts, "source": source, "data_quality": "ok" if facts else "unavailable"}


def _fetch_forecast_facts(
    db: Session,
    district: str,
    crop: Optional[str],
    question: str = "",
) -> Dict[str, Any]:
    if not district.strip():
        return {"forecast": None, "data_quality": "unavailable", "note": "no_farm_district"}
    if not crop:
        return {"forecast": None, "data_quality": "unavailable", "note": "missing_crop"}
    horizon = _infer_forecast_horizon(question)
    norm_district = normalize_district_name(district.strip())
    from app.intelligence.forecasting.price_forecaster import price_forecaster_service
    try:
        result = price_forecaster_service.forecast_harvest_price(
            db=db, commodity=crop, district=norm_district,
            frequency="monthly", horizon=horizon, allow_validated_candidate=False,
            persist_history=False,
        )
        available = _is_available_payload(result)
        payload: Dict[str, Any] = {
            "forecast": result,
            "requested_horizon": horizon,
            "data_quality": "ok" if available else "unavailable",
        }
        if not available:
            norm_crop = normalize_commodity_name(crop)
            horizon_q = db.query(ForecastModelVersion.horizon).filter(
                ForecastModelVersion.district.ilike(norm_district),
                ForecastModelVersion.frequency == "monthly",
                ForecastModelVersion.passed_validation_gate.is_(True),
                ForecastModelVersion.deployment_status == "PROMOTED",
                or_(
                    ForecastModelVersion.commodity_name.ilike(f"%{crop}%"),
                    ForecastModelVersion.commodity_name.ilike(f"%{norm_crop}%"),
                ),
            ).distinct().all()
            available_horizons = sorted({int(h[0]) for h in horizon_q if h[0] is not None})
            if available_horizons:
                payload["available_horizons"] = available_horizons
        return payload
    except Exception:
        return {"forecast": None, "requested_horizon": horizon, "data_quality": "unavailable"}


def _fetch_optimizer_facts(db: Session, state: str, district: str, lat: Optional[float], lng: Optional[float]) -> Dict[str, Any]:
    """Do not present district-wide optimizer output as a farmer-specific crop pick.

    This legacy voice route has no plot area, soil test, irrigation, season choice,
    or farmer budget. The Crop Planner's authenticated auto-recommendation route
    has those inputs and applies its evidence gates, so voice should direct farmers
    there instead of reusing the same district-level answer for everyone.
    """
    missing = ["plot_area", "soil_and_water", "farmer_costs_and_budget"]
    if not district.strip():
        missing.append("confirmed_farm_location")
    return {
        "recommendations": None,
        "data_quality": "unavailable",
        "note": "farmer_specific_inputs_required",
        "missing_inputs": missing,
        "state": state or None,
        "district": district or None,
        "coordinates_available": lat is not None and lng is not None,
    }


def _latest_weather_observation(db: Session, district: str) -> Optional[Dict[str, Any]]:
    if not district.strip():
        return None
    norm_district = normalize_district_name(district.strip())
    rows = (
        db.query(WeatherObservation)
        .filter(
            WeatherObservation.district.ilike(norm_district),
            WeatherObservation.validation_status != ValidationStatus.REJECTED.value,
        )
        .order_by(WeatherObservation.observation_date.desc(), WeatherObservation.fetched_at.desc())
        .limit(10)
        .all()
    )
    for obs in rows:
        if (
            obs.temp_max_c is None
            and obs.temp_min_c is None
            and obs.temp_mean_c is None
            and obs.rainfall_mm is None
        ):
            continue
        return {
            "source": "weather_observations_db",
            "source_name": obs.source_name,
            "is_live": False,
            "observation_date": obs.observation_date.isoformat() if obs.observation_date else None,
            "observation_type": obs.observation_type,
            "spatial_precision": obs.spatial_precision,
            "temp_max_c": obs.temp_max_c,
            "temp_min_c": obs.temp_min_c,
            "temp_mean_c": obs.temp_mean_c,
            "rainfall_mm": obs.rainfall_mm,
            "relative_humidity_pct": obs.relative_humidity_pct,
            "wind_speed_max_kmh": obs.wind_speed_max_kmh,
            "et0_evapotranspiration_mm": obs.et0_evapotranspiration_mm,
            "data_quality": obs.data_quality,
        }
    return None


def _fetch_weather_facts(
    db: Optional[Session],
    district: str,
    lat: Optional[float],
    lng: Optional[float],
) -> Dict[str, Any]:
    has_caller_fix = lat is not None and lng is not None and (lat != 0.0 or lng != 0.0)
    eff_lat, eff_lng = (float(lat), float(lng)) if has_caller_fix else (None, None)
    spatial_precision = "FARM_COORDINATES" if has_caller_fix else None
    if eff_lat is None or eff_lng is None:
        centroid = _lookup_district_centroid(district)
        if centroid is not None:
            eff_lat, eff_lng = centroid
            spatial_precision = "DISTRICT_CENTROID"

    if eff_lat is not None and eff_lng is not None:
        try:
            w = data_fetcher_service.fetch_climate_baseline(eff_lat, eff_lng)
            if isinstance(w, dict) and w.get("is_live") is True and w.get("status") != "unavailable":
                return {
                    "weather": {**w, "spatial_precision": spatial_precision},
                    "data_quality": "ok",
                }
        except Exception:
            pass

    if db is not None and district.strip():
        try:
            obs = _latest_weather_observation(db, district)
            if obs is not None:
                return {
                    "weather": obs,
                    "data_quality": "historical",
                    "note": "latest_stored_observation_live_unavailable",
                }
        except Exception:
            pass

    if eff_lat is None or eff_lng is None:
        return {"weather": None, "data_quality": "unavailable", "note": "no_location"}
    return {"weather": None, "data_quality": "unavailable"}


def _fetch_scheme_facts(db: Session, state: str, question: str) -> Dict[str, Any]:
    q = db.query(Scheme).filter(Scheme.is_active.is_(True))
    if state and state.strip().lower() not in ("india", "unknown"):
        q = q.filter((Scheme.state.is_(None)) | (Scheme.state.ilike(f"%{state.strip()}%")))
    rows = q.limit(10).all()
    schemes = [{
        "name": r.name, "level": r.level, "category": r.category,
        "benefits": (r.benefits or [])[:3], "official_url": r.official_url,
    } for r in rows]
    return {"schemes": schemes, "data_quality": "ok" if schemes else "unavailable"}


# ---------------------------------------------------------------------------
# Answer composition
# ---------------------------------------------------------------------------

_FACT_BUILDERS = {
    "market_price": lambda db, q, st, dt, lat, lng, crop: _fetch_market_facts(db, dt, st, crop),
    "price_forecast": lambda db, q, st, dt, lat, lng, crop: _fetch_forecast_facts(db, dt, crop, q),
    "best_crop": lambda db, q, st, dt, lat, lng, crop: _fetch_optimizer_facts(db, st, dt, lat, lng),
    "land_suitability": lambda db, q, st, dt, lat, lng, crop: {
        "data_quality": "unavailable",
        "note": "plot_specific_soil_and_water_inputs_required",
        "missing_inputs": ["plot_boundary", "soil_test", "water_source"],
    },
    "weather": lambda db, q, st, dt, lat, lng, crop: _fetch_weather_facts(db, dt, lat, lng),
    "scheme": lambda db, q, st, dt, lat, lng, crop: _fetch_scheme_facts(db, st, q),
}

_FACT_LABELS = {
    "en": "Answer in English.",
    "ml": "മലയാളത്തിൽ ഉത്തരം നൽകുക.",
    "ta": "தமிழில் பதில் அளிக்கவும்.",
    "hi": "हिंदी में उत्तर दें।",
}


def gather_grounding_facts(
    db: Optional[Session],
    question: str,
    state: str = "",
    district: str = "",
    language: str = "",
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
) -> Dict[str, Any]:
    """Classify a question and gather canonical grounded facts shared by chat and voice."""
    lang = (language or "").lower()
    if lang.startswith("ml") or lang in ("malayalam", "മലയാളം"):
        lang = "ml"
    elif lang.startswith("ta") or lang == "tamil":
        lang = "ta"
    elif lang.startswith("hi") or lang == "hindi":
        lang = "hi"
    elif lang.startswith("en") or lang == "english":
        lang = "en"
    else:
        # Honor explicit Indian-language choices (including 3-letter BCP-47
        # codes) so Romanized speech and code-switching are not forced to English.
        code = lang.replace("_", "-").split("-", 1)[0]
        indian_languages = {
            "as": "Assamese", "bn": "Bengali", "brx": "Bodo", "doi": "Dogri",
            "gu": "Gujarati", "kn": "Kannada", "ks": "Kashmiri", "kok": "Konkani",
            "mai": "Maithili", "mni": "Manipuri", "mr": "Marathi", "ne": "Nepali",
            "or": "Odia", "pa": "Punjabi", "sa": "Sanskrit", "sat": "Santali",
            "sd": "Sindhi", "te": "Telugu", "ur": "Urdu",
        }
        lang = indian_languages.get(code, detect_language(question))

    intent = classify_intent(question)
    crop = extract_crop(question)

    facts: Dict[str, Any] = {}
    builder = _FACT_BUILDERS.get(intent)
    if builder:
        if db is None:
            facts = {"data_quality": "unavailable", "note": "no_database_session"}
        else:
            try:
                facts = builder(db, question, state or "", district or "", latitude, longitude, crop)
            except Exception:
                facts = {"data_quality": "unavailable"}
    else:
        intent = "general"

    facts_compact = {k: v for k, v in facts.items() if v not in (None, [], {})}
    return {
        "intent": intent,
        "crop": crop,
        "language": lang,
        "facts": facts,
        "facts_compact": facts_compact,
        "data_quality": facts.get("data_quality", "ok" if intent == "general" else "unavailable"),
    }


def _fallback_answer(intent: str, facts: Dict[str, Any], lang: str) -> str:
    """Honest template answer when the LLM is unavailable."""
    en = {
        "market_price": "I checked the latest mandi data, but no verified prices are available right now. Please check the Market screen for the latest rates.",
        "price_forecast": "A verified price forecast is not available yet. The app will show one once a validated forecasting model is promoted.",
        "best_crop": "I could not compute a reliable crop recommendation with the available data. Please try the Crop Income Planner with your land details.",
        "land_suitability": "I could not verify land suitability with the available data. Please add your farm location and soil details for a precise answer.",
        "weather": "Weather data is unavailable for this location right now. Please check the Weather screen.",
        "scheme": "I found government schemes you may be eligible for. Please check the Schemes screen for details and official links.",
        "general": "I am Agry-Key assistant. Ask me about mandi prices, crop profit, weather, or government schemes.",
    }
    ml = {
        "market_price": "ഏറ്റവും പുതിയ ചന്തവിലകൾ പരിശോധിച്ചു, ഇപ്പോൾ സ്ഥിരീകരിച്ച വില ലഭ്യമല്ല. പുതിയ നിരക്കുകൾക്കായി വിലകൾ സ്ക്രീൻ നോക്കൂ.",
        "price_forecast": "സ്ഥിരീകരിച്ച വില പ്രവചനം ഇപ്പോൾ ലഭ്യമല്ല. പരിശോധിച്ച മോഡൽ തയ്യാറാകുമ്പോൾ ആപ്പിൽ കാണിക്കും.",
        "best_crop": "ലഭ്യമായ വിവരങ്ങൾ കൊണ്ട് വിശ്വസനീയമായ വിള നിർദേശം കണക്കാക്കാനായില്ല. നിങ്ങളുടെ സ്ഥലവിവരങ്ങളോടെ വിള വരുമാന പ്ലാനർ ഉപയോഗിച്ചുനോക്കൂ.",
        "land_suitability": "ലഭ്യമായ വിവരങ്ങൾ കൊണ്ട് ഭൂമിയുടെ അനുയോജ്യത ഉറപ്പാക്കാനായില്ല. കൃത്യമായ ഉത്തരത്തിനായി കൃഷിയിടത്തിന്റെ സ്ഥലവും മണ്ണുവിവരങ്ങളും ചേർക്കൂ.",
        "weather": "ഈ സ്ഥലത്തേക്കുള്ള കാലാവസ്ഥാ വിവരം ഇപ്പോൾ ലഭ്യമല്ല. കാലാവസ്ഥ സ്ക്രീൻ പരിശോധിക്കൂ.",
        "scheme": "നിങ്ങൾക്ക് അർഹമായ സർക്കാർ പദ്ധതികൾ ഉണ്ട്. കൂടുതൽ വിവരങ്ങൾക്കും ഔദ്യോഗിക ലിങ്കുകൾക്കുമായി പദ്ധതികൾ സ്ക്രീൻ നോക്കൂ.",
        "general": "ഞാൻ Agry-Key സഹായിയാണ്. ചന്തവില, വിള ലാഭം, കാലാവസ്ഥ, സർക്കാർ പദ്ധതികൾ എന്നിവയെക്കുറിച്ച് ചോദിക്കാം.",
    }
    templates = ml if lang == "ml" else en
    text = templates.get(intent, templates["general"])
    if facts.get("prices"):
        p = facts["prices"][0]
        obs_date = p.get("observation_date") or ("ഏറ്റവും പുതിയത്" if lang == "ml" else "latest")
        mandi = p.get("mandi") or ("പ്രാദേശിക ചന്ത" if lang == "ml" else "the local mandi")
        if lang == "ml":
            text = (
                f"{mandi} ചന്തയിൽ {p.get('commodity')} വില ക്വിന്റലിന് ഏകദേശം ₹{p.get('price_inr_per_quintal')} ആണ് ({obs_date})."
                + (" വിവര ഉറവിടം: Agmarknet." if facts.get("source") == "agmarknet" else "")
            )
        else:
            text = (
                f"{p.get('commodity')} is around Rs.{p.get('price_inr_per_quintal')} per quintal "
                f"at {mandi} ({obs_date}). "
                + ("Data source: Agmarknet." if facts.get("source") == "agmarknet" else "")
            )
    elif isinstance(facts.get("weather"), dict) and facts["weather"].get("source") == "weather_observations_db":
        w = facts["weather"]
        obs_date = w.get("observation_date") or "unknown date"
        temp = w.get("temp_max_c") if w.get("temp_max_c") is not None else w.get("temp_mean_c")
        if lang == "ml":
            text = (
                f"തത്സമയ കാലാവസ്ഥ ഇപ്പോൾ ലഭ്യമല്ല. രേഖപ്പെടുത്തിയ അവസാന നിരീക്ഷണം ({obs_date}): "
                f"താപനില {temp}°C, മഴ {w.get('rainfall_mm')} mm."
            )
        else:
            text = (
                f"Live weather is unavailable right now. Latest stored observation ({obs_date}): "
                f"temperature {temp}°C, rainfall {w.get('rainfall_mm')} mm."
            )
    elif isinstance(facts.get("forecast"), dict) and _is_available_payload(facts["forecast"]):
        f = facts["forecast"]
        if lang == "ml":
            text = (
                f"{f.get('commodity')} പ്രതീക്ഷിക്കുന്ന വില {f.get('harvest_date')}-ന് "
                f"ഏകദേശം ₹{f.get('expected_price')} / {f.get('price_unit')} (കണക്കാക്കൽ)."
            )
        else:
            text = (
                f"Estimated {f.get('commodity')} price for {f.get('harvest_date')} is around "
                f"Rs.{f.get('expected_price')} per {f.get('price_unit')}."
            )
    return text


def _build_explainability_and_curiosity(
    *,
    intent: str,
    facts: Dict[str, Any],
    data_quality: str,
    lang: str,
    district: str,
    crop: Optional[str],
) -> Dict[str, Any]:
    """Build transparent evidence explanation, source citations, and a curious follow-up.

    Never fabricates sources or confidence: labels are strictly derived from the
    grounded facts already fetched for this turn.
    """
    is_ml = lang == "ml"
    sources: List[str] = []
    seen_sources = set()

    def _add_source(val: Any) -> None:
        if not isinstance(val, str):
            return
        cleaned = val.strip()
        if cleaned and cleaned.lower() not in seen_sources:
            seen_sources.add(cleaned.lower())
            sources.append(cleaned)

    is_live_seen = False
    prices = facts.get("prices") if isinstance(facts, dict) else None
    if isinstance(prices, list):
        for row in prices:
            if isinstance(row, dict):
                _add_source(row.get("official_source") or row.get("source"))
                if row.get("is_live") is True:
                    is_live_seen = True

    if isinstance(facts, dict):
        _add_source(facts.get("source"))
        if facts.get("is_live") is True:
            is_live_seen = True

    if data_quality != "ok" or (isinstance(facts, dict) and facts.get("available") is False):
        confidence_label = "LIMITED_EVIDENCE"
        why = (
            "ഇപ്പോൾ ഈ വിവരത്തിന് മതിയായ ഉറപ്പുള്ള രേഖകൾ ലഭ്യമല്ല."
            if is_ml
            else "Limited verified evidence is available for this question right now."
        )
    elif is_live_seen:
        confidence_label = "LIVE_VERIFIED"
        why = (
            f"{district or 'ഈ പ്രദേശ'}ത്തെ തത്സമയ വിവരങ്ങളുടെ അടിസ്ഥാനത്തിലാണ് ഈ മറുപടി."
            if is_ml
            else f"Based on live verified observations for {district or 'your area'}."
        )
    else:
        confidence_label = "HISTORICAL_REFERENCE"
        why = (
            f"{district or 'ഈ പ്രദേശ'}ത്തെ സംരക്ഷിച്ച പഴയ രേഖകളുടെ അടിസ്ഥാനത്തിലാണ് ഈ മറുപടി."
            if is_ml
            else f"Based on stored historical observations for {district or 'your area'}."
        )

    followup_map_en = {
        "market_price": "Want to compare this with a nearby mandi or check transport cost from your plot?",
        "price_forecast": "Would you like to compare another crop that may pay better for your plot size?",
        "weather": "Are you planning to spray, fertilize, or irrigate today?",
        "best_crop": "Have you done a recent soil test, and what is your water source — well, canal, or rainfed?",
        "land_suitability": "Have you planted this plot already, or are you still choosing the variety?",
        "scheme": "Are you looking for crop support, dairy, poultry, or equipment subsidies?",
    }
    followup_map_ml = {
        "market_price": "അടുത്തുള്ള മറ്റൊരു മണ്ടിയിലെ വിലയുമായി താരതമ്യം ചെയ്യണോ, അതോ യാത്രാച്ചെലവ് നോക്കണോ?",
        "price_forecast": "നിങ്ങളുടെ കൃഷിയിടത്തിന് ഇതിലും ലാഭകരമായ മറ്റൊരു വിള നോക്കണോ?",
        "weather": "ഇന്ന് മരുന്ന് തളിക്കാനോ നനയ്ക്കാനോ വളമിടാനോ പ്ലാനുണ്ടോ?",
        "best_crop": "അടുത്തിടെ മണ്ണുപരിശോധന നടത്തിയിട്ടുണ്ടോ? വെള്ളത്തിന് കിണറാണോ, തോടാണോ, മഴയാണോ ആശ്രയം?",
        "land_suitability": "ഈ സ്ഥലത്ത് വിള നട്ടിട്ടുണ്ടോ, അതോ ഇനം തിരഞ്ഞെടുക്കുകയാണോ?",
        "scheme": "വിള സഹായമാണോ, ക്ഷീര-കോഴി വളർത്തൽ സഹായമാണോ, അതോ ഉപകരണ സബ്‌സിഡിയാണോ വേണ്ടത്?",
    }
    if not district:
        curious_followup = (
            "ഏത് ജില്ലയിലോ ഗ്രാമത്തിലോ ആണ് നിങ്ങളുടെ കൃഷിയിടം?"
            if is_ml
            else "Which district or village is your farm in so I can check local data for you?"
        )
    elif is_ml:
        curious_followup = followup_map_ml.get(
            intent,
            f"{crop + ' സംബന്ധിച്ച് ' if crop else ''}നിങ്ങളുടെ കൃഷിയിടത്തിൽ ഇന്ന് ഏറ്റവും വലിയ ആവശ്യം എന്താണ്?",
        )
    else:
        curious_followup = followup_map_en.get(
            intent,
            f"What is the biggest thing on your mind for your farm{' with ' + crop if crop else ''} today?",
        )

    return {
        "why": why,
        "sources": sources,
        "confidence_label": confidence_label,
        "curious_followup": curious_followup,
    }


def answer_voice_query(
    db: Session,
    question: str,
    state: str = "",
    district: str = "",
    language: str = "",
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
) -> Dict[str, Any]:
    """Answer any free-form farmer question with grounded data, explainability, and curious follow-ups."""
    grounded = gather_grounding_facts(
        db=db,
        question=question,
        state=state,
        district=district,
        language=language,
        latitude=latitude,
        longitude=longitude,
    )
    lang = grounded["language"]
    intent = grounded["intent"]
    crop = grounded["crop"]
    facts = grounded["facts"]
    facts_compact = grounded["facts_compact"]

    explain = _build_explainability_and_curiosity(
        intent=intent,
        facts=facts,
        data_quality=grounded["data_quality"],
        lang=lang,
        district=district,
        crop=crop,
    )

    system = (
        "You are Agry-Key, a warm, curious, trustworthy farming companion — speak naturally like a "
        "smart village friend in a live voice conversation. "
        + _FACT_LABELS.get(lang, _FACT_LABELS["en"]) + " "
        "Briefly explain WHY (the exact observation or condition behind your answer), keep answers short "
        "(2–3 natural spoken sentences, under 75 words), and end with one curious, practical follow-up "
        "question that helps you learn the farmer's real plot context (soil test, water source, variety, "
        "planting stage, or selling plan). "
        "GROUNDING LAW: Use ONLY the provided data facts. If data is missing or unavailable, say so "
        "honestly and offer to open the right app screen (like Prices, Weather, Crop Planner, or Schemes). "
        "Distinguish historical stored observations (is_live=false) from live readings and mention the "
        "observation_date when present. Never invent prices, yields, or schemes. Use only the supplied "
        "farm location; if missing, politely ask which district or village they farm in."
    )
    prompt = (
        f"Farmer question: {question}\n"
        f"Farm location: {district or 'unknown'}, {state or 'unknown'}\n"
        f"Intent: {intent}\n"
        f"Detected crop: {crop or 'none'}\n"
        f"Evidence basis: {explain['confidence_label']}\n"
        f"Data facts (JSON): {json.dumps(facts_compact, default=str)[:3000]}"
    )

    answer = llm_client.generate_response(prompt=prompt, system_message=system)
    if not answer or answer == llm_client.UNAVAILABLE_RESPONSE:
        answer = _fallback_answer(intent, facts, lang)

    return {
        "answer": answer,
        "intent": intent,
        "language": lang,
        "crop": crop,
        "data_quality": grounded["data_quality"],
        "why": explain["why"],
        "sources": explain["sources"],
        "confidence_label": explain["confidence_label"],
        "curious_followup": explain["curious_followup"],
    }
