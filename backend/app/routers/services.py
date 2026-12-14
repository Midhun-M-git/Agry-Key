"""Emergency veterinary hospital and doctor contact discovery router."""

from typing import List, Optional
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.service import VeterinaryService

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
    from app.models.user import User, UserRole
    from app.models.farmer_profile import FarmerProfile
    from app.models.marketplace import Product

    query = (
        db.query(User, FarmerProfile)
        .join(FarmerProfile, User.id == FarmerProfile.user_id)
        .filter(User.role == UserRole.FARMER)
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
        results.append({
            "farmer_id": user.id,
            "farmer_name": user.full_name,
            "crop": ", ".join(listed_crops) if listed_crops else None,
            "district": prof.district,
            "state": prof.state,
            "village": prof.village or prof.sub_district or "",
            "phone_masked": f"+91 {user.phone_number[-10:-4]}****",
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
