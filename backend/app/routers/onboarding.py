"""AI Voice Interview farm portfolio onboarding router."""

from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.intelligence.decision.units import area_to_hectares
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
    DataGapItem,
    FarmOnboardingRequest,
    FarmOnboardingResponse,
    PlotAutoAnalyseRequest,
    PlotAutoAnalyseResponse,
    PlotBoundaryRecalculateRequest,
    PlotBoundarySaveRequest,
    PlotBoundaryValidateRequest,
    PlotBoundaryValidateResponse,
    PlotCropStatusRequest,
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
from app.services.geographic_master_service import geographic_master_service
from app.services.geospatial_service import (
    PolygonValidationError,
    VALID_MEASUREMENT_METHODS,
    VALID_MEASUREMENT_SOURCES,
    measure_geojson_polygon,
    measure_polygon_vertices,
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


def _normalize_measurement_metadata(
    method_raw: Optional[str],
    source_raw: Optional[str],
) -> tuple[str, str]:
    method = (method_raw or "MANUAL_MAP").strip().upper()
    if method not in VALID_MEASUREMENT_METHODS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported measurement_method '{method_raw}'. Allowed: {sorted(VALID_MEASUREMENT_METHODS)}",
        )
    if source_raw and source_raw.strip():
        source = source_raw.strip().upper()
        if source not in VALID_MEASUREMENT_SOURCES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unsupported measurement_source '{source_raw}'. Allowed: {sorted(VALID_MEASUREMENT_SOURCES)}",
            )
    else:
        source = {
            "MANUAL_MAP": "MAP_MARKED",
            "GPS_WALK": "GPS_RECORDED",
            "FARMER_ENTERED": "FARMER_PROVIDED",
        }[method]
    return method, source


def _resolve_plot_geo_id(
    db: Session,
    *,
    profile: FarmerProfile,
    centroid_lat: Optional[float],
    centroid_lon: Optional[float],
) -> Optional[str]:
    """Connect mapped plot centroid to M8.1 GeographicLocation without asserting official survey status."""
    try:
        res = geographic_master_service.resolve_location(
            db,
            locality_name=profile.village or profile.sub_district,
            district=profile.district,
            state=profile.state,
            latitude=centroid_lat,
            longitude=centroid_lon,
        )
        if res.status == "RESOLVED" and res.location is not None:
            return res.location.geo_id
    except Exception:
        return None
    return None


def _compute_boundary_measurement(
    *,
    vertices=None,
    boundary_geojson=None,
):
    try:
        if vertices is not None:
            pairs = [(v.latitude, v.longitude) for v in vertices]
            return measure_polygon_vertices(pairs)
        return measure_geojson_polygon(boundary_geojson)
    except PolygonValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


def _normalize_plot_crop_status(
    *,
    crop_sowed: Optional[bool],
    current_crop: Optional[str],
    crops_currently_grown: Optional[list[str]] = None,
    strict_crop_required: bool = False,
) -> tuple[Optional[bool], Optional[str], Optional[datetime], bool]:
    """Normalize plot crop-sowing status without fabricating active crops."""
    from app.services.agricultural_data_service import agricultural_data_service

    raw_crop = (current_crop or "").strip()
    if not raw_crop and crops_currently_grown:
        for item in crops_currently_grown:
            cleaned = (item or "").strip()
            if cleaned and cleaned.lower() not in {"none", "not set", "unknown"}:
                raw_crop = cleaned
                break

    if crop_sowed is False:
        return False, None, None, True

    if crop_sowed is True:
        if not raw_crop:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Please specify current_crop when crop_sowed is true.",
            )
        prof = agricultural_data_service.get_crop_profile(raw_crop)
        if strict_crop_required and prof is None:
            # Allow known aliases/trimmed names if supported; otherwise preserve trimmed crop name cleanly.
            pass
        canonical = prof.crop_id if prof is not None else raw_crop
        return True, canonical, datetime.now(timezone.utc), True

    # crop_sowed omitted: infer only if onboarding supplied crops_currently_grown
    if raw_crop:
        prof = agricultural_data_service.get_crop_profile(raw_crop)
        canonical = prof.crop_id if prof is not None else raw_crop
        return True, canonical, datetime.now(timezone.utc), True

    return None, None, None, False


