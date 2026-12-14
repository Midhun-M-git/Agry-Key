"""Phase 3 FastAPI router for Crop Catalog, Multi-Factor Suitability, and Regional Yield Estimation."""

import re
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.intelligence.processing.normalizer import (
    normalize_district_name,
    normalize_state_name,
)
from app.services.geographic_master_service import (
    geographic_master_service,
    normalize_geo_name,
)
from app.models.farm import AgriculturalPlot
from app.models.geography import GeographicLocation
from app.models.user import FarmerProfile, User, UserRole
from app.routers.auth import get_optional_user
from app.schemas.crops import (
    CropCatalogItemSchema,
    CropCatalogResponse,
    CropSuitabilityResponse,
    CultivationCostRequest,
    CultivationCostResponse,
    YieldEstimationRequest,
    YieldEstimationResponse,
)
from app.services.agricultural_data_service import agricultural_data_service
from app.services.crop_advice_availability import crop_advice_availability, price_only_crop_options
from app.services.crop_suitability_service import crop_suitability_service
from app.services.cultivation_cost_service import cultivation_cost_service
from app.services.yield_estimation_service import yield_estimation_service

router = APIRouter(prefix="/crops", tags=["Crop Suitability & Yield"])


def _resolve_authorized_farmer_profile_id(
    requested_farmer_profile_id: Optional[int],
    current_user: Optional[User],
    db: Session,
) -> Optional[int]:
    """Enforce server-derived FarmerProfile ownership while preserving public regional access.

    Authorization contract:
    - Anonymous callers: allowed only when `farmer_profile_id` is omitted (public regional
      mode, `None` returned); supplying `farmer_profile_id` raises 401 Unauthorized.
    - Authenticated callers (`FARMER`, `ADMIN`): never granted cross-farmer SHC access via
      a client-supplied `farmer_profile_id`. Any mismatch with the caller's own
      `FarmerProfile.id` (including by an `ADMIN`) raises 403 Forbidden. When omitted, the
      caller's own `FarmerProfile.id` is derived server-side if present.
    - Non-farmer roles (`BUYER`): supplying `farmer_profile_id` raises 403 Forbidden.
    """
    if current_user is None:
        if requested_farmer_profile_id is not None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required to access farmer-specific soil health data.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return None

    owned_profile = (
        db.query(FarmerProfile)
        .filter(FarmerProfile.user_id == current_user.id)
        .first()
    )

    if requested_farmer_profile_id is not None:
        if current_user.role not in (UserRole.FARMER, UserRole.ADMIN):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Farmer profile access requires a FARMER or ADMIN account.",
            )
        if owned_profile is None or owned_profile.id != requested_farmer_profile_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: cannot access another farmer's profile.",
            )
        return owned_profile.id

    if current_user.role in (UserRole.FARMER, UserRole.ADMIN) and owned_profile is not None:
        return owned_profile.id
    return None


def _resolve_authorized_plot(
    plot_id: Optional[int],
    authorized_farmer_profile_id: Optional[int],
    db: Session,
) -> Optional[AgriculturalPlot]:
    """Validate explicit plot ownership; foreign or nonexistent plots return 404.

    Anonymous callers and non-farmer roles have no owned profile, so any explicit
    `plot_id` is treated as not found (public regional behavior is preserved when
    `plot_id` is omitted).
    """
    if plot_id is None:
        return None
    if authorized_farmer_profile_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Farm plot not found.",
        )
    plot = (
        db.query(AgriculturalPlot)
        .filter(
            AgriculturalPlot.id == plot_id,
            AgriculturalPlot.farmer_profile_id == authorized_farmer_profile_id,
        )
        .first()
    )
    if plot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Farm plot not found.",
        )
    return plot


def _geo_value_conflicts(requested: Optional[str], profile_value: Optional[str], normalizer) -> bool:
    """True when both values are present and normalize to different geography names."""
    if not requested or not profile_value:
        return False
    return normalizer(requested) != normalizer(profile_value)


