"""Shared, fail-closed crop profile and observed-price availability disclosure."""

from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.intelligence.processing.evidence import market_evidence
from app.models.economics import MarketPriceTrend
from app.schemas.crop_advice import CropAdviceAvailability
from app.services.agricultural_data_service import agricultural_data_service


UNVERIFIED_CROP_OPTIONS = {
    "cotton": ("Cotton", "Cotton (Kapas)"),
    "maize": ("Maize",),
    "pulses": ("Pulses", "Cowpea", "Green gram", "Black gram", "Green gram (Moong)", "Black gram (Urd)"),
    "wheat": ("Wheat",),
}


def _has_observed_price(
    db: Optional[Session], *, crop_names: Iterable[str], state: Optional[str], district: Optional[str]
) -> bool:
    if db is None:
        return False
    names = [name for name in crop_names if name]
    if not names:
        return False
    query = db.query(MarketPriceTrend).filter(
        *market_evidence(),
        MarketPriceTrend.sector == "CROP",
        MarketPriceTrend.commodity_name.in_(names),
    )
    if state:
        query = query.filter(MarketPriceTrend.state.ilike(state.strip()))
    if district:
        query = query.filter(MarketPriceTrend.district.ilike(district.strip()))
    return query.first() is not None


def crop_advice_availability(
    crop_name: str,
    *,
    db: Optional[Session] = None,
    state: Optional[str] = None,
    district: Optional[str] = None,
    price_available: Optional[bool] = None,
) -> CropAdviceAvailability:
    profile = agricultural_data_service.get_crop_profile(crop_name)
    canonical_names = [crop_name]
    known_aliases = UNVERIFIED_CROP_OPTIONS.get(crop_name.strip().lower(), ())
    canonical_names.extend(known_aliases)
    if profile is not None:
        canonical_names.append(profile.canonical_market_name)
    has_price = price_available if price_available is not None else _has_observed_price(
        db, crop_names=dict.fromkeys(canonical_names), state=state, district=district
    )
    supported = profile is not None
    return CropAdviceAvailability(
        crop_id=profile.crop_id if profile else crop_name.strip().lower().replace(" ", "_"),
        crop=crop_name,
        price_available=bool(has_price),
        advice_available=supported,
        advice_unavailable_reason=(
            None
            if supported
            else f"No verified agronomic profile for '{crop_name}'; price data only and does not support suitability, yield, or profit recommendations."
        ),
    )


def price_only_crop_options(*, db: Optional[Session], state: str, district: str):
    return [
        crop_advice_availability(crop, db=db, state=state, district=district)
        for crop in ("Cotton", "Maize", "Pulses", "Wheat")
    ]