def _apply_crop_status_to_plot(
    plot: AgriculturalPlot,
    *,
    crop_sowed: Optional[bool],
    current_crop: Optional[str],
    crops_currently_grown: Optional[list[str]] = None,
) -> None:
    sowed_val, crop_val, sowed_at_val, should_apply = _normalize_plot_crop_status(
        crop_sowed=crop_sowed,
        current_crop=current_crop,
        crops_currently_grown=crops_currently_grown,
    )
    if not should_apply:
        return
    plot.crop_sowed = sowed_val
    plot.current_crop = crop_val
    plot.sowed_at = sowed_at_val if sowed_val else None


def _apply_boundary_to_plot(
    db: Session,
    *,
    plot: AgriculturalPlot,
    profile: FarmerProfile,
    measurement,
    method: str,
    source: str,
    measured_at: Optional[datetime],
    gps_accuracy_metadata: Optional[dict],
    farmer_confirmed: bool,
) -> None:
    now = datetime.now(timezone.utc)
    plot.boundary_geojson = measurement.boundary_geojson
    plot.area_sq_m = measurement.area_sq_m
    plot.area_cents = measurement.area_cents
    plot.perimeter_m = measurement.perimeter_m
    plot.latitude = measurement.centroid_lat
    plot.longitude = measurement.centroid_lon
    plot.measurement_method = method
    plot.measurement_source = source
    plot.measured_at = measured_at or now
    plot.gps_accuracy_metadata = gps_accuracy_metadata
    plot.calculation_version = measurement.calculation_version
    plot.official_survey_verified = False
    plot.geo_id = _resolve_plot_geo_id(
        db,
        profile=profile,
        centroid_lat=measurement.centroid_lat,
        centroid_lon=measurement.centroid_lon,
    )
    if farmer_confirmed:
        plot.acreage = measurement.area_acres
        plot.area_ha = measurement.area_ha
        plot.farmer_confirmed = True
        plot.farmer_confirmed_at = now
    else:
        plot.farmer_confirmed = False
        plot.farmer_confirmed_at = None