_ADMIN_SUFFIX_RE = re.compile(
    r"\b(grama\s+panchayath?|block\s+panchayath?|panchayath?|municipality|corporation|taluk|block|village|district)\b"
)


def _locality_name_terms(value: Optional[str]) -> set:
    """Normalized name plus admin-suffix-stripped variant for locality comparison."""
    norm = normalize_geo_name(value)
    if not norm:
        return set()
    stripped = " ".join(_ADMIN_SUFFIX_RE.sub(" ", norm).split())
    return {t for t in (norm, stripped) if t}


def _geo_values_equivalent(
    db: Session,
    name_a: Optional[str],
    name_b: Optional[str],
    *,
    state: Optional[str],
    district: Optional[str],
) -> bool:
    """True when two locality names are identical or resolve to the same verified geo node."""
    if not name_a or not name_b:
        return False
    if normalize_geo_name(name_a) == normalize_geo_name(name_b):
        return True
    res_a = geographic_master_service.resolve_location(
        db, locality_name=name_a, district=district, state=state
    )
    res_b = geographic_master_service.resolve_location(
        db, locality_name=name_b, district=district, state=state
    )
    return (
        res_a.status == "RESOLVED"
        and res_b.status == "RESOLVED"
        and res_a.location is not None
        and res_b.location is not None
        and res_a.location.geo_id == res_b.location.geo_id
    )


def _locality_node_and_chain(db: Session, name: Optional[str], *, state: Optional[str], district: Optional[str]):
    """Resolve a locality name to a verified geo-master node plus its parent chain."""
    res = geographic_master_service.resolve_location(
        db, locality_name=name, district=district, state=state
    )
    if res.status == "RESOLVED" and res.location is not None:
        return res.location, list(res.parent_chain)
    return None, []


def _verified_geo_id_node_and_chain(db: Session, geo_id: str):
    """Load a caller-supplied geo_id only when it is a VERIFIED geographic master node."""
    node = (
        db.query(GeographicLocation)
        .filter(GeographicLocation.geo_id == geo_id)
        .first()
    )
    if node is None or str(node.verification_status or "").strip().upper() != "VERIFIED":
        return None, []
    # Only explicitly VERIFIED records may appear in the parent chain, matching
    # resolve_location semantics: an UNVERIFIED ancestor can neither be traversed
    # nor establish geographic consistency.
    by_id = {
        n.geo_id: n
        for n in db.query(GeographicLocation).all()
        if str(n.verification_status or "").strip().upper() == "VERIFIED"
    }
    chain, cur, seen = [], node, set()
    while cur is not None and cur.geo_id not in seen:
        seen.add(cur.geo_id)
        chain.append(cur)
        cur = by_id.get(cur.parent_geo_id)
    return node, chain


def _geo_node_ids(node, chain) -> set:
    return {node.geo_id, *(n.geo_id for n in chain)}


def _geo_nodes_related(node_a, chain_a, node_b, chain_b) -> bool:
    """True when one node is the other or an ancestor of the other (same branch)."""
    return (
        node_a.geo_id in _geo_node_ids(node_b, chain_b)
        or node_b.geo_id in _geo_node_ids(node_a, chain_a)
    )


def _geo_node_admin_conflict(node, state: Optional[str], district: Optional[str]) -> bool:
    """True when a verified geo node's recorded state/district contradicts the request."""
    node_state = normalize_geo_name(getattr(node, "state", None))
    node_district = normalize_geo_name(getattr(node, "district", None))
    if state and node_state and node_state != normalize_geo_name(state):
        return True
    if district and node_district and node_district != normalize_geo_name(district):
        return True
    return False


