"""AI Voice Interview farm portfolio onboarding router."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.activity import (
    AquacultureRecord,
    CropRecord,
    LivestockRecord,
    PoultryRecord,
)
from app.models.farm import AgriculturalPlot, LivestockUnit, PoultryUnit, AquacultureUnit
from app.models.soil import FarmerSoilHealthCard
from app.models.user import FarmerProfile, User, UserRole
from app.routers.auth import get_current_user
from app.schemas.onboarding import (
    FarmOnboardingRequest,
    FarmOnboardingResponse,
    SavedAquacultureUnitResponse,
    SavedFarmProfileResponse,
    SavedLivestockUnitResponse,
    SavedPlotResponse,
    SavedPoultryUnitResponse,
    SavedSoilHealthSummary,
)
from app.services.decision_orchestration_service import (
    get_latest_soil_health_card,
    summarize_saved_plots,
)

router = APIRouter(prefix="/onboarding", tags=["AI Voice Interview Onboarding"])


def get_authorized_farmer_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FarmerProfile:
    """Resolve the authenticated user's persisted FarmerProfile with role and ownership enforcement."""
    if current_user.role not in (UserRole.FARMER, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Farmer profile access requires a FARMER or ADMIN account.",
        )

    profile = (
        db.query(FarmerProfile)
        .filter(FarmerProfile.user_id == current_user.id)
        .first()
    )
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Farmer profile not found for the authenticated user.",
        )
    return profile


@router.get("/farm", response_model=SavedFarmProfileResponse)
async def get_saved_farm_profile(
    profile: FarmerProfile = Depends(get_authorized_farmer_profile),
    db: Session = Depends(get_db),
):
    """Return the authenticated farmer's persisted farm profile, plots, and latest Soil Health Card."""
    plots = list(profile.plots or [])
    plot_summary = summarize_saved_plots(plots)
    latest_shc = get_latest_soil_health_card(db, profile.id)

    return SavedFarmProfileResponse(
        farmer_profile_id=profile.id,
        state=profile.state,
        district=profile.district,
        sub_district=profile.sub_district,
        village=profile.village,
        latitude=profile.latitude,
        longitude=profile.longitude,
        voice_preference=profile.voice_preference,
        plots=[SavedPlotResponse(**item) for item in plot_summary["plots"]],
        livestock=[
            SavedLivestockUnitResponse.model_validate(u)
            for u in (profile.livestock or [])
        ],
        poultry=[
            SavedPoultryUnitResponse.model_validate(u)
            for u in (profile.poultry or [])
        ],
        aquaculture=[
            SavedAquacultureUnitResponse.model_validate(u)
            for u in (profile.aquaculture or [])
        ],
        total_acreage=plot_summary["total_acreage"],
        total_area_ha=plot_summary["total_area_ha"],
        farm_area_complete=plot_summary["farm_area_complete"],
        warnings=plot_summary["warnings"],
        default_soil_type=plot_summary["default_soil_type"],
        default_water_source=plot_summary["default_water_source"],
        irrigation_available_inferred=None,
        latest_soil_health_card=(
            SavedSoilHealthSummary.model_validate(latest_shc) if latest_shc is not None else None
        ),
        unit_counts={
            "plots": len(plots),
            "livestock_units": len(profile.livestock or []),
            "poultry_units": len(profile.poultry or []),
            "aquaculture_units": len(profile.aquaculture or []),
        },
    )


def _sync_plots_for_profile(
    db: Session,
    *,
    profile: FarmerProfile,
    req: FarmOnboardingRequest,
) -> list[str]:
    """Deterministically upsert plots in-place by name while preserving historical SHCs and CropRecords."""
    existing_plots = (
        db.query(AgriculturalPlot)
        .filter(AgriculturalPlot.farmer_profile_id == profile.id)
        .order_by(AgriculturalPlot.id.asc())
        .all()
    )
    queues: dict[str, list[AgriculturalPlot]] = {}
    for row in existing_plots:
        key = (row.plot_name or "").strip().lower()
        queues.setdefault(key, []).append(row)

    matched_ids: set[int] = set()
    configured: list[str] = []

    for p in req.plots:
        key = (p.plot_name or "").strip().lower()
        bucket = queues.get(key)
        if bucket:
            plot = bucket.pop(0)
            matched_ids.add(plot.id)
            plot.plot_name = p.plot_name
            plot.acreage = p.acreage
            plot.soil_type = p.soil_type
            plot.water_source = p.water_source
            plot.latitude = req.latitude
            plot.longitude = req.longitude
        else:
            db.add(
                AgriculturalPlot(
                    farmer_profile_id=profile.id,
                    plot_name=p.plot_name,
                    acreage=p.acreage,
                    soil_type=p.soil_type,
                    water_source=p.water_source,
                    latitude=req.latitude,
                    longitude=req.longitude,
                )
            )
        configured.append(f"Crop Plot: {p.acreage} acres ({p.soil_type} soil)")

    for old_plot in existing_plots:
        if old_plot.id in matched_ids:
            continue
        has_crop_records = (
            db.query(CropRecord.id)
            .filter(CropRecord.plot_id == old_plot.id)
            .first()
            is not None
        )
        if has_crop_records:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Cannot remove plot '{old_plot.plot_name}' because historical crop records depend on it; "
                    "include it in plots to retain or update it."
                ),
            )
        # Preserve Soil Health Cards by clearing nullable plot_id rather than deleting history.
        db.query(FarmerSoilHealthCard).filter(
            FarmerSoilHealthCard.plot_id == old_plot.id
        ).update({"plot_id": None}, synchronize_session=False)
        db.delete(old_plot)

    return configured