def _get_owned_plot(plot_id: int, profile: FarmerProfile, db: Session) -> AgriculturalPlot:
    plot = (
        db.query(AgriculturalPlot)
        .filter(
            AgriculturalPlot.id == plot_id,
            AgriculturalPlot.farmer_profile_id == profile.id,
        )
        .first()
    )
    if plot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agricultural plot not found for the authenticated farmer profile.",
        )
    return plot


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
        has_boundary = p.boundary_geojson is not None or (
            p.vertices is not None and len(p.vertices) > 0
        )
        measurement = None
        method = p.measurement_method
        source = p.measurement_source
        if has_boundary:
            measurement = _compute_boundary_measurement(
                vertices=p.vertices,
                boundary_geojson=p.boundary_geojson,
            )
            method, source = _normalize_measurement_metadata(
                p.measurement_method or "MANUAL_MAP",
                p.measurement_source,
            )

        key = (p.plot_name or "").strip().lower()
        bucket = queues.get(key)
        if bucket:
            plot = bucket.pop(0)
            matched_ids.add(plot.id)
            plot.plot_name = p.plot_name
            plot.soil_type = p.soil_type
            plot.water_source = p.water_source
            _apply_crop_status_to_plot(
                plot,
                crop_sowed=p.crop_sowed,
                current_crop=p.current_crop,
                crops_currently_grown=p.crops_currently_grown,
            )
            if measurement is not None:
                # Preserve manual acreage unless farmer explicitly confirmed mapped measurement
                if p.acreage is not None and not p.farmer_confirmed:
                    plot.acreage = p.acreage
                    plot.area_ha = round(area_to_hectares(p.acreage, "acres"), 6)
                _apply_boundary_to_plot(
                    db,
                    plot=plot,
                    profile=profile,
                    measurement=measurement,
                    method=method,
                    source=source,
                    measured_at=p.measured_at,
                    gps_accuracy_metadata=(
                        p.gps_accuracy_metadata.model_dump(exclude_none=True)
                        if p.gps_accuracy_metadata is not None
                        else None
                    ),
                    farmer_confirmed=p.farmer_confirmed,
                )
            else:
                unchanged_manual_area = (
                    plot.boundary_geojson is not None
                    and p.acreage is not None
                    and abs(float(plot.acreage or 0.0) - float(p.acreage)) <= 1e-4
                )
                plot.acreage = p.acreage
                plot.area_ha = round(area_to_hectares(p.acreage, "acres"), 6)
                if p.latitude is not None:
                    plot.latitude = p.latitude
                elif plot.latitude is None:
                    plot.latitude = req.latitude
                if p.longitude is not None:
                    plot.longitude = p.longitude
                elif plot.longitude is None:
                    plot.longitude = req.longitude
                if not unchanged_manual_area:
                    plot.measurement_method = "FARMER_ENTERED"
                    plot.measurement_source = "FARMER_PROVIDED"
                    plot.farmer_confirmed = True
                    plot.farmer_confirmed_at = datetime.now(timezone.utc)
        else:
            initial_acreage = (
                measurement.area_acres
                if (measurement is not None and (p.farmer_confirmed or p.acreage is None))
                else p.acreage
            )
            plot = AgriculturalPlot(
                farmer_profile_id=profile.id,
                plot_name=p.plot_name,
                acreage=initial_acreage,
                area_ha=round(area_to_hectares(initial_acreage, "acres"), 6),
                soil_type=p.soil_type,
                water_source=p.water_source,
                latitude=p.latitude if p.latitude is not None else req.latitude,
                longitude=p.longitude if p.longitude is not None else req.longitude,
                measurement_method="FARMER_ENTERED" if measurement is None else method,
                measurement_source="FARMER_PROVIDED" if measurement is None else source,
                farmer_confirmed=True if measurement is None else p.farmer_confirmed,
                farmer_confirmed_at=datetime.now(timezone.utc) if measurement is None else None,
                official_survey_verified=False,
            )
            _apply_crop_status_to_plot(
                plot,
                crop_sowed=p.crop_sowed,
                current_crop=p.current_crop,
                crops_currently_grown=p.crops_currently_grown,
            )
            db.add(plot)
            if measurement is not None:
                _apply_boundary_to_plot(
                    db,
                    plot=plot,
                    profile=profile,
                    measurement=measurement,
                    method=method,
                    source=source,
                    measured_at=p.measured_at,
                    gps_accuracy_metadata=(
                        p.gps_accuracy_metadata.model_dump(exclude_none=True)
                        if p.gps_accuracy_metadata is not None
                        else None
                    ),
                    farmer_confirmed=p.farmer_confirmed,
                )
        configured.append(f"Crop Plot: {plot.acreage} acres ({p.soil_type} soil)")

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


def _plot_to_saved_response(plot: AgriculturalPlot) -> SavedPlotResponse:
    area_ha = plot.area_ha
    if area_ha is None and plot.acreage is not None and plot.acreage > 0:
        area_ha = round(area_to_hectares(plot.acreage, "acres"), 6)
    return SavedPlotResponse(
        id=plot.id,
        plot_name=plot.plot_name,
        acreage=plot.acreage,
        area_ha=area_ha,
        area_sq_m=plot.area_sq_m,
        area_cents=plot.area_cents,
        perimeter_m=plot.perimeter_m,
        soil_type=plot.soil_type,
        water_source=plot.water_source,
        latitude=plot.latitude,
        longitude=plot.longitude,
        boundary_geojson=plot.boundary_geojson,
        measurement_method=plot.measurement_method,
        measurement_source=plot.measurement_source,
        measured_at=plot.measured_at,
        gps_accuracy_metadata=plot.gps_accuracy_metadata,
        calculation_version=plot.calculation_version,
        farmer_confirmed=bool(plot.farmer_confirmed),
        farmer_confirmed_at=plot.farmer_confirmed_at,
        geo_id=plot.geo_id,
        official_survey_verified=bool(plot.official_survey_verified),
        crop_sowed=plot.crop_sowed,
        current_crop=plot.current_crop,
        sowed_at=plot.sowed_at,
        crops_currently_grown=[plot.current_crop] if (plot.crop_sowed is True and plot.current_crop) else [],
    )


