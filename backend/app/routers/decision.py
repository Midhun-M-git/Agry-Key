"""Authenticated farm decision planning router."""

from datetime import date, timedelta
from statistics import median
import logging
import json
import math
from pathlib import Path

from app.intelligence.decision.models import MissingDataStatus, ProvenanceObservation

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.intelligence.constants import DataQuality
from types import SimpleNamespace
from app.intelligence.decision.catalog_adapter import KAU_ICAR_SUPPLEMENTAL_METADATA
from app.models.user import FarmerProfile
from app.models.economics import DistrictCropProduction
from app.intelligence.processing.evidence import market_evidence, today_ist
from app.models.economics import MarketPriceTrend
from app.services.adaptive_agro_engine import plot_yield_evidence
from app.routers.onboarding import get_authorized_farmer_profile
from app.schemas.soil import is_current_lab_date
from app.schemas.decision import (
    AutoAlternativeCropItem,
    AutoDecisionRequest,
    AutoDecisionResponse,
    CropFinancialGateResult,
    SeasonalCropIdea,
    BudgetPlanInput,
    ClimateObservationInput,
    ClimatePlanInput,
    DecisionPlanRequest,
    DecisionPlanResponse,
    DecisionPreferencesInput,
    SoilObservationInput,
    WaterPlanInput,
)
from app.services.agricultural_data_service import agricultural_data_service
from app.services.crop_advice_availability import crop_advice_availability
from app.services.decision_orchestration_service import (
    _dedupe_preserve_order,
    apply_authoritative_farm_profile,
    decision_orchestration_service,
)
from app.services.farm_telemetry import collect_telemetry
from app.services.crop_outlook import crop_outlook
from app.services.location_intelligence_service import resolve_location_agricultural_context

logger = logging.getLogger(__name__)
_INTENSITY = json.loads((Path(__file__).parents[1] / "data" / "kerala_district_intensity.json").read_text(encoding="utf8"))
_COST_HISTORY = json.loads((Path(__file__).parents[1] / "data" / "kerala_historical_cost_a.json").read_text(encoding="utf8"))


def state_cost_history(state):
    """Display only. State Cost A cannot fill plot expenses or budget checks."""
    return _COST_HISTORY if state and state.strip().casefold() == "kerala" else None


_NON_BLOCKING_TELEMETRY_GAPS = frozenset({"diesel", "omc_source", "agmarknet"})


def recent_plot_quotes(db, state, district):
    """Dated price scenarios only. Equal weight per mandi on the newest day."""
    if state != "Kerala" or not district:
        return {}
    m = MarketPriceTrend
    rows = db.query(m.commodity_name, m.observation_date, m.mandi_name, m.variety,
                    m.grade, m.price_unit, m.modal_price, m.official_source).filter(
        *market_evidence(), m.state == state, m.district == district,
        m.observation_date >= today_ist() - timedelta(days=7),
        m.commodity_name.in_(("Banana", "Paddy (Dhan) Common", "Cassava / Tapioca")),
        m.official_source.ilike("%agmarknet%"),
    ).order_by(m.observation_date.desc(), m.fetched_at.desc(), m.id.desc())
    days, markets = {}, {}
    for crop, day, mandi, variety, grade, unit, price, source in rows:
        price = float(price)
        market = (mandi or "").strip().casefold()
        scale = {"kg": 1, "quintal": 100, "tonne": 1000}.get(unit)
        if not market or not scale or not _finite_positive(price) or "benchmark" in source.lower():
            continue
        if days.setdefault(crop, day) != day:
            continue
        key = ((variety or "").strip().casefold(), (grade or "").strip().casefold())
        markets.setdefault(crop, {}).setdefault(market, {}).setdefault(key, price / scale)
    return {
        crop: {"district": district, "day": days[crop].isoformat(),
               "source": "Agmarknet", "markets": len(group),
               "inr_per_kg": median(median(v.values()) for v in group.values())}
        for crop, group in markets.items()
    }


def district_yield_history(db, state, district):
    if not state or not district or state.casefold() != "kerala":
        return {}
    model = DistrictCropProduction
    rows = db.query(model.crop_name, model.agricultural_year, model.reported_yield_t_ha,
                    model.official_source, model.source_record_id).filter(
        model.state == "Kerala", model.district == district,
        model.official_source == "Kerala DES EARAS https://www.ecostat.kerala.gov.in/dataset/28",
        model.validation_status == "VALID", model.season == "ANNUAL",
        model.publication_date <= today_ist(), model.reported_yield_t_ha.isnot(None),
    ).order_by(model.agricultural_year.desc())
    history = {}
    for crop, year, value, source, key in rows:
        if crop not in history:
            history[crop] = ProvenanceObservation[float](
                value=value, unit="t/ha", source=source, source_id=key, region=district,
                applicable_season=year, data_quality=DataQuality.HISTORICAL,
                missing_status=MissingDataStatus.AVAILABLE,
                notes="District annual productivity across seasons.",
            ).model_dump(mode="json")
    return history


