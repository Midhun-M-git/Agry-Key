"""Emergency veterinary hospital and doctor contact discovery router."""

from datetime import date
from typing import List, Optional
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.service import VeterinaryService
from app.services.irrigation_energy_estimator import (
    DEFAULT_DIESEL_LITERS_PER_KWH,
    DEFAULT_EFFECTIVE_RAINFALL_RATIO,
    IrrigationMethod,
    PumpType,
    estimate_irrigation_energy,
)

router = APIRouter(prefix="/services", tags=["Agricultural & Veterinary Services"])


class VeterinaryServiceResponse(BaseModel):
    id: int
    clinic_name: str
    doctor_name: str
    district: str
    sub_district: str
    phone_number: str
    latitude: float
    longitude: float
    service_type: str

    model_config = ConfigDict(from_attributes=True)


@router.get("/veterinary", response_model=List[VeterinaryServiceResponse])
def get_veterinary_contacts(
    district: Optional[str] = Query(default=None),
    sub_district: Optional[str] = Query(default=None),
    service_type: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Retrieve nearby veterinary hospitals, specialists, and emergency phone contacts."""
    query = db.query(VeterinaryService)
    if district:
        query = query.filter(VeterinaryService.district.ilike(f"%{district.strip()}%"))
    if sub_district:
        query = query.filter(VeterinaryService.sub_district.ilike(f"%{sub_district.strip()}%"))
    if service_type:
        query = query.filter(VeterinaryService.service_type.ilike(f"%{service_type.strip()}%"))

    results = query.all()
    return results


import time
import httpx

_latest_release_cache = {
    "timestamp": 0.0,
    "data": None,
}


@router.get("/app-update")
async def check_app_update():
    """Return only the latest release metadata actually published by GitHub."""
    now = time.time()
    cached = _latest_release_cache["data"]
    if cached and now - _latest_release_cache["timestamp"] < 300:
        return dict(cached)

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            response = await client.get(
                "https://api.github.com/repos/Midhun-M-git/Agry-Key/releases/latest",
                headers={"Accept": "application/vnd.github+json", "User-Agent": "AgryKeyApp"},
            )
        if response.status_code != 200:
            raise RuntimeError(f"GitHub release lookup returned HTTP {response.status_code}")

        release = response.json()
        tag = release.get("tag_name")
        if not isinstance(tag, str) or not tag.strip():
            raise RuntimeError("GitHub release has no tag")
        html_url = release.get("html_url")
        assets = release.get("assets") or []
        apk = next(
            (asset for asset in assets if str(asset.get("name", "")).lower().endswith(".apk")
             and asset.get("browser_download_url")),
            None,
        )
        data = {
            "status": "ok",
            "latest_version": tag,
            "release_title": release.get("name") or tag,
            "release_notes": release.get("body") or "No release notes were published.",
            "published_at": release.get("published_at"),
            "download_url": apk.get("browser_download_url") if apk else None,
            "html_url": html_url,
        }
        _latest_release_cache["timestamp"] = now
        _latest_release_cache["data"] = data
        return data
    except Exception as exc:
        print(f"[Update-Service] Release lookup unavailable: {exc}")
        if cached:
            return dict(cached)
        return {
            "status": "unavailable",
            "latest_version": None,
            "release_title": None,
            "release_notes": None,
            "published_at": None,
            "download_url": None,
            "html_url": None,
        }

@router.get("/experts")
def get_agricultural_experts(district: Optional[str] = Query(default=None)):
    """No verified expert directory is currently configured."""
    return []

@router.get("/equipment")
def get_equipment_rentals(
    district: Optional[str] = Query(default=None),
    equipment_type: Optional[str] = Query(default=None),
):
    """No verified equipment registry is currently configured."""
    return []

@router.get("/farmers")
def get_farmers_directory(
    district: Optional[str] = Query(default=None),
    crop: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Returns verified farmers and producer organizations registered on the platform."""
    from app.models.user import FarmerProfile, User, UserRole
    from app.models.marketplace import Product

    query = (
        db.query(User, FarmerProfile)
        .join(FarmerProfile, User.id == FarmerProfile.user_id)
        .filter(User.role == UserRole.FARMER, User.is_active.is_(True))
    )

    if district and district.strip().lower() not in ("all", ""):
        query = query.filter(FarmerProfile.district.ilike(f"%{district.strip()}%"))

    rows = query.limit(30).all()
    results = []
    for user, prof in rows:
        products = db.query(Product).filter(
            Product.farmer_id == user.id,
            Product.is_active.is_(True),
        ).all()
        listed_crops = sorted({product.crop_type for product in products if product.crop_type})
        raw_phone = (user.phone_number or "").strip()
        phone_masked = f"+91 {raw_phone[-10:-4]}****" if len(raw_phone) >= 10 else None
        results.append({
            "farmer_id": user.id,
            "farmer_name": user.full_name,
            "crop": ", ".join(listed_crops) if listed_crops else None,
            "district": prof.district,
            "state": prof.state,
            "village": prof.village or prof.sub_district or "",
            "phone_masked": phone_masked,
        })

    if crop and crop.strip():
        c_clean = crop.strip().lower()
        matched = [f for f in results if f.get("crop") and c_clean in f["crop"].lower()]
        return matched

    return results


@router.get("/reviews")
def get_verified_reviews(limit: int = 10, db: Session = Depends(get_db)):
    """Return completed order count; no ratings or reviews are stored yet."""
    from app.models.order import Order, OrderStatus
    completed = db.query(Order).filter(Order.status == OrderStatus.DELIVERED).count()
    return {
        "farmer_trust_score": None,
        "completed_orders_count": completed,
        "verified_buyers_count": None,
        "reviews": [],
        "reviews_status": "not_configured",
    }


class IrrigationEnergyEstimateRequest(BaseModel):
    area_hectares: Optional[float] = Field(default=None, gt=0)
    area_acres: Optional[float] = Field(default=None, gt=0)
    crop_kc: float = Field(..., gt=0, le=3.0)
    irrigation_method: IrrigationMethod
    pump_type: PumpType
    lift_head_m: Optional[float] = Field(default=None, ge=0, le=500)
    et0_mm_total: Optional[float] = Field(default=None, ge=0)
    rainfall_mm_total: Optional[float] = Field(default=None, ge=0)
    effective_rainfall_ratio: float = Field(default=DEFAULT_EFFECTIVE_RAINFALL_RATIO, ge=0, le=1.0)
    irrigation_efficiency: Optional[float] = Field(default=None, gt=0, le=1.0)
    pump_efficiency: Optional[float] = Field(default=None, gt=0, le=1.0)
    tariff_inr_per_kwh: Optional[float] = Field(default=None, ge=0)
    fixed_charges_inr: Optional[float] = Field(default=None, ge=0)
    diesel_rate_per_liter: Optional[float] = Field(default=None, gt=0)
    diesel_liters_per_kwh: float = Field(default=DEFAULT_DIESEL_LITERS_PER_KWH, gt=0, le=2.0)
    district: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None


@router.post("/irrigation-energy-estimate")
def calculate_irrigation_energy_estimate(
    payload: IrrigationEnergyEstimateRequest,
    db: Session = Depends(get_db),
):
    """Physics-based ESTIMATED water and pumping-energy scenario (never an actual utility bill)."""
    return estimate_irrigation_energy(**payload.model_dump(), db=db)
