"""Emergency veterinary hospital and doctor contact discovery router."""

import re
import time
from datetime import date
from typing import List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.order import Order, OrderReview, OrderStatus
from app.models.service import VeterinaryService
from app.models.user import User
from app.routers.auth import get_current_user, get_optional_user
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


_RELEASES = "https://github.com/Midhun-M-git/Agry-Key/releases"
_RELEASE_TAG = re.compile(r"v[0-9]+[.][0-9]+[.][0-9]+(?:-(?:alpha|beta|rc)[.][0-9]+)?")
_latest_release_cache = {
    "timestamp": 0.0,
    "data": None,
}


def _release_metadata(tag, release=None):
    release = release or {}
    return {
        "status": "ok",
        "latest_version": tag,
        "release_title": release.get("name") or tag,
        "release_notes": release.get("body") or "No release notes were published.",
        "published_at": release.get("published_at"),
        "download_url": f"{_RELEASES}/download/{tag}/agrikey-latest.apk",
        "html_url": f"{_RELEASES}/tag/{tag}",
    }


async def _published_release(client):
    """Keep the release and APK on the same tag, including during an upload."""
    try:
        response = await client.get(
            "https://api.github.com/repos/Midhun-M-git/Agry-Key/releases/latest",
            headers={"Accept": "application/vnd.github+json"},
        )
        release = response.json() if response.status_code == 200 else None
        if isinstance(release, dict) and not release.get("draft") and not release.get("prerelease"):
            tag = release.get("tag_name")
            if isinstance(tag, str) and _RELEASE_TAG.fullmatch(tag):
                data = _release_metadata(tag, release)
                for asset in release.get("assets") or []:
                    if (isinstance(asset, dict) and asset.get("state") == "uploaded"
                            and asset.get("browser_download_url") == data["download_url"]
                            and isinstance(asset.get("size"), int) and asset["size"] > 0):
                        return data
    except (httpx.HTTPError, ValueError, TypeError):
        pass

    # Shared hosting can exhaust the anonymous API quota. GitHub's public
    # latest-release link is independent. Don't follow or expose signed URLs.
    redirect = await client.head(f"{_RELEASES}/latest")
    page = redirect.headers.get("location", "")
    tag = page.removeprefix(f"{_RELEASES}/tag/")
    if not redirect.is_redirect or tag == page or not _RELEASE_TAG.fullmatch(tag):
        return None
    data = _release_metadata(tag)
    asset = await client.head(data["download_url"])
    target = asset.headers.get("location", "")
    if asset.is_redirect and target.startswith("https://release-assets.githubusercontent.com/"):
        return data
    return None


@router.get("/app-update")
async def check_app_update():
    """Return a published, downloadable GitHub build or a verified cached one."""
    now = time.monotonic()
    cached = _latest_release_cache["data"]
    if cached and now - _latest_release_cache["timestamp"] < 120:
        return dict(cached)
    try:
        async with httpx.AsyncClient(timeout=1.25, follow_redirects=False,
                                     headers={"User-Agent": "AgryKeyApp"}) as client:
            data = await _published_release(client)
        if data:
            _latest_release_cache.update(timestamp=now, data=data)
            return data
    except httpx.HTTPError:
        pass
    if cached and now - _latest_release_cache["timestamp"] < 3600:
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
    response: Response,
    current_user: Optional[User] = Depends(get_optional_user),
    district: Optional[str] = Query(default=None),
    crop: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Returns verified farmers and producer organizations registered on the platform."""
    from app.models.user import FarmerProfile, User, UserRole
    from app.models.marketplace import Product

    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Vary"] = "Authorization"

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
        raw_phone = (user.phone_number or "").strip() if current_user else ""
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


class OrderReviewCreate(BaseModel):
    order_id: int = Field(..., gt=0)
    rating: int = Field(..., ge=1, le=5)
    comment: Optional[str] = Field(default=None, max_length=1000)


def _serialize_order_review(review: OrderReview, order: Order, buyer: Optional[User]) -> dict:
    reviewer_name = (buyer.full_name or "").strip() if buyer else ""
    return {
        "id": review.id,
        "order_id": review.order_id,
        "farmer_id": review.farmer_id,
        "product_name": order.product_name,
        "name": reviewer_name or "Verified Buyer",
        "rating": review.rating,
        "review": review.comment or "",
        "verified": True,
        "date": review.created_at.date().isoformat() if review.created_at else "",
    }


@router.get("/reviews")
def get_verified_reviews(
    limit: int = Query(default=10, ge=1, le=50),
    farmer_id: Optional[int] = Query(default=None, gt=0),
    db: Session = Depends(get_db),
):
    """Return verified post-delivery buyer reviews and aggregate trust metrics."""
    orders_query = db.query(Order).filter(Order.status == OrderStatus.DELIVERED)
    if farmer_id is not None:
        orders_query = orders_query.filter(Order.farmer_id == farmer_id)

    completed = orders_query.count()

    agg_query = db.query(
        func.count(OrderReview.id),
        func.avg(OrderReview.rating),
        func.count(func.distinct(OrderReview.buyer_id)),
    )
    if farmer_id is not None:
        agg_query = agg_query.filter(OrderReview.farmer_id == farmer_id)
    total_reviews, avg_rating, distinct_buyers = agg_query.one()

    if not total_reviews:
        return {
            "farmer_trust_score": None,
            "completed_orders_count": completed,
            "verified_buyers_count": None,
            "reviews_count": 0,
            "reviews": [],
            "reviews_status": "no_reviews",
        }

    rows = (
        db.query(OrderReview, Order, User)
        .join(Order, OrderReview.order_id == Order.id)
        .outerjoin(User, OrderReview.buyer_id == User.id)
    )
    if farmer_id is not None:
        rows = rows.filter(OrderReview.farmer_id == farmer_id)
    rows = rows.order_by(OrderReview.created_at.desc(), OrderReview.id.desc()).limit(limit).all()

    return {
        "farmer_trust_score": round(float(avg_rating), 2) if avg_rating is not None else None,
        "completed_orders_count": completed,
        "verified_buyers_count": int(distinct_buyers or 0),
        "reviews_count": int(total_reviews),
        "reviews": [_serialize_order_review(r, o, u) for r, o, u in rows],
        "reviews_status": "available",
    }


@router.get("/reviews/my-order-ids")
def get_my_reviewed_order_ids(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return order IDs the authenticated buyer has already reviewed."""
    rows = (
        db.query(OrderReview.order_id)
        .filter(OrderReview.buyer_id == current_user.id)
        .all()
    )
    return {"reviewed_order_ids": [row[0] for row in rows]}


@router.post("/reviews", status_code=status.HTTP_201_CREATED)
def create_verified_review(
    req: OrderReviewCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a verified rating and review for a delivered order owned by the buyer."""
    order = db.query(Order).filter(Order.id == req.order_id).first()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    if order.buyer_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the buyer who placed this order can submit a review.",
        )
    if order.buyer_id == order.farmer_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot review your own order.",
        )
    if order.status != OrderStatus.DELIVERED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only delivered orders can be reviewed.",
        )

    existing = db.query(OrderReview).filter(OrderReview.order_id == order.id).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order has already been reviewed.",
        )

    comment = req.comment.strip() if req.comment else None
    if comment == "":
        comment = None

    review = OrderReview(
        order_id=order.id,
        buyer_id=current_user.id,
        farmer_id=order.farmer_id,
        rating=req.rating,
        comment=comment,
    )
    db.add(review)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order has already been reviewed.",
        )
    db.refresh(review)
    return _serialize_order_review(review, order, current_user)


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