def _locality_under_taluk(
    db: Session,
    locality_name: Optional[str],
    taluk_name: Optional[str],
    *,
    state: Optional[str],
    district: Optional[str],
) -> bool:
    """True when geographic master data places ``locality_name`` under ``taluk_name``.

    Never invents relationships: returns False for unresolved localities.
    """
    if not locality_name or not taluk_name:
        return False
    if normalize_geo_name(locality_name) == normalize_geo_name(taluk_name):
        return True
    res = geographic_master_service.resolve_location(
        db, locality_name=locality_name, district=district, state=state
    )
    if res.status != "RESOLVED" or res.location is None:
        return False
    taluk_terms = _locality_name_terms(taluk_name)
    for node in [res.location, *res.parent_chain]:
        if taluk_terms & _locality_name_terms(node.official_name):
            return True
    return False


def _resolve_authenticated_geography(
    *,
    authorized_profile_id: Optional[int],
    db: Session,
    state: Optional[str],
    district: Optional[str],
    taluk: Optional[str],
    village: Optional[str],
    block: Optional[str] = None,
    panchayat: Optional[str] = None,
    geo_id: Optional[str] = None,
    latitude: Optional[float],
    longitude: Optional[float],
    plot_id: Optional[int],
):
    """Resolve request geography against the authenticated farmer's profile.

    - Explicit state/district inconsistent with the profile is rejected (422);
      contradictory geography is never silently merged.
    - Missing state/district are inherited from the profile only after the
      supplied values are proven consistent.
    - Explicit block/panchayat/geo_id are verified against the effective
      geography: provable contradictions are rejected (422); when consistency
      cannot be established, inherited profile locality and coordinates are
      suppressed instead of merged. An unverifiable geo_id is dropped so it
      cannot anchor geographic coverage downstream.
    - Profile taluk, village, and coordinates are inherited only under the
      same consistency guarantee; an explicit plot never inherits profile
      coordinates.
    - Anonymous callers (``authorized_profile_id is None``) keep regional defaults.
    """

    def _clean(value):
        """Whitespace-only inputs normalize to None, consistently for all fields."""
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    state, district, taluk, village = (
        _clean(v) for v in (state, district, taluk, village)
    )
    block, panchayat, geo_id = (_clean(v) for v in (block, panchayat, geo_id))

    eff_state, eff_district = state, district
    eff_taluk, eff_village = taluk, village
    eff_block, eff_panchayat, eff_geo_id = block, panchayat, geo_id
    eff_lat, eff_lon = latitude, longitude
    eff_coord_source: Optional[str] = None
    if authorized_profile_id is None:
        return (
            eff_state, eff_district, eff_taluk, eff_village,
            eff_lat, eff_lon, eff_block, eff_panchayat, eff_geo_id,
            eff_coord_source,
        )

    prof = db.query(FarmerProfile).filter(FarmerProfile.id == authorized_profile_id).first()
    if prof is None:
        return (
            eff_state, eff_district, eff_taluk, eff_village,
            eff_lat, eff_lon, eff_block, eff_panchayat, eff_geo_id,
            eff_coord_source,
        )

    if _geo_value_conflicts(state, prof.state, normalize_state_name):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Requested state '{state}' is inconsistent with the farmer profile "
                f"state '{prof.state}'."
            ),
        )
    if _geo_value_conflicts(district, prof.district, normalize_district_name):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Requested district '{district}' is inconsistent with the farmer profile "
                f"district '{prof.district}'."
            ),
        )

    eff_state = eff_state or prof.state
    eff_district = eff_district or prof.district

    # Verify explicit block/panchayat/geo_id against the effective admin
    # geography before any profile locality is inherited. Only VERIFIED
    # geographic-master evidence counts; anything else is unverifiable.
    verified_extras = []  # (label, raw, node, chain)
    extras_unverifiable = False
    for label, raw in (("block", block), ("panchayat", panchayat), ("geo_id", geo_id)):
        if raw is None:
            continue
        if label == "geo_id":
            node, chain = _verified_geo_id_node_and_chain(db, raw)
        else:
            node, chain = _locality_node_and_chain(
                db, raw, state=eff_state, district=eff_district
            )
        if node is None:
            extras_unverifiable = True
            if label == "geo_id":
                eff_geo_id = None
            continue
        if _geo_node_admin_conflict(node, eff_state, eff_district):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Requested {label} '{raw}' is inconsistent with the effective "
                    f"geography '{eff_state}/{eff_district}'."
                ),
            )
        verified_extras.append((label, raw, node, chain))

    prof_taluk = prof.sub_district
    prof_village = prof.village
    suppress_profile_locality = extras_unverifiable
    coords_unverifiable = False

    if not suppress_profile_locality:
        # Taluk: explicit request wins; the profile taluk is inherited only when it
        # cannot contradict an explicit village (same village, or geo-master proof
        # that the requested village sits under the profile taluk).
        if eff_taluk is None and prof_taluk:
            if village is None or _geo_values_equivalent(
                db, village, prof_village, state=eff_state, district=eff_district
            ) or _locality_under_taluk(
                db, village, prof_taluk, state=eff_state, district=eff_district
            ):
                eff_taluk = prof_taluk

        # Village: explicit request wins; the profile village is inherited only when
        # consistent with the effective taluk (same taluk, or geo-master proof that
        # the profile village sits under the requested taluk).
        if eff_village is None and prof_village:
            if eff_taluk is None or _geo_values_equivalent(
                db, eff_taluk, prof_taluk, state=eff_state, district=eff_district
            ) or _locality_under_taluk(
                db, prof_village, eff_taluk, state=eff_state, district=eff_district
            ):
                eff_village = prof_village

    taluk_inherited = taluk is None and eff_taluk is not None
    village_inherited = village is None and eff_village is not None

    if verified_extras:
        # Verified extras must be mutually consistent (same geo branch).
        for i in range(len(verified_extras)):
            for j in range(i + 1, len(verified_extras)):
                _, _, node_a, chain_a = verified_extras[i]
                _, _, node_b, chain_b = verified_extras[j]
                if not _geo_nodes_related(node_a, chain_a, node_b, chain_b):
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail=(
                            "Requested block/panchayat/geo_id values are mutually "
                            "inconsistent."
                        ),
                    )
        # Each verified extra must be consistent with the effective taluk and
        # village. A contradiction against an explicit request value is rejected;
        # against inherited profile locality it suppresses the inheritance;
        # an unverifiable counterpart means consistency cannot be established.
        for _, _, extra_node, extra_chain in verified_extras:
            for loc_name, loc_inherited in (
                (eff_taluk, taluk_inherited),
                (eff_village, village_inherited),
            ):
                if not loc_name:
                    continue
                loc_node, loc_chain = _locality_node_and_chain(
                    db, loc_name, state=eff_state, district=eff_district
                )
                if loc_node is None:
                    if loc_inherited:
                        suppress_profile_locality = True
                    else:
                        coords_unverifiable = True
                    continue
                if not _geo_nodes_related(extra_node, extra_chain, loc_node, loc_chain):
                    if loc_inherited:
                        suppress_profile_locality = True
                    else:
                        raise HTTPException(
                            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=(
                                f"Requested locality '{loc_name}' is inconsistent "
                                "with the supplied block/panchayat/geo_id."
                            ),
                        )

    if suppress_profile_locality:
        eff_taluk, eff_village = taluk, village

    # Coordinates: profile coordinates are inherited only when the effective
    # locality does not diverge from the profile's own locality. An explicit
    # locality override that changes the geographic context suppresses them;
    # a missing counterpart on either side cannot be validated against the
    # profile locality, so it also counts as divergent. Verified block /
    # panchayat / geo_id values additionally require a resolved effective
    # locality anchor; without one the coordinates cannot be validated.
    # Verified-boundary proof is unavailable for point coordinates, so
    # divergent locality always wins over coordinate inheritance.
    def _locality_diverged(eff_value: Optional[str], prof_value: Optional[str]) -> bool:
        if eff_value is None and prof_value is None:
            return False
        if eff_value is None or prof_value is None:
            return True
        return not _geo_values_equivalent(
            db, eff_value, prof_value, state=eff_state, district=eff_district
        )

    locality_diverged = _locality_diverged(eff_taluk, prof_taluk) or _locality_diverged(
        eff_village, prof_village
    )
    if suppress_profile_locality or coords_unverifiable:
        locality_diverged = True
    elif verified_extras:
        anchor_resolved = any(
            _locality_node_and_chain(db, nm, state=eff_state, district=eff_district)[0] is not None
            for nm in (eff_taluk, eff_village)
            if nm
        )
        if not anchor_resolved:
            locality_diverged = True
    if plot_id is None and eff_lat is None and eff_lon is None and not locality_diverged:
        eff_lat, eff_lon = prof.latitude, prof.longitude
        if eff_lat is not None and eff_lon is not None:
            # Mark profile-derived coordinates so downstream resolution can
            # prefer verified plot geometry over prefilled profile centroids.
            eff_coord_source = "FARMER_PROFILE"
    return (
        eff_state, eff_district, eff_taluk, eff_village,
        eff_lat, eff_lon, eff_block, eff_panchayat, eff_geo_id,
        eff_coord_source,
    )