def district_intensity(state, district):
    if not state or state.casefold() != "kerala" or not district:
        return None
    value = _INTENSITY["percent"].get(district.strip().casefold())
    if value is None:
        return None
    return ProvenanceObservation[float](
        value=value, unit="%", region=district, applicable_season=_INTENSITY["year"],
        source=_INTENSITY["source"], source_id="KERALA_DES_80",
        data_quality=DataQuality.HISTORICAL, missing_status=MissingDataStatus.AVAILABLE,
        notes="District gross cropped area divided by net cropped area, expressed as a percentage.",
    ).model_dump(mode="json")

router = APIRouter(prefix="/decision", tags=["Decision Planning"])


def _crop_advice_disclosures(db: Session, *, state, district, requested=None):
    names = list(dict.fromkeys([*(requested or []), "Cotton", "Maize", "Pulses", "Wheat"]))
    return [
        crop_advice_availability(name, db=db, state=state, district=district)
        for name in names
    ]


def _seasonal_crop_ideas(telemetry: dict) -> list[SeasonalCropIdea]:
    """Build non-financial, explicitly conditional seasonal candidates from telemetry."""
    profiles = {
        profile.crop_id: profile
        for profile in agricultural_data_service.list_supported_crops()
    }
    agronomic_missing = telemetry.get("agronomic_missing")
    if agronomic_missing is None:
        agronomic_missing = [
            key for key in telemetry.get("missing", [])
            if key not in _NON_BLOCKING_TELEMETRY_GAPS
        ]
    unverified = sorted(set(agronomic_missing or []))
    status = "CONDITIONAL" if unverified else "SEASONAL_CANDIDATE"
    ideas: list[SeasonalCropIdea] = []
    candidate_ids = telemetry.get("seasonal_candidates")
    if candidate_ids is None:
        # Older test adapters and rolling deployments may expose only eligible.
        candidate_ids = telemetry.get("eligible") or []
    for crop_id in dict.fromkeys(candidate_ids or []):
        profile = profiles.get(str(crop_id))
        if profile is None:
            continue
        ideas.append(SeasonalCropIdea(
            crop_id=profile.crop_id,
            crop_name=profile.crop_name,
            suitability_status=status,
            unverified_inputs=unverified,
        ))
    return ideas


def _compare_filtered_returns(
    options: list[AutoAlternativeCropItem], original_id: str | None,
) -> tuple[float | None, list[AutoAlternativeCropItem]]:
    """Compare only within one plot request, after eligibility and budget checks."""
    original = next((row for row in options if row.crop_id == original_id), None)
    if original is None:
        return None, options

    baseline = original.expected_net_profit_inr
    compared = []
    for row in options:
        if (
            row.crop_id != original_id
            and _finite_positive(original.crop_duration_days)
            and row.crop_duration_days == original.crop_duration_days
            and (original.price_target_date or "").strip()
            and row.price_target_date == original.price_target_date
            and (original.cost_basis or "").strip()
            and row.cost_basis == original.cost_basis
            and _finite_positive(baseline)
            and _finite_positive(row.expected_net_profit_inr)
        ):
            row = row.model_copy(update={
                "profit_difference_vs_original_inr": round(row.expected_net_profit_inr - baseline, 2),
            })
        compared.append(row)
    return baseline, compared


def _finite_number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _finite_positive(value) -> bool:
    return _finite_number(value) and value > 0


def _financial_gate_blockers(item, *, agronomically_eligible: bool) -> list[str]:
    """Return the same blockers used to decide whether an item can be a financial alternative."""
    fin = item.financial_summary
    blockers: list[str] = []
    if not agronomically_eligible:
        blockers.append("agronomic_evidence")
    if item.feasibility_status.value != "FEASIBLE":
        blockers.append("crop_feasibility")
    if not item.meets_evidence_threshold or item.evidence_quality not in {"HIGH", "MEDIUM"}:
        blockers.append("evidence_coverage")
    costs = getattr(fin, "cost_items_inr", None)
    if (
        fin.cost_coverage_status != "COMPLETE_COSTS"
        or not _finite_positive(fin.total_costs_inr)
        or not costs
        or any(not _finite_number(amount) or amount < 0 for amount in costs.values())
    ):
        blockers.append("cost_coverage")
    if fin.financial_status != "complete":
        blockers.append("financial_data")
    if (
        getattr(fin, "price_is_stale", None) is not False
        or not getattr(fin, "price_market", None)
        or not getattr(fin, "price_commodity", None)
        or not getattr(fin, "price_observation_date", None)
        or not getattr(fin, "price_target_date", None)
        or not getattr(fin, "price_source", None)
        or fin.forecast_status != "VALIDATED_FORECAST"
        or not fin.forecast_model_version
        or not _finite_positive(fin.expected_price_inr_per_tonne)
    ):
        blockers.append("price_forecast")
    yield_range = item.risk_assessment.yield_range_t_ha or {}
    expected_yield = yield_range.get("expected")
    if expected_yield is None:
        expected_yield = yield_range.get("mid")
    if fin.yield_model_status != "ML_VALIDATED" or not _finite_positive(expected_yield):
        blockers.append("yield_forecast")
    investment = fin.cultivation_investment_inr
    if investment is not None and (not _finite_number(investment) or investment < 0):
        blockers.append("investment_requirement")
    if not _finite_positive(fin.expected_net_return_inr):
        blockers.append("positive_net_return")
    if not _finite_number(fin.conservative_return_inr):
        blockers.append("downside_scenario")
    return _dedupe_preserve_order(blockers)