def _sync_units_for_profile(
    db: Session,
    *,
    profile_id: int,
    model_cls,
    record_cls,
    incoming_items: list,
    key_fn,
    apply_fn,
    summary_fn,
    unit_label: str,
) -> list[str]:
    """Deterministically upsert livestock/poultry/aquaculture units without inflating counts."""
    existing = (
        db.query(model_cls)
        .filter(model_cls.farmer_profile_id == profile_id)
        .order_by(model_cls.id.asc())
        .all()
    )
    queues: dict = {}
    for row in existing:
        queues.setdefault(key_fn(row), []).append(row)

    matched_ids: set[int] = set()
    configured: list[str] = []
    for item in incoming_items:
        bucket = queues.get(key_fn(item))
        if bucket:
            row = bucket.pop(0)
            matched_ids.add(row.id)
            apply_fn(row, item)
        else:
            row = model_cls(farmer_profile_id=profile_id)
            apply_fn(row, item)
            db.add(row)
        configured.append(summary_fn(item))

    for old_row in existing:
        if old_row.id in matched_ids:
            continue
        if db.query(record_cls.id).filter(record_cls.unit_id == old_row.id).first() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot remove existing {unit_label} unit #{old_row.id} because historical records depend on it.",
            )
        db.delete(old_row)

    return configured


@router.post("/farm", response_model=FarmOnboardingResponse)
def setup_farm_portfolio(
    req: FarmOnboardingRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Processes parsed AI Voice Interview responses to configure or update a farmer's own portfolio."""
    if current_user.role not in (UserRole.FARMER, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Farmer profile access requires a FARMER or ADMIN account.",
        )

    try:
        profile = db.query(FarmerProfile).filter(FarmerProfile.user_id == current_user.id).first()
        if not profile:
            profile = FarmerProfile(
                user_id=current_user.id,
                state=req.state,
                district=req.district,
                latitude=req.latitude,
                longitude=req.longitude,
            )
            db.add(profile)
            db.flush()
        else:
            profile.state = req.state
            profile.district = req.district
            if req.latitude is not None:
                profile.latitude = req.latitude
            if req.longitude is not None:
                profile.longitude = req.longitude
            db.flush()

        configured: list[str] = []
        configured.extend(_sync_plots_for_profile(db, profile=profile, req=req))
        if req.livestock is not None:
            configured.extend(
                _sync_units_for_profile(
                    db,
                    profile_id=profile.id,
                    model_cls=LivestockUnit,
                    record_cls=LivestockRecord,
                    incoming_items=req.livestock,
                    key_fn=lambda x: ((x.animal_type or "").strip().lower(), (x.breed or "").strip().lower()),
                    apply_fn=lambda row, x: (
                        setattr(row, "animal_type", x.animal_type),
                        setattr(row, "breed", x.breed),
                        setattr(row, "head_count", x.head_count),
                        setattr(row, "purpose", x.purpose),
                    ),
                    summary_fn=lambda x: f"Livestock: {x.head_count} {x.animal_type}s",
                    unit_label="livestock",
                )
            )
        if req.poultry is not None:
            configured.extend(
                _sync_units_for_profile(
                    db,
                    profile_id=profile.id,
                    model_cls=PoultryUnit,
                    record_cls=PoultryRecord,
                    incoming_items=req.poultry,
                    key_fn=lambda x: ((x.bird_type or "").strip().lower(), (x.purpose or "").strip().lower()),
                    apply_fn=lambda row, x: (
                        setattr(row, "bird_type", x.bird_type),
                        setattr(row, "bird_count", x.bird_count),
                        setattr(row, "purpose", x.purpose),
                    ),
                    summary_fn=lambda x: f"Poultry: {x.bird_count} {x.bird_type}s",
                    unit_label="poultry",
                )
            )
        if req.aquaculture is not None:
            configured.extend(
                _sync_units_for_profile(
                    db,
                    profile_id=profile.id,
                    model_cls=AquacultureUnit,
                    record_cls=AquacultureRecord,
                    incoming_items=req.aquaculture,
                    key_fn=lambda x: (x.pond_name or "").strip().lower(),
                    apply_fn=lambda row, x: (
                        setattr(row, "pond_name", x.pond_name),
                        setattr(row, "pond_size_acres", x.pond_size_acres),
                        setattr(row, "fish_species", x.fish_species),
                    ),
                    summary_fn=lambda x: f"Aquaculture: {x.pond_size_acres} acre pond ({x.fish_species})",
                    unit_label="aquaculture",
                )
            )

        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    return FarmOnboardingResponse(
        status="success",
        farmer_profile_id=profile.id,
        configured_units=configured,
        summary_message=f"Farm portfolio successfully configured with {len(configured)} production units.",
    )