@router.get("/catalog", response_model=CropCatalogResponse)
def get_crop_catalog(db: Session = Depends(get_db)):
    """Returns supported Kerala / Palakkad crops with official agronomic envelopes and data sources."""
    profiles = agricultural_data_service.list_supported_crops()
    return CropCatalogResponse(
        region_focus="Kerala / Palakkad",
        crops=[
            CropCatalogItemSchema(
                crop_id=p.crop_id,
                crop_name=p.crop_name,
                canonical_market_name=p.canonical_market_name,
                category=p.category,
                preferred_soils=list(p.preferred_soils),
                ph_optimal=list(p.ph_optimal),
                suitable_seasons=list(p.suitable_seasons),
                irrigation_essential=p.irrigation_essential,
                baseline_yield_min_t_ha=p.baseline_yield_min_t_ha,
                baseline_yield_point_t_ha=p.baseline_yield_point_t_ha,
                baseline_yield_max_t_ha=p.baseline_yield_max_t_ha,
                yield_data_sufficiency=p.yield_data_sufficiency,
                yield_notes=p.yield_notes,
                source_citations=list(p.source_citations),
            )
            for p in profiles
        ],
        data_sources=agricultural_data_service.get_official_sources(),
        price_only_crops=price_only_crop_options(db=db, state="Kerala", district="Palakkad"),
    )