def _crop_financial_gate_results(
    *,
    seasonal_ideas: list[SeasonalCropIdea],
    ranking,
    eligible_crop_ids: set[str],
    budget_inr: float | None,
) -> list[CropFinancialGateResult]:
    primary_ranked_ids = {item.crop_id for item in ranking.primary_ranked_crops}
    ranked_by_id = {}
    for item in [
        *ranking.primary_ranked_crops,
        *ranking.conditional_ranked_crops,
    ]:
        ranked_by_id.setdefault(item.crop_id, item)
    excluded_by_id = {item.crop_id: item for item in ranking.excluded_crops}

    results: list[CropFinancialGateResult] = []
    for idea in seasonal_ideas:
        item = ranked_by_id.get(idea.crop_id)
        if item is None:
            excluded = excluded_by_id.get(idea.crop_id)
            if excluded is None:
                blockers = ["financial_evaluation_unavailable"]
                explanation = []
            else:
                blockers = ["crop_feasibility"]
                if excluded.missing_inputs:
                    blockers.append("agronomic_evidence")
                explanation = _dedupe_preserve_order(
                    list(excluded.exclusion_reasons) + list(excluded.missing_inputs)
                )
            results.append(CropFinancialGateResult(
                crop_id=idea.crop_id,
                crop_name=idea.crop_name,
                status="NOT_EVALUATED",
                blocking_evidence=blockers,
                explanation=explanation,
            ))
            continue

        blockers = _financial_gate_blockers(
            item,
            agronomically_eligible=idea.crop_id in eligible_crop_ids,
        )
        if idea.crop_id not in primary_ranked_ids:
            blockers = _dedupe_preserve_order(blockers + ["primary_ranking"])
        if blockers:
            gate_status = "BLOCKED"
        else:
            investment = item.financial_summary.cultivation_investment_inr
            if budget_inr is not None and (
                not _finite_number(investment) or investment < 0
            ):
                blockers = ["investment_requirement"]
                gate_status = "BUDGET_CONSTRAINED"
            elif budget_inr is not None and investment > budget_inr:
                blockers = ["budget_match"]
                gate_status = "BUDGET_CONSTRAINED"
            else:
                gate_status = "FINANCIAL_CHECKS_PASSED"
        results.append(CropFinancialGateResult(
            crop_id=idea.crop_id,
            crop_name=idea.crop_name,
            status=gate_status,
            # Only region-checked ranked crops reach here. This authorizes
            # a field check, never a financial estimate or budget match.
            conditional_field_option=(
                budget_inr is None
                and item.feasibility_status.value == "CONDITIONALLY_FEASIBLE"
            ),
            blocking_evidence=blockers,
            explanation=list(item.qualification_warnings),
        ))
    return results