@router.post("/plots/validate", response_model=PlotBoundaryValidateResponse)
def validate_plot_boundary(
    req: PlotBoundaryValidateRequest,
    profile: FarmerProfile = Depends(get_authorized_farmer_profile),
):
    """Validate a farmland boundary polygon and return canonical WGS84 geodesic measurements."""
    _ = profile
    _normalize_measurement_metadata(req.measurement_method, None)
    measurement = _compute_boundary_measurement(
        vertices=req.vertices,
        boundary_geojson=req.boundary_geojson,
    )
    return PlotBoundaryValidateResponse(
        valid=True,
        area_sq_m=measurement.area_sq_m,
        area_acres=measurement.area_acres,
        area_cents=measurement.area_cents,
        area_ha=measurement.area_ha,
        perimeter_m=measurement.perimeter_m,
        centroid_lat=measurement.centroid_lat,
        centroid_lon=measurement.centroid_lon,
        vertex_count=measurement.vertex_count,
        boundary_geojson=measurement.boundary_geojson,
        calculation_version=measurement.calculation_version,
    )


@router.post("/plots/mapped", response_model=SavedPlotResponse)
def save_mapped_plot(
    req: PlotBoundarySaveRequest,
    profile: FarmerProfile = Depends(get_authorized_farmer_profile),
    db: Session = Depends(get_db),
):
    """Idempotently save or update a single mapped plot without disturbing other plots or units."""
    method, source = _normalize_measurement_metadata(req.measurement_method, req.measurement_source)
    measurement = _compute_boundary_measurement(
        vertices=req.vertices,
        boundary_geojson=req.boundary_geojson,
    )
    gps_meta = (
        req.gps_accuracy_metadata.model_dump(exclude_none=True)
        if req.gps_accuracy_metadata is not None
        else None
    )

    plot: AgriculturalPlot | None = None
    if req.plot_id is not None:
        plot = _get_owned_plot(req.plot_id, profile, db)
    elif req.plot_name:
        target_name = req.plot_name.strip().lower()
        existing = (
            db.query(AgriculturalPlot)
            .filter(AgriculturalPlot.farmer_profile_id == profile.id)
            .order_by(AgriculturalPlot.id.asc())
            .all()
        )
        for row in existing:
            if (row.plot_name or "").strip().lower() == target_name:
                plot = row
                break

    if plot is None:
        clean_name = (req.plot_name or "").strip()
        if not clean_name:
            # Auto-generate plot name from resolved district using centroid
            auto_district: Optional[str] = None
            try:
                auto_res = geographic_master_service.resolve_location(
                    db,
                    locality_name=profile.village or profile.sub_district,
                    district=profile.district,
                    state=profile.state,
                    latitude=measurement.centroid_lat,
                    longitude=measurement.centroid_lon,
                )
                if auto_res.status == "RESOLVED" and auto_res.location is not None and auto_res.location.district:
                    auto_district = auto_res.location.district
            except Exception:
                pass
            if not auto_district:
                auto_district = profile.district or "Farm"
            clean_name = f"Plot at {auto_district}"
        plot = AgriculturalPlot(
            farmer_profile_id=profile.id,
            plot_name=clean_name,
            acreage=measurement.area_acres,
            area_ha=measurement.area_ha,
            soil_type=(req.soil_type or "").strip() or "UNKNOWN",
            water_source=(req.water_source or "").strip() or "UNKNOWN",
            official_survey_verified=False,
        )
        db.add(plot)
    else:
        if req.plot_name and req.plot_name.strip():
            plot.plot_name = req.plot_name.strip()
        if req.soil_type and req.soil_type.strip():
            plot.soil_type = req.soil_type.strip()
        if req.water_source and req.water_source.strip():
            plot.water_source = req.water_source.strip()

    _apply_boundary_to_plot(
        db,
        plot=plot,
        profile=profile,
        measurement=measurement,
        method=method,
        source=source,
        measured_at=req.measured_at,
        gps_accuracy_metadata=gps_meta,
        farmer_confirmed=req.farmer_confirmed,
    )
    _apply_crop_status_to_plot(
        plot,
        crop_sowed=req.crop_sowed,
        current_crop=req.current_crop,
    )
    db.commit()
    db.refresh(plot)
    return _plot_to_saved_response(plot)