@router.get("/suitability", response_model=CropSuitabilityResponse)
def assess_crop_suitability(
    state: Optional[str] = Query(default=None, min_length=1, max_length=80),
    district: Optional[str] = Query(default=None, min_length=1, max_length=80),
    taluk: Optional[str] = Query(default=None, max_length=80),
    season: Optional[str] = Query(default=None, max_length=40),
    soil_type: Optional[str] = Query(default=None, max_length=50),
    soil_ph: Optional[float] = Query(default=None, ge=0.0, le=14.0),
    nitrogen_kg_ha: Optional[float] = Query(default=None, ge=0.0, le=2000.0),
    phosphorus_kg_ha: Optional[float] = Query(default=None, ge=0.0, le=1000.0),
    potassium_kg_ha: Optional[float] = Query(default=None, ge=0.0, le=3000.0),
    organic_carbon_pct: Optional[float] = Query(default=None, ge=0.0, le=15.0),
    drainage: Optional[str] = Query(default=None, max_length=40),
    irrigation_available: Optional[bool] = Query(default=None),
    water_source: Optional[str] = Query(default=None, max_length=50),
    rainfall_mm: Optional[float] = Query(default=None, ge=0.0, le=10000.0),
    temperature_c: Optional[float] = Query(default=None, ge=-10.0, le=60.0),
    humidity_pct: Optional[float] = Query(default=None, ge=0.0, le=100.0),
    area_ha: Optional[float] = Query(default=None, gt=0.0, le=10000.0),
    area_acres: Optional[float] = Query(default=None, gt=0.0, le=25000.0),
    crop: Optional[str] = Query(default=None, max_length=100),
    farmer_profile_id: Optional[int] = Query(default=None, gt=0),
    plot_id: Optional[int] = Query(default=None, gt=0),
    block: Optional[str] = Query(default=None, max_length=80),
    panchayat: Optional[str] = Query(default=None, max_length=80),
    village: Optional[str] = Query(default=None, max_length=80),
    geo_id: Optional[str] = Query(default=None, max_length=64),
    latitude: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    longitude: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    use_regional_soil_estimate: bool = Query(default=False),
    allow_remote_soilgrids: bool = Query(default=False),
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """Evaluates rule-based multi-factor crop suitability with explicit missing-input & confidence tracking."""
    authorized_profile_id = _resolve_authorized_farmer_profile_id(
        farmer_profile_id,
        current_user,
        db,
    )
    _resolve_authorized_plot(plot_id, authorized_profile_id, db)
    (
        eff_state,
        eff_district,
        eff_taluk,
        eff_village,
        eff_lat,
        eff_lon,
        eff_block,
        eff_panchayat,
        eff_geo_id,
        eff_coord_source,
    ) = _resolve_authenticated_geography(
        authorized_profile_id=authorized_profile_id,
        db=db,
        state=state,
        district=district,
        taluk=taluk,
        village=village,
        block=block,
        panchayat=panchayat,
        geo_id=geo_id,
        latitude=latitude,
        longitude=longitude,
        plot_id=plot_id,
    )
    result = crop_suitability_service.assess_all(
        crop=crop,
        state=eff_state,
        district=eff_district,
        taluk=eff_taluk,
        block=eff_block,
        panchayat=eff_panchayat,
        village=eff_village,
        geo_id=eff_geo_id,
        plot_id=plot_id,
        latitude=eff_lat,
        longitude=eff_lon,
        season=season,
        soil_type=soil_type,
        soil_ph=soil_ph,
        nitrogen_kg_ha=nitrogen_kg_ha,
        phosphorus_kg_ha=phosphorus_kg_ha,
        potassium_kg_ha=potassium_kg_ha,
        organic_carbon_pct=organic_carbon_pct,
        drainage=drainage,
        irrigation_available=irrigation_available,
        water_source=water_source,
        rainfall_mm=rainfall_mm,
        temperature_c=temperature_c,
        humidity_pct=humidity_pct,
        area_ha=area_ha,
        area_acres=area_acres,
        farmer_profile_id=authorized_profile_id,
        use_regional_soil_estimate=use_regional_soil_estimate,
        allow_remote_soilgrids=allow_remote_soilgrids,
        coordinate_source=eff_coord_source,
        db=db,
    )
    for assessment in result.get("assessments", []):
        advice = crop_advice_availability(
            assessment["crop_name"],
            db=db,
            state=eff_state,
            district=eff_district,
        )
        assessment.update(
            {
                "price_available": advice.price_available,
                "advice_available": advice.advice_available,
                "advice_unavailable_reason": advice.advice_unavailable_reason,
            }
        )
    result["price_only_crops"] = price_only_crop_options(
        db=db,
        state=eff_state or "Kerala",
        district=eff_district or "Palakkad",
    )
    return result


@router.post("/estimate-yield", response_model=YieldEstimationResponse)
def estimate_crop_yield(
    req: YieldEstimationRequest,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """Estimates expected regional crop yield (tonnes/ha) and farm production (tonnes) using evidence-based adjustments."""
    authorized_profile_id = _resolve_authorized_farmer_profile_id(
        req.farmer_profile_id,
        current_user,
        db,
    )
    _resolve_authorized_plot(req.plot_id, authorized_profile_id, db)
    (
        eff_state,
        eff_district,
        eff_taluk,
        eff_village,
        eff_lat,
        eff_lon,
        eff_block,
        eff_panchayat,
        eff_geo_id,
        eff_coord_source,
    ) = _resolve_authenticated_geography(
        authorized_profile_id=authorized_profile_id,
        db=db,
        state=req.state,
        district=req.district,
        taluk=req.taluk,
        village=req.village,
        block=req.block,
        panchayat=req.panchayat,
        geo_id=req.geo_id,
        latitude=req.latitude,
        longitude=req.longitude,
        plot_id=req.plot_id,
    )
    result = yield_estimation_service.estimate_crop_yield(
        crop_name=req.crop_name,
        db=db,
        state=eff_state,
        district=eff_district,
        taluk=eff_taluk,
        block=eff_block,
        panchayat=eff_panchayat,
        village=eff_village,
        geo_id=eff_geo_id,
        plot_id=req.plot_id,
        latitude=eff_lat,
        longitude=eff_lon,
        season=req.season,
        soil_type=req.soil_type,
        soil_ph=req.soil_ph,
        nitrogen_kg_ha=req.nitrogen_kg_ha,
        phosphorus_kg_ha=req.phosphorus_kg_ha,
        potassium_kg_ha=req.potassium_kg_ha,
        organic_carbon_pct=req.organic_carbon_pct,
        drainage=req.drainage,
        irrigation_available=req.irrigation_available,
        water_source=req.water_source,
        rainfall_mm=req.rainfall_mm,
        temperature_c=req.temperature_c,
        humidity_pct=req.humidity_pct,
        area_ha=req.area_ha,
        area_acres=req.area_acres,
        farmer_profile_id=authorized_profile_id,
        use_regional_soil_estimate=req.use_regional_soil_estimate,
        allow_remote_soilgrids=req.allow_remote_soilgrids,
        coordinate_source=eff_coord_source,
    )
    advice = crop_advice_availability(
        req.crop_name,
        db=db,
        state=eff_state,
        district=eff_district,
    )
    if hasattr(result, "model_copy"):
        return result.model_copy(
            update={
                "price_available": advice.price_available,
                "advice_available": advice.advice_available,
                "advice_unavailable_reason": advice.advice_unavailable_reason,
            }
        )
    return {
        **result,
        "price_available": advice.price_available,
        "advice_available": advice.advice_available,
        "advice_unavailable_reason": advice.advice_unavailable_reason,
    }


@router.post("/estimate-cost", response_model=CultivationCostResponse)
def estimate_cultivation_cost(
    req: CultivationCostRequest,
    db: Session = Depends(get_db),
):
    """Estimates 13-category cultivation costs with strict precedence for farmer-entered actuals."""
    try:
        farmer_items = (
            [item.model_dump() for item in req.farmer_costs]
            if req.farmer_costs is not None
            else None
        )
        result = cultivation_cost_service.estimate_cost(
            crop_name=req.crop_name,
            state=req.state,
            district=req.district,
            area_acres=req.area_acres,
            area_ha=req.area_ha,
            farmer_costs=farmer_items,
            mandi_distance_km=req.mandi_distance_km,
            expected_yield_t_ha=req.expected_yield_t_ha,
            allow_scale_of_finance_estimates=req.allow_scale_of_finance_estimates,
            scale_variant_multiplier=req.scale_variant_multiplier,
            db=db,
        )
        advice = crop_advice_availability(
            req.crop_name,
            db=db,
            state=req.state,
            district=req.district,
        )
        if hasattr(result, "model_copy"):
            return result.model_copy(
                update={
                    "price_available": advice.price_available,
                    "advice_available": advice.advice_available,
                    "advice_unavailable_reason": advice.advice_unavailable_reason,
                }
            )
        return {
            **result,
            "price_available": advice.price_available,
            "advice_available": advice.advice_available,
            "advice_unavailable_reason": advice.advice_unavailable_reason,
        }
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