@router.post("/plan", response_model=DecisionPlanResponse)
async def plan_farm_decisions_endpoint(
    request: DecisionPlanRequest,
    profile: FarmerProfile = Depends(get_authorized_farmer_profile),
    db: Session = Depends(get_db),
):
    """Generate a ranked crop evaluation and farm land allocation for the authenticated farmer."""
    try:
        effective_request, profile_notes, persisted_provenance = apply_authoritative_farm_profile(
            request,
            profile=profile,
            db=db,
        )
        response = decision_orchestration_service.plan_farm_decisions(
            effective_request,
            db=db,
            authorized_farmer_profile_id=profile.id,
            persisted_provenance=persisted_provenance,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(
            "Unhandled error during decision planning for farmer_profile_id=%s",
            profile.id,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected internal error occurred while generating the decision plan.",
        ) from exc

    if profile_notes:
        response = response.model_copy(
            update={"warnings": _dedupe_preserve_order(list(response.warnings) + profile_notes)}
        )
    response = response.model_copy(
        update={
            "crop_advice_availability": _crop_advice_disclosures(
                db,
                state=effective_request.state,
                district=effective_request.district,
                requested=effective_request.crops,
            )
        }
    )
    return response


@router.post("/auto-recommend", response_model=AutoDecisionResponse)
async def auto_recommend_crops_endpoint(
    request: AutoDecisionRequest,
    profile: FarmerProfile = Depends(get_authorized_farmer_profile),
    db: Session = Depends(get_db),
):
    """Automatically resolve location agricultural context and rank profit-driven crop alternatives."""
    selected = None
    if request.plot_id is not None:
        selected = next((p for p in profile.plots if p.id == request.plot_id and p.farmer_confirmed), None)
        if not selected:
            raise HTTPException(404, "Confirmed plot not found")
        request = request.model_copy(update={"latitude": selected.latitude, "longitude": selected.longitude})
    plot_context = {
        "active_plot_id": selected.id,
        "active_plot_name": selected.plot_name,
        "active_plot_crop_sowed": selected.crop_sowed,
        "active_plot_current_crop": selected.current_crop,
    } if selected else {}
    different_region = any(
        supplied and supplied.strip().casefold() != (saved or "").strip().casefold()
        for supplied, saved in ((request.state, profile.state), (request.district, profile.district))
    )
    use_saved_location = not selected and not different_region
    loc_ctx = resolve_location_agricultural_context(
        db,
        latitude=request.latitude if request.latitude is not None or not use_saved_location else profile.latitude,
        longitude=request.longitude if request.longitude is not None or not use_saved_location else profile.longitude,
        state=request.state or profile.state,
        district=request.district or profile.district,
        sub_district=request.sub_district or (profile.sub_district if use_saved_location else None),
        village=request.village or (profile.village if use_saved_location else None),
        geo_type=request.geo_type,
        location_source=request.location_source,
        farmer_profile=profile if not different_region or selected else None,
        plot_id=selected.id if selected else None,
        allow_remote_soil=request.allow_remote_soil,
    )
    resolved_loc = loc_ctx["location"]
    geo_res_dict = loc_ctx.get("geo_resolution") or {}
    geo_status = str(resolved_loc.get("geo_resolution_status") or "UNRESOLVED")
    geo_candidates = list(geo_res_dict.get("candidates") or [])

    if geo_status == "AMBIGUOUS":
        ambiguity_msg = (
            geo_res_dict.get("reason")
            or "Location matches multiple administrative entities. Please select the exact locality before planning."
        )
        return AutoDecisionResponse(
            **plot_context,
            location_context=resolved_loc,
            geo_resolution_status="AMBIGUOUS",
            geo_candidates=geo_candidates,
            data_collection_status={
                "weather": {"status": "DEFERRED_AMBIGUOUS_LOCATION"},
                "soil": {"status": "DEFERRED_AMBIGUOUS_LOCATION"},
                "market": {"status": "DEFERRED_AMBIGUOUS_LOCATION"},
                "recommendation_status": "EVIDENCE_INSUFFICIENT",
                "missing_evidence": ["location"],
            },
            recommendation_status="LOCATION_REQUIRED",
            seasonal_crop_ideas=[],
            recommended_alternatives=[],
            decision_plan=None,
            stale_warnings=[ambiguity_msg],
            last_updated_at=None,
            crop_advice_availability=_crop_advice_disclosures(
                db, state=request.state or profile.state, district=request.district or profile.district,
                requested=[request.original_crop] if request.original_crop else None,
            ),
        )

    eff_state = resolved_loc.get("state") or profile.state
    eff_district = resolved_loc.get("district") or profile.district
    plots = [selected] if selected else list(profile.plots or [])
    eff_area = sum(float(p.acreage or 0) for p in plots) or request.farm_area
    eff_unit = "acres" if any(p.acreage for p in plots) else request.area_unit
    last_updated = max(
        (stamp for key in ("weather", "market")
         if (stamp := loc_ctx[key].get("last_updated_at"))),
        default=None,
    )
    evidence = {key: loc_ctx.get(key) for key in (
        "weather", "market", "soil", "fuel", "production_records_available", "cultivation_cost_records_available"
    )}
    telemetry = await collect_telemetry(
        resolved_loc.get("latitude"), resolved_loc.get("longitude"), eff_state, eff_district,
        loc_ctx["fuel"] if loc_ctx["fuel"].get("official") else None,
        current_market=loc_ctx["market"].get("current_agmarknet", ()),
        season=request.season,
        resolved_soil=loc_ctx["soil"] if selected and resolved_loc.get("nearest_reference_district_km") is None else None,
    )
    # The telemetry may be shared by nearby plots. Never mutate it with
    # private harvest data, or reuse a prior plot's observations.
    telemetry = dict(telemetry)
    telemetry.pop("plot_yields", None)
    telemetry.pop("yield_plot_id", None)
    evidence["district_yield_history"] = district_yield_history(db, eff_state, eff_district)
    evidence["state_cost_history"] = state_cost_history(eff_state)
    evidence["district_cropping_intensity"] = district_intensity(eff_state, eff_district)
    # The dashboard can have a grid sample even if the local resolver missed
    # its cache. Preserve higher-priority lab and survey evidence.
    grid = telemetry.get("soilgrids") or {}
    if (loc_ctx["soil"].get("status") != "AVAILABLE"
            and grid.get("ph_level") is not None
            and resolved_loc.get("nearest_reference_district_km") is None
            and len(plots) == 1 and plots[0].farmer_confirmed
            and plots[0].latitude == resolved_loc.get("latitude")
            and plots[0].longitude == resolved_loc.get("longitude")):
        loc_ctx["soil"] = evidence["soil"] = {
            **grid, "status": "AVAILABLE", "data_quality": "ESTIMATED",
            "source": "ISRIC SoilGrids v2.0 (CC BY 4.0)",
            "source_classification": "SOILGRIDS_SPATIAL_ESTIMATE",
            "evidence_type": "ESTIMATED", "confidence": "LOW",
            "geographic_resolution": "250 m", "is_plot_specific": False,
        }
    orig_id = None
    if request.original_crop:
        orig_prof = agricultural_data_service.get_crop_profile(request.original_crop)
        orig_id = orig_prof.crop_id if orig_prof else request.original_crop.strip().lower()
    if eff_area and eff_unit.lower() in {"acre", "acres", "ha", "hectare", "hectares"}:
        telemetry["area_acres"] = float(eff_area) * (1 if eff_unit.lower().startswith("acre") else 2.47105381)
    if resolved_loc.get("nearest_reference_district_km") is None and len(plots) <= 1:
        telemetry["crop_outlook"] = crop_outlook(
            db, eff_state, eff_district, profile.id,
            telemetry.get("seasonal_candidates") or telemetry.get("eligible"),
            (telemetry.get("open_meteo") or {}).get("daily_temperature_c"),
        )
    evidence["telemetry"] = telemetry
    evidence["fuel"] = telemetry["fuel"] or loc_ctx["fuel"]
    telemetry_missing = list(telemetry.get("missing") or [])
    raw_non_blocking = telemetry.get("non_blocking_missing")
    non_blocking_missing = (
        list(raw_non_blocking or [])
        if raw_non_blocking is not None
        else [key for key in telemetry_missing if key in _NON_BLOCKING_TELEMETRY_GAPS]
    )
    raw_agronomic_missing = telemetry.get("agronomic_missing")
    raw_blocking_missing = telemetry.get("blocking_missing")
    if raw_blocking_missing is None:
        raw_blocking_missing = (
            raw_agronomic_missing
            if raw_agronomic_missing is not None
            else [key for key in telemetry_missing if key not in _NON_BLOCKING_TELEMETRY_GAPS]
        )
    blocking_missing = list(raw_blocking_missing or [])
    agronomic_missing = list(
        raw_agronomic_missing if raw_agronomic_missing is not None else blocking_missing
    )
    seasonal_ideas = _seasonal_crop_ideas(telemetry)
    context_missing: list[str] = []
    if not eff_state or not eff_district or resolved_loc.get("nearest_reference_district_km") is not None:
        context_missing.append("location")
    if not eff_area or eff_area <= 0:
        context_missing.append("area")
    if len(plots) > 1:
        context_missing.append("plot_selection")
    if "location" in context_missing:
        # Do not present a state-level season match as a farm-specific idea when
        # the administrative location cannot be resolved safely.
        seasonal_ideas = []
    if selected and not context_missing and geo_status != "AMBIGUOUS":
        ids = {idea.crop_id for idea in seasonal_ideas}
        if selected.crop_sowed and selected.current_crop:
            crop = agricultural_data_service.get_crop_profile(selected.current_crop)
            if crop:
                ids.add(crop.crop_id)
        observed = plot_yield_evidence(db, profile.id, selected.id, ids)
        if observed:
            telemetry["plot_yields"] = observed
            telemetry["yield_plot_id"] = selected.id
    if not seasonal_ideas and "location" not in context_missing:
        exclusions = set((telemetry.get("excluded") or {}).values())
        reason = "sowing_window" if exclusions == {"sowing_window"} else "crop_match"
        blocking_missing = _dedupe_preserve_order(blocking_missing + [reason])
        telemetry_missing = _dedupe_preserve_order(telemetry_missing + [reason])
    blocking_missing = _dedupe_preserve_order(blocking_missing + context_missing)
    if blocking_missing:
        # A missing soil or weather measurement blocks a forecast, but the
        # phone can still compare dated market observations with past costs.
        if seasonal_ideas and selected and not context_missing and geo_status != "AMBIGUOUS":
            evidence["recent_plot_quotes"] = recent_plot_quotes(db, eff_state, eff_district)
        missing = _dedupe_preserve_order(telemetry_missing + context_missing)
        recommendation_status = (
            "CROP_IDEAS_ONLY" if seasonal_ideas
            else "LOCATION_REQUIRED" if "location" in context_missing
            else "NO_SEASONAL_CANDIDATE" if "sowing_window" in missing or "crop_match" in missing
            else "INSUFFICIENT_AGRONOMIC_EVIDENCE"
        )
        evidence["missing_evidence"] = missing
        evidence["blocking_missing_evidence"] = blocking_missing
        evidence["agronomic_missing_evidence"] = agronomic_missing
        evidence["non_blocking_evidence"] = non_blocking_missing
        evidence["recommendation_status"] = "EVIDENCE_INSUFFICIENT"
        return AutoDecisionResponse(
            **plot_context,
            location_context=resolved_loc, geo_resolution_status=geo_status,
            geo_candidates=geo_candidates,
            data_collection_status=evidence,
            original_crop_id=orig_id,
            recommendation_status=recommendation_status,
            seasonal_crop_ideas=seasonal_ideas,
            crop_financial_gate_results=[
                CropFinancialGateResult(
                    crop_id=idea.crop_id,
                    crop_name=idea.crop_name,
                    status="NOT_EVALUATED",
                    blocking_evidence=blocking_missing,
                )
                for idea in seasonal_ideas
            ],
            recommended_alternatives=[], decision_plan=None,
            stale_warnings=list(loc_ctx.get("stale_warnings", [])) + [
                "Income prediction withheld. Blocking evidence missing: "
                + ", ".join(item.replace("_", " ") for item in blocking_missing)
                + "."
            ], last_updated_at=last_updated,
            crop_advice_availability=_crop_advice_disclosures(
                db, state=eff_state, district=eff_district,
                requested=[request.original_crop] if request.original_crop else None,
            ),
        )

    missing: list[str] = []
    soil_ctx = loc_ctx["soil"]
    soil_input = SoilObservationInput(
        soil_ph=telemetry["soilgrids"].get("ph_level"),
        organic_carbon_pct=telemetry["soilgrids"].get("organic_carbon_percent"),
        soil_type=telemetry["soilgrids"].get("soil_texture"), source="ISRIC SoilGrids 0â€“5 cm",
        data_quality=DataQuality.ESTIMATED,
    )
    if (
        selected is not None
        and soil_ctx.get("status") == "AVAILABLE"
        and soil_ctx.get("source_classification") == "FARMER_LABORATORY"
        and soil_ctx.get("is_plot_specific")
        and (soil_ctx.get("geographic_coverage") or {}).get("plot_id") == selected.id
        and is_current_lab_date(soil_ctx.get("observation_date"))
    ):
        raw_dq = soil_ctx.get("data_quality")
        try:
            soil_dq = DataQuality(str(raw_dq)) if raw_dq else DataQuality.ESTIMATED
        except ValueError:
            soil_dq = DataQuality.ESTIMATED
        raw_obs_date = soil_ctx.get("measurement_or_publication_date") or soil_ctx.get("observation_date")
        parsed_obs_date = None
        if isinstance(raw_obs_date, str) and raw_obs_date:
            try:
                parsed_obs_date = date.fromisoformat(raw_obs_date[:10])
            except ValueError:
                parsed_obs_date = None
        raw_texture = soil_ctx.get("soil_texture")
        raw_source = soil_ctx.get("source") or "Knowledge Base"
        soil_input = SoilObservationInput(
            soil_type=str(raw_texture).strip()[:50] if raw_texture else None,
            soil_ph=soil_ctx.get("ph_level"),
            organic_carbon_pct=soil_ctx.get("organic_carbon_percent"),
            nitrogen_kg_ha=soil_ctx.get("nitrogen_kg_per_hectare"),
            phosphorus_kg_ha=soil_ctx.get("phosphorus_kg_per_hectare"),
            potassium_kg_ha=soil_ctx.get("potassium_kg_per_hectare"),
            # Bound to the schema limit defensively; the full source label is
            # preserved untruncated in data_collection_status.soil provenance.
            source=str(raw_source)[:1024],
            observation_date=parsed_obs_date,
            data_quality=soil_dq,
            evidence_type=soil_ctx.get("evidence_type"),
            retrieved_at=soil_ctx.get("retrieved_at"),
            spatial_resolution=soil_ctx.get("spatial_resolution"),
            geographic_scope=(soil_ctx.get("geographic_coverage") or {}).get("scope"),
            confidence=soil_ctx.get("confidence"),
            limitations=soil_ctx.get("limitations"),
        )

    weather_ctx = loc_ctx["weather"]
    # The live point reading is independent of the district archive.
    climate_input = ClimateObservationInput(
        temperature_c=telemetry["open_meteo"]["temperature_c"],
        source="Open-Meteo",
    )

    plan_req = DecisionPlanRequest(
        state=eff_state,
        district=eff_district,
        taluk=resolved_loc.get("sub_district"),
        geo_id=resolved_loc.get("geo_id"),
        geo_type=resolved_loc.get("geo_type"),
        village=resolved_loc.get("village"),
        panchayat=resolved_loc.get("panchayat"),
        block=resolved_loc.get("block"),
        geo_resolution_status=geo_status,
        geo_match_method=resolved_loc.get("geo_match_method"),
        farm_area=eff_area,
        area_unit=eff_unit,
        season=(request.season or "").strip().upper() or telemetry["season"],
        soil_info=soil_input,
        climate=ClimatePlanInput(current_weather=climate_input),
        water=WaterPlanInput(irrigation_available=request.irrigation_available),
        budget=(
            BudgetPlanInput(
                enforced=True,
                available_budget=request.budget_inr,
                budget_unit="INR",
            )
            if request.budget_inr is not None
            else None
        ),
        farmer_costs_by_crop=request.farmer_costs_by_crop,
        preferences=DecisionPreferencesInput(
            risk_preference=request.risk_preference,
            # Farmer-facing financial alternatives require an explicitly
            # promoted price model. VALIDATED-but-unpromoted candidates remain
            # unavailable until the normal promotion workflow approves them.
            allow_validated_forecast=False,
            include_conditional_crops=False,
        ),
    )

    try:
        effective_req, profile_notes, persisted_provenance = apply_authoritative_farm_profile(
            plan_req,
            soil_already_resolved=True,
            profile=SimpleNamespace(
                id=profile.id, plots=plots, state=eff_state, district=eff_district,
                sub_district=resolved_loc.get("sub_district"),
            ),
            db=db,
        )
        plan_resp = decision_orchestration_service.plan_farm_decisions(
            effective_req,
            db=db,
            authorized_farmer_profile_id=profile.id,
            persisted_provenance=persisted_provenance,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("Unhandled error during auto_recommend for farmer_profile_id=%s", profile.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected internal error occurred while generating automatic crop recommendations.",
        ) from exc

    if profile_notes:
        plan_resp = plan_resp.model_copy(
            update={"warnings": _dedupe_preserve_order(list(plan_resp.warnings) + profile_notes)}
        )

    # Keep the risk-aware ranking. Do not show provisional scores or spot-price
    # scenarios as an actionable harvest forecast. Seasonal candidates are
    # returned separately and never pass through this financial filter.
    ranked_items = []
    evidence_gaps = set()
    raw_seasonal_candidate_ids = telemetry.get("seasonal_candidates")
    if raw_seasonal_candidate_ids is None:
        raw_seasonal_candidate_ids = telemetry.get("eligible") or []
    seasonal_candidate_ids = set(raw_seasonal_candidate_ids or [])
    eligible_crop_ids = set(telemetry.get("eligible") or [])
    for item in plan_resp.ranking.primary_ranked_crops:
        gate_blockers = _financial_gate_blockers(
            item,
            agronomically_eligible=item.crop_id in eligible_crop_ids,
        )
        if item.crop_id in seasonal_candidate_ids:
            evidence_gaps.update(gate_blockers)
        if item.crop_id in eligible_crop_ids and not gate_blockers:
            ranked_items.append(item)

    crop_financial_gate_results = _crop_financial_gate_results(
        seasonal_ideas=seasonal_ideas,
        ranking=plan_resp.ranking,
        eligible_crop_ids=eligible_crop_ids,
        budget_inr=request.budget_inr,
    )
    mandis = loc_ctx["market"].get("mandis") or []
    market_avail = f"{len(mandis)} mandis ({', '.join(mandis[:2])})" if mandis else "No local mandi records cached"

    alt_items: list[AutoAlternativeCropItem] = []
    budget_excluded_unknown: list[str] = []
    for item in ranked_items:
        if item.feasibility_status.value == "INFEASIBLE":
            continue
        yield_rng = item.risk_assessment.yield_range_t_ha or {}
        exp_yield = yield_rng.get("expected") or yield_rng.get("mid")
        net_p = item.financial_summary.expected_net_return_inr
        inv_req = item.financial_summary.cultivation_investment_inr
        if request.budget_inr is not None:
            if not _finite_number(inv_req) or inv_req < 0:
                budget_excluded_unknown.append(item.crop_name)
                continue
            if inv_req > request.budget_inr:
                continue
        distance = next((score for score in getattr(item, "criterion_scores", ())
                         if score.criterion_id == "market_accessibility" and score.raw_unit == "km"), None)
        alt_obj = AutoAlternativeCropItem(
            price_market=getattr(item.financial_summary, "price_market", None),
            price_commodity=getattr(item.financial_summary, "price_commodity", None),
            price_variety=getattr(item.financial_summary, "price_variety", None),
            cost_basis=getattr(item.financial_summary, "cost_basis", None),
            cost_sources=getattr(item.financial_summary, "cost_sources", {}),
            cost_items_inr=getattr(item.financial_summary, "cost_items_inr", {}),
            additional_selling_expenses_inr=getattr(item.financial_summary, "additional_selling_expenses_inr", None),
            included_transport_inr=getattr(item.financial_summary, "included_transport_inr", None),
            market_distance_km=distance.raw_value if distance else None,
            market_distance_source=distance.source_provenance if distance else None,
            crop_id=item.crop_id,
            crop_name=item.crop_name,
            suitability_status=item.feasibility_status.value,
            expected_yield_t_ha=exp_yield,
            expected_price_inr_per_tonne=item.financial_summary.expected_price_inr_per_tonne,
            total_cultivation_cost_inr=item.financial_summary.total_costs_inr,
            expected_net_profit_inr=net_p,
            investment_requirement_inr=inv_req,
            crop_duration_days=KAU_ICAR_SUPPLEMENTAL_METADATA.get(item.crop_id, {}).get("duration_days_typical"),
            forecast_verified=True,
            price_source_type=item.financial_summary.price_source_type,
            price_source=item.financial_summary.price_source,
            price_observation_date=item.financial_summary.price_observation_date,
            price_target_date=item.financial_summary.price_target_date,
            price_is_stale=item.financial_summary.price_is_stale,
            price_lower_inr_per_tonne=item.financial_summary.price_lower_inr_per_tonne,
            price_upper_inr_per_tonne=item.financial_summary.price_upper_inr_per_tonne,
            yield_model_version=item.financial_summary.yield_model_version,
            evidence_coverage_pct=item.evidence_coverage_pct,
            optimistic_return_inr=item.financial_summary.optimistic_return_inr,
            forecast_model=item.financial_summary.forecast_model_version,
            conservative_return_inr=item.financial_summary.conservative_return_inr,
            market_availability=market_avail,
            main_risks=list(item.risks)[:3],
            confidence_level=item.evidence_quality,
            data_quality=loc_ctx["market"].get("data_quality") or "UNAVAILABLE",
            explanation=item.rank_explanation,
        )
        alt_items.append(alt_obj)

    orig_net_profit, alt_items = _compare_filtered_returns(alt_items, orig_id)
    if not alt_items:
        if ranked_items and request.budget_inr is not None:
            missing = ["budget_match"]
        elif evidence_gaps:
            missing = sorted(evidence_gaps)
        elif plan_resp.ranking.primary_ranked_crops:
            missing = ["financial_validation"]
        elif seasonal_ideas:
            missing = ["no_financially_validated_candidate"]
        else:
            missing = ["no_seasonal_candidate"]

    recommendation_status = (
        "VALIDATED_FINANCIAL" if alt_items
        else "BUDGET_CONSTRAINED" if ranked_items and request.budget_inr is not None
        else "CROP_IDEAS_ONLY" if seasonal_ideas
        else "NO_SEASONAL_CANDIDATE"
    )
    extra_warnings = list(loc_ctx["stale_warnings"])
    if budget_excluded_unknown:
        extra_warnings.append(
            "Excluded from budget-qualified recommendations due to an unknown or invalid investment requirement: "
            + ", ".join(budget_excluded_unknown)
            + "."
        )

    return AutoDecisionResponse(
        **plot_context,
        location_context=resolved_loc,
        geo_resolution_status=geo_status,
        geo_candidates=geo_candidates,
        recommendation_status=recommendation_status,
        comparison_risk_preference=request.risk_preference,
        seasonal_crop_ideas=seasonal_ideas,
        crop_financial_gate_results=crop_financial_gate_results,
        data_collection_status={
            "weather": {
                "status": weather_ctx["status"],
                "data_quality": weather_ctx["data_quality"],
                "geographic_resolution": weather_ctx["geographic_resolution"],
                "last_updated_at": weather_ctx["last_updated_at"],
            },
            "soil": {
                "status": soil_ctx.get("status"),
                "provenance": soil_ctx.get("source_classification") or soil_ctx.get("source"),
                "source": soil_ctx.get("source"),
                "evidence_type": soil_ctx.get("evidence_type"),
                "data_quality": soil_ctx.get("data_quality"),
                "measurement_or_publication_date": soil_ctx.get("measurement_or_publication_date")
                or soil_ctx.get("observation_date"),
                "retrieved_at": soil_ctx.get("retrieved_at"),
                "geographic_resolution": soil_ctx.get("geographic_resolution"),
                "geographic_coverage": soil_ctx.get("geographic_coverage"),
                "is_plot_specific": soil_ctx.get("is_plot_specific"),
                "confidence": soil_ctx.get("confidence"),
                "limitations": soil_ctx.get("limitations"),
                "recommended_action": soil_ctx.get("recommended_action"),
                "total_nitrogen_cg_per_kg": soil_ctx.get("total_nitrogen_cg_per_kg"),
                "total_nitrogen_unit": soil_ctx.get("total_nitrogen_unit"),
            },
            "market": {
                "observation_days": loc_ctx["market"].get("observation_days", 0),
                "status": loc_ctx["market"]["status"],
                "data_quality": loc_ctx["market"]["data_quality"],
                "geographic_resolution": loc_ctx["market"]["geographic_resolution"],
                "last_updated_at": loc_ctx["market"]["last_updated_at"],
            },
            "recent_plot_quotes": recent_plot_quotes(db, eff_state, eff_district)
            if selected is not None and not alt_items and geo_status != "AMBIGUOUS" else {},
            "district_yield_history": evidence["district_yield_history"],
            "state_cost_history": evidence["state_cost_history"],
            "district_cropping_intensity": evidence["district_cropping_intensity"],
            "telemetry": telemetry,
            "missing_evidence": missing,
            "blocking_missing_evidence": [],
            "agronomic_missing_evidence": agronomic_missing,
            "financial_missing_evidence": missing if not alt_items else [],
            "non_blocking_evidence": non_blocking_missing,
            "advisory_gaps": evidence.get("advisory_gaps", []),
            # Retain the legacy nested value while exposing a more specific
            # top-level status for newer clients.
            "recommendation_status": "EVIDENCE_INSUFFICIENT" if not alt_items else "VALIDATED_FORECAST",
            "fuel": evidence["fuel"],
            "production_records_available": loc_ctx["production_records_available"],
            "cultivation_cost_records_available": loc_ctx["cultivation_cost_records_available"],
        },
        original_crop_id=orig_id,
        original_crop_net_profit_inr=orig_net_profit,
        recommended_alternatives=alt_items,
        decision_plan=None,
        stale_warnings=extra_warnings,
        last_updated_at=last_updated,
        crop_advice_availability=_crop_advice_disclosures(
            db, state=eff_state, district=eff_district,
            requested=[request.original_crop] if request.original_crop else None,
        ),
    )
