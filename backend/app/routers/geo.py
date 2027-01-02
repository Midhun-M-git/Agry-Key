"""Zero-Touch Geolocation Language and Dialect Detection API router."""

from fastapi import APIRouter, HTTPException, Query
from geopy.geocoders import Nominatim

from app.core.regions import district_registry
from app.schemas.geo import GeoLanguageDetectRequest, GeoLanguageDetectResponse

router = APIRouter(prefix="/geo", tags=["Zero-Touch Geolocation & Language"])

_LANGUAGE_NAMES = {
    "ml": "Malayalam",
    "ta": "Tamil",
    "te": "Telugu",
    "kn": "Kannada",
    "hi": "Hindi",
    "mr": "Marathi",
    "gu": "Gujarati",
    "bn": "Bengali",
    "pa": "Punjabi",
    "en": "English",
}

_STATE_DEFAULT_LANGUAGES = {
    "kerala": ("ml", "palakkad_malayalam"),
    "tamil nadu": ("ta", "coimbatore_tamil"),
    "karnataka": ("kn", "kannada_standard"),
    "andhra pradesh": ("te", "telugu_standard"),
    "telangana": ("te", "telugu_standard"),
    "maharashtra": ("mr", "marathi_standard"),
    "gujarat": ("gu", "gujarati_standard"),
    "west bengal": ("bn", "bengali_standard"),
    "punjab": ("pa", "punjabi_standard"),
    "uttar pradesh": ("hi", "hindi_standard"),
    "madhya pradesh": ("hi", "hindi_standard"),
    "rajasthan": ("hi", "hindi_standard"),
    "bihar": ("hi", "hindi_standard"),
    "haryana": ("hi", "hindi_standard"),
    "delhi": ("hi", "hindi_standard"),
}

_geolocator = None


@router.get("/reverse")
def reverse_geocode(latitude: float, longitude: float):
    """Resolve GPS coordinates to a human-readable locality and district."""
    if not (6.0 <= latitude <= 38.0 and 68.0 <= longitude <= 98.0):
        raise HTTPException(status_code=422, detail="Coordinates are outside India")
    try:
        place = _get_geolocator().reverse(
            (latitude, longitude), exactly_one=True, addressdetails=True, language='en', timeout=3
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Reverse geocoding is temporarily unavailable") from exc
    if not place or not place.raw:
        raise HTTPException(status_code=404, detail="No address found for these coordinates")
    address = place.raw.get("address") or {}
    # The crop and market tables use English district keys. A city ward
    # cannot establish which agricultural district the plot belongs to.
    state = (address.get("state") or "").strip()
    district = next((value.strip() for key in ("state_district", "district", "county")
                     if isinstance(value := address.get(key), str) and value.strip()), "")
    if state.casefold() in {"kerala", "keralam"}:
        state = "Kerala"
        if district.casefold().endswith(" district"):
            district = district[:-len(" district")].strip()
    elif not district:
        district = address.get("city_district") or ""
    return {
        "latitude": latitude,
        "longitude": longitude,
        "locality": (
            address.get("village") or address.get("town") or address.get("suburb")
            or address.get("hamlet") or address.get("city") or ""
        ),
        "district": district,
        "state": state,
        "formatted_address": place.address or "",
    }


@router.get("/search")
def search_places(query: str = Query(..., min_length=2, max_length=180)):
    """Search Indian villages and towns through Nominatim for browser clients."""
    try:
        matches = _get_geolocator().geocode(
            query,
            exactly_one=False,
            limit=5,
            country_codes="in",
            addressdetails=True,
            timeout=5,
        ) or []
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Place search is temporarily unavailable") from exc

    results = []
    for match in matches:
        raw = match.raw if isinstance(match.raw, dict) else {}
        address = raw.get("address", {})
        results.append({
            "latitude": float(match.latitude),
            "longitude": float(match.longitude),
            "formatted_address": match.address,
            "locality": address.get("village") or address.get("town") or address.get("city") or "",
            "district": address.get("state_district") or address.get("district") or address.get("county") or "",
            "state": address.get("state") or "",
        })
    return {"results": results}


def _get_geolocator():
    global _geolocator
    if _geolocator is None:
        _geolocator = Nominatim(user_agent="agry-key-backend", timeout=2)
    return _geolocator


def _reverse_geocode(latitude: float, longitude: float) -> tuple[str, str, bool]:
    """Resolve coordinates to state and district using geopy Nominatim without default fallbacks."""
    if not latitude or not longitude:
        return "", "", False

    # Basic bounding box approximation for India
    if not (6.0 <= latitude <= 38.0 and 68.0 <= longitude <= 98.0):
        return "", "", False

    try:
        geolocator = _get_geolocator()
        location = geolocator.reverse((latitude, longitude), exactly_one=True, timeout=2)
        if location and location.raw:
            address = location.raw.get("address", {})
            state = address.get("state")
            district = (
                address.get("state_district")
                or address.get("district")
                or address.get("county")
                or address.get("city_district")
                or address.get("city")
            )
            if state and district:
                return state, district, True
            if state:
                return state, district or "", bool(district)
    except Exception:
        pass

    return "", "", False


@router.post("/detect-language", response_model=GeoLanguageDetectResponse)
def detect_language_from_gps(req: GeoLanguageDetectRequest):
    """Maps GPS latitude and longitude to state, district, regional language, and dialect pack."""
    state, district, is_detected = _reverse_geocode(req.latitude, req.longitude)
    if not is_detected or not state or not district:
        raise HTTPException(
            status_code=404,
            detail="Location could not be determined from coordinates. Manual district selection required."
        )

    provider = district_registry.get_provider_for_location(state, district)
    if provider is None:
        # Check district name across all registered providers
        provider = district_registry.get_provider(district)

    if provider:
        state = provider.state_name
        district = provider.district_name
        lang_code = provider.language_code
        dialect_pack = f"{district.lower()}_{lang_code}"
    else:
        # Lookup state default language
        st_clean = state.lower().strip()
        if st_clean in _STATE_DEFAULT_LANGUAGES:
            lang_code, dialect_pack = _STATE_DEFAULT_LANGUAGES[st_clean]
        else:
            lang_code, dialect_pack = "en", "english_standard"

    lang_name = _LANGUAGE_NAMES.get(lang_code, lang_code.capitalize())
    slang_pack = district_registry.get_slang_pack(district)
    if slang_pack:
        dialect_pack = slang_pack.get("dialect_pack_id", dialect_pack)

    return GeoLanguageDetectResponse(
        state=state,
        district=district,
        regional_language_code=lang_code,
        language_name=lang_name,
        dialect_pack_id=dialect_pack,
        audio_greeting_url=f"/api/v1/voice/greeting?lang={lang_code}&dialect={dialect_pack}",
        ui_translations={},
        is_detected=True,
        is_fallback=False,
    )