@router.get("/plots/{plot_id}/boundary", response_model=SavedPlotResponse)
def get_plot_boundary(
    plot_id: int,
    profile: FarmerProfile = Depends(get_authorized_farmer_profile),
    db: Session = Depends(get_db),
):
    """Retrieve a single plot and its saved boundary/measurement metadata for the authenticated farmer."""
    plot = _get_owned_plot(plot_id, profile, db)
    return _plot_to_saved_response(plot)


@router.put("/plots/{plot_id}/boundary", response_model=SavedPlotResponse)
def update_plot_boundary(
    plot_id: int,
    req: PlotBoundarySaveRequest,
    profile: FarmerProfile = Depends(get_authorized_farmer_profile),
    db: Session = Depends(get_db),
):
    """Validate and update an owned plot's boundary polygon while preserving historical crop records."""
    plot = _get_owned_plot(plot_id, profile, db)
    method, source = _normalize_measurement_metadata(req.measurement_method, req.measurement_source)
    measurement = _compute_boundary_measurement(
        vertices=req.vertices,
        boundary_geojson=req.boundary_geojson,
    )
    if req.plot_name and req.plot_name.strip():
        plot.plot_name = req.plot_name.strip()
    if req.soil_type and req.soil_type.strip():
        plot.soil_type = req.soil_type.strip()
    if req.water_source and req.water_source.strip():
        plot.water_source = req.water_source.strip()

    _apply_boundary_to_plot(
        db,
        plot=plot,
        profile=profile,
        measurement=measurement,
        method=method,
        source=source,
        measured_at=req.measured_at,
        gps_accuracy_metadata=(
            req.gps_accuracy_metadata.model_dump(exclude_none=True)
            if req.gps_accuracy_metadata is not None
            else None
        ),
        farmer_confirmed=req.farmer_confirmed,
    )
    _apply_crop_status_to_plot(
        plot,
        crop_sowed=req.crop_sowed,
        current_crop=req.current_crop,
    )
    db.commit()
    db.refresh(plot)
    return _plot_to_saved_response(plot)


@router.patch("/plots/{plot_id}/crop-status", response_model=SavedPlotResponse)
def update_plot_crop_status(
    plot_id: int,
    req: PlotCropStatusRequest,
    profile: FarmerProfile = Depends(get_authorized_farmer_profile),
    db: Session = Depends(get_db),
):
    """Persist whether a crop has already been sowed/grown on an owned plot."""
    plot = _get_owned_plot(plot_id, profile, db)
    _apply_crop_status_to_plot(
        plot,
        crop_sowed=req.crop_sowed,
        current_crop=req.current_crop,
    )
    db.commit()
    db.refresh(plot)
    return _plot_to_saved_response(plot)


