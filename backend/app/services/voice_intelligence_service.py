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
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.processing.normalizer import normalize_commodity_name
from app.models.economics import MarketPriceTrend
from app.models.scheme import Scheme
from app.services.agmarknet_fetcher import agmarknet_fetcher
from app.services.data_fetcher import data_fetcher_service
from app.services.financial_crop_optimizer import financial_crop_optimizer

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
        "പ്രവചനം", "ഭാവി", "വില",
        "முன்னறிவிப்பு", "கணிப்பு", "எதிர்கால", "விலை",
        "भविष्यवाणी", "पूर्वानुमान", "अगला", "कीमत",
    ],
    "best_crop": [
        "best crop", "which crop", "what crop", "suggest", "recommend",
        "recommendation", "what to grow", "what should i grow", "what to plant",
        "which is better", "more profit", "profitable", "earn", "income",
        "best option", "choose", "suitable crop", "advice",
        "ഏത് വിള", "എന്ത് വിള", "recommend", "income",
        "எந்த பயிர்", "பரிந்துரை", "சிறந்த", "லாபம்", "ஆலோசனை",
        "कौन सी फसल", "सबसे अच्छी", "मुनाफ़ा", "सलाह", "बढ़त",
    ],
    "land_suitability": [
        "suitable", "suitability", "can i grow", "is this land", "my land",
        "soil", "this plot", "my farm", "my field", "fit for",
        "my land", "my farm", "my field", "this land", "this plot",
        
        "பொருத்தமான", "நிலம்", "வளர்க்க", "மண்", 
        "उपयुक्त", "ज़मीन", "मिट्टी", "उगाना", "खेत",
    ],
    "weather": [
        "weather", "rain", "rainfall", "forecast", "temperature", "climate",
        "will it rain", "monsoon", "humidity", "wind", "storm", "drought",
        "weers", "regen", "temperatuur", "klimaat",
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


# ---------------------------------------------------------------------------
# Data tools
# ---------------------------------------------------------------------------

def _latest_mandi_prices(db: Session, district: str, state: str, crop: Optional[str], limit: int = 5) -> List[Dict[str, Any]]:
    query = db.query(MarketPriceTrend).filter(
        (MarketPriceTrend.source_id.is_(None)) | (MarketPriceTrend.source_id != "demo_seed"),
        MarketPriceTrend.validation_status != ValidationStatus.REJECTED.value,
    )
    if district:
        query = query.filter(MarketPriceTrend.district.ilike(f"%{district}%"))
    if state:
        query = query.filter(MarketPriceTrend.state.ilike(f"%{state}%"))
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


def _fetch_forecast_facts(db: Session, district: str, crop: str) -> Dict[str, Any]:
    if not district.strip():
        return {"forecast": None, "data_quality": "unavailable", "note": "no_farm_district"}
    from app.intelligence.forecasting.price_forecaster import price_forecaster_service
    try:
        result = price_forecaster_service.forecast_harvest_price(
            db=db, commodity=crop, district=district.strip(),
            frequency="monthly", horizon=6, allow_validated_candidate=False,
            persist_history=False,
        )
        return {"forecast": result, "data_quality": "ok" if result else "unavailable"}
    except Exception:
        return {"forecast": None, "data_quality": "unavailable"}


def _fetch_optimizer_facts(db: Session, state: str, district: str, lat: Optional[float], lng: Optional[float]) -> Dict[str, Any]:
    if not district.strip():
        return {"recommendations": None, "data_quality": "unavailable", "note": "no_farm_district"}
    try:
        result = financial_crop_optimizer.optimize(
            state=state or "", district=district or "", acreage=1.0,
            soil_type="UNSPECIFIED", water_source="UNSPECIFIED",
            latitude=lat or 0.0, longitude=lng or 0.0, db=db,
        )
        return {"recommendations": result, "data_quality": "ok" if result else "unavailable"}
    except Exception:
        return {"recommendations": None, "data_quality": "unavailable"}


def _fetch_weather_facts(lat: Optional[float], lng: Optional[float]) -> Dict[str, Any]:
    if lat is None or lng is None:
        return {"weather": None, "data_quality": "unavailable",
                "note": "no_location"}
    try:
        w = data_fetcher_service.fetch_climate_baseline(lat, lng)
        return {"weather": w, "data_quality": "ok" if w else "unavailable"}
    except Exception:
        return {"weather": None, "data_quality": "unavailable"}


def _fetch_scheme_facts(db: Session, state: str, question: str) -> Dict[str, Any]:
    q = db.query(Scheme).filter(Scheme.is_active.is_(True))
    if state:
        q = q.filter((Scheme.state.is_(None)) | (Scheme.state.ilike(f"%{state}%")))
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
    "price_forecast": lambda db, q, st, dt, lat, lng, crop: _fetch_forecast_facts(db, dt, crop or "paddy"),
    "best_crop": lambda db, q, st, dt, lat, lng, crop: _fetch_optimizer_facts(db, st, dt, lat, lng),
    "land_suitability": lambda db, q, st, dt, lat, lng, crop: _fetch_optimizer_facts(db, st, dt, lat, lng),
    "weather": lambda db, q, st, dt, lat, lng, crop: _fetch_weather_facts(lat, lng),
    "scheme": lambda db, q, st, dt, lat, lng, crop: _fetch_scheme_facts(db, st, q),
}

_FACT_LABELS = {
    "en": "Answer in English.",
    "ml": "മലയാളത്തിൽ ഉത്തരം നൽകുക.",
    "ta": "தமிழில் பதில் அளிக்கவும்.",
    "hi": "हिंदी में उत्तर दें।",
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
    text = en.get(intent, en["general"])
    if facts.get("prices"):
        p = facts["prices"][0]
        text = (f"{p.get('commodity')} is around Rs.{p.get('price_inr_per_quintal')} per quintal "
                f"at {p.get('mandi') or 'the local mandi'} ({p.get('observation_date') or 'latest'}). "
                + ("Data source: Agmarknet." if facts.get("source") == "agmarknet" else ""))
    return text


def answer_voice_query(
    db: Session,
    question: str,
    state: str = "",
    district: str = "",
    language: str = "",
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
) -> Dict[str, Any]:
    """Answer any free-form farmer question with grounded data + LLM phrasing."""
    lang = (language or "").lower() or detect_language(question)
    if lang not in ("en", "ml", "ta", "hi"):
        lang = "en"

    intent = classify_intent(question)
    crop = extract_crop(question)

    facts: Dict[str, Any] = {}
    builder = _FACT_BUILDERS.get(intent)
    if builder:
        try:
            facts = builder(db, question, state, district, latitude, longitude, crop)
        except Exception:
            facts = {"data_quality": "unavailable"}
    else:
        intent = "general"

    facts_compact = {k: v for k, v in facts.items() if v not in (None, [], {})}

    system = (
        "You are Agry-Key, a voice assistant for Indian farmers. "
        + _FACT_LABELS.get(lang, _FACT_LABELS["en"]) + " "
        "Use ONLY the provided data facts. If data is missing or unavailable, say so honestly and "
        "suggest the relevant app screen. Keep the answer under 90 words, conversational, and easy "
        "to hear aloud. Never invent prices, yields, or schemes. Use only the supplied farm "
        "location for local advice. If missing, ask the farmer to confirm their farm location."
    )
    prompt = (
        f"Farmer question: {question}\n"
        f"Farm location: {district or 'unknown'}, {state or 'unknown'}\n"
        f"Intent: {intent}\n"
        f"Detected crop: {crop or 'none'}\n"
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
        "data_quality": facts.get("data_quality", "ok" if intent == "general" else "unavailable"),
    }