@router.post("/plots/{plot_id}/recalculate", response_model=SavedPlotResponse)
def recalculate_plot_boundary(
    plot_id: int,
    req: PlotBoundaryRecalculateRequest = PlotBoundaryRecalculateRequest(),
    profile: FarmerProfile = Depends(get_authorized_farmer_profile),
    db: Session = Depends(get_db),
):
    """Recalculate canonical WGS84 geodesic area/perimeter from a saved plot's stored boundary."""
    plot = _get_owned_plot(plot_id, profile, db)
    if not plot.boundary_geojson:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Plot does not have a saved boundary_geojson to recalculate.",
        )
    measurement = _compute_boundary_measurement(boundary_geojson=plot.boundary_geojson)
    if req.persist:
        plot.area_sq_m = measurement.area_sq_m
        plot.area_cents = measurement.area_cents
        plot.perimeter_m = measurement.perimeter_m
        plot.latitude = measurement.centroid_lat
        plot.longitude = measurement.centroid_lon
        plot.calculation_version = measurement.calculation_version
        if plot.farmer_confirmed:
            plot.acreage = measurement.area_acres
            plot.area_ha = measurement.area_ha
        plot.geo_id = _resolve_plot_geo_id(
            db,
            profile=profile,
            centroid_lat=measurement.centroid_lat,
            centroid_lon=measurement.centroid_lon,
        )
        db.commit()
        db.refresh(plot)
    return _plot_to_saved_response(plot)


@router.post("/plots/auto-analyse", response_model=PlotAutoAnalyseResponse)
async def auto_analyse_plot(
    request: PlotAutoAnalyseRequest,
    profile: FarmerProfile = Depends(get_authorized_farmer_profile),
    db: Session = Depends(get_db),
):
    """
    Auto-analyse a farm plot from coordinates and return soil type, water source,
    top crops, and weather zone inferred from existing datasets.
    Returns 200 always. Missing data is communicated via data_gaps, never via 4xx.
    Only raises 4xx for invalid coordinates.
    """
    # Validate coordinates
    if not (-90 <= request.centroid_lat <= 90 and -180 <= request.centroid_lon <= 180):
        raise HTTPException(status_code=422, detail="Invalid coordinates.")
    if request.centroid_lat == 0.0 and request.centroid_lon == 0.0:
        raise HTTPException(status_code=422, detail="Coordinates must not be (0, 0).")

    data_gaps: list[DataGapItem] = []
    soil_type: Optional[str] = None
    water_source: Optional[str] = None
    top_crops: list[str] = []
    weather_zone: Optional[str] = None
    climate: dict = {"status": "unavailable"}
    water_source_is_inferred = False
    from app.services.data_fetcher import data_fetcher_service
    try:
        climate = data_fetcher_service.fetch_agro_climate_context(
            request.centroid_lat, request.centroid_lon
        )
    except Exception:
        climate = {"status": "unavailable"}
    if climate.get("status") != "available":
        data_gaps.append(DataGapItem(field="climate_baseline", reason="NASA POWER climatology or elevation service did not return usable data."))

    # Step 1: Resolve geographic location
    resolved_district: str = request.district
    resolved_state: str = request.state
    try:
        res = geographic_master_service.resolve_location(
            db,
            locality_name=None,
            district=request.district,
            state=request.state,
            latitude=request.centroid_lat,
            longitude=request.centroid_lon,
        )
        if res.status == "RESOLVED" and res.location is not None:
            if res.location.district:
                resolved_district = res.location.district
            if res.location.state:
                resolved_state = res.location.state
    except Exception:
        # Non-fatal — continue with district/state from request
        pass

    # Step 2: Soil type — resolve via location intelligence service
    try:
        from app.intelligence.ingestion.soil_ingestor import soil_ingestor
        soil_res = soil_ingestor.resolve_soil_with_provenance(
            db,
            farmer_profile_id=None,
            latitude=request.centroid_lat,
            longitude=request.centroid_lon,
            state=resolved_state,
            district=resolved_district,
            taluk=None,
            block=None,
            panchayat=None,
            village=None,
            geo_id=None,
            coordinate_source="GPS",
            allow_remote_soilgrids=False,
        )
        if soil_res.get("status") == "AVAILABLE" and soil_res.get("soil_type"):
            soil_type = str(soil_res["soil_type"]).upper()
    except Exception:
        pass

    if soil_type is None:
        data_gaps.append(DataGapItem(
            field="soil_type",
            reason=f"No verified soil survey result is available for {resolved_district}. Use a Soil Health Card or nearby KVK laboratory test.",
        ))

    # Plot measurement alone does not establish crop feasibility or likely income.
    # The decision engine evaluates the saved plot with market, yield and cost evidence.
    top_crops = []

    # Step 4: Weather zone
    try:
        annual_rain = climate.get("annual_rainfall_mm")
        annual_temp = climate.get("mean_annual_temperature_c")
        if annual_rain is not None:
            if annual_rain >= 2000:
                weather_zone = "Humid tropical wet (climatology-based)"
            elif annual_rain >= 1000:
                weather_zone = "Sub-humid monsoon (climatology-based)"
            else:
                weather_zone = "Semi-arid (climatology-based)"
            if annual_temp is None:
                data_gaps.append(DataGapItem(field="mean_annual_temperature_c", reason="NASA POWER did not return a valid annual mean temperature."))
    except Exception:
        data_gaps.append(DataGapItem(field="weather_zone", reason="Climate data was insufficient to classify a weather zone."))

    # Step 5: Water source — infer from geography
    try:
        lon = request.centroid_lon
        state_lower = resolved_state.lower()
        annual_rain = climate.get("annual_rainfall_mm")
        if annual_rain is not None and state_lower == "kerala" and lon < 76.5:
            water_source = "Monsoon rainfed; likely open well / shallow borewell (geographic inference; confirm on farm)"
            water_source_is_inferred = True
        elif annual_rain is not None and state_lower == "kerala" and lon >= 76.5:
            water_source = "Rainfed upland; possible stream / check-dam irrigation (geographic inference; confirm on farm)"
            water_source_is_inferred = True
        elif annual_rain is not None and annual_rain >= 1400:
            water_source = "Monsoon rainfed; likely groundwater well (rainfall-based inference; confirm on farm)"
            water_source_is_inferred = True
        elif annual_rain is not None:
            water_source = "Canal / borewell supplemental irrigation likely (rainfall-based inference; confirm on farm)"
            water_source_is_inferred = True
        else:
            data_gaps.append(DataGapItem(
                field="water_source",
                reason="Rainfall baseline is unavailable and farm water infrastructure has not been confirmed.",
            ))
    except Exception:
        data_gaps.append(DataGapItem(
            field="water_source",
            reason=f"Water source inference failed for {resolved_district}.",
        ))

    # Step 6: Market price data gap check
    try:
        from app.models.economics import MarketPriceTrend
        price_count = (
            db.query(MarketPriceTrend)
            .filter(MarketPriceTrend.district == resolved_district)
            .count()
        )
        if price_count == 0:
            data_gaps.append(DataGapItem(
                field="market_prices",
                reason=f"Mandi price data not ingested for {resolved_district}. Connect to AgMarkNet or eNAM API to fill this gap.",
            ))
    except Exception:
        data_gaps.append(DataGapItem(
            field="market_prices",
            reason=f"Market price data check failed for {resolved_district}. Database table or service not available.",
        ))

    return PlotAutoAnalyseResponse(
        soil_type=soil_type,
        water_source=water_source,
        top_crops=top_crops,
        weather_zone=weather_zone,
        annual_rainfall_mm=climate.get("annual_rainfall_mm"),
        mean_annual_temperature_c=climate.get("mean_annual_temperature_c"),
        mean_winter_temperature_c=climate.get("mean_winter_temperature_c"),
        solar_radiation_mj_m2_day=climate.get("solar_radiation_mj_m2_day"),
        elevation_m=climate.get("elevation_m"),
        climate_source=climate.get("source"),
        water_source_is_inferred=water_source_is_inferred,
        data_gaps=data_gaps,
    )
