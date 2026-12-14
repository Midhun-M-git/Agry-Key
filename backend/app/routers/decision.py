"""Authenticated farm decision planning router."""

from datetime import date, datetime, timezone
import logging
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.intelligence.constants import DataQuality
from app.intelligence.decision.catalog_adapter import KAU_ICAR_SUPPLEMENTAL_METADATA
from app.intelligence.decision.ranking_models import MCDAWeightConfig
from app.models.user import FarmerProfile
from app.routers.onboarding import get_authorized_farmer_profile
from app.schemas.decision import (
    AutoAlternativeCropItem,
    AutoDecisionRequest,
    AutoDecisionResponse,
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
from app.services.decision_orchestration_service import (
    _dedupe_preserve_order,
    apply_authoritative_farm_profile,
    decision_orchestration_service,
)
from app.services.farm_telemetry import collect_telemetry
from app.services.location_intelligence_service import resolve_location_agricultural_context

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/decision", tags=["Decision Planning"])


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
        if selected.latitude is not None and selected.longitude is not None:
            request = request.model_copy(
                update={"latitude": selected.latitude, "longitude": selected.longitude}
            )
    elif profile.plots:
        confirmed_plots = [p for p in profile.plots if getattr(p, "farmer_confirmed", False)]
        if confirmed_plots:
            selected = max(confirmed_plots, key=lambda p: float(getattr(p, "acreage", None) or 0.0))

    eff_lat = request.latitude
    if eff_lat is None and selected is not None and selected.latitude is not None:
        eff_lat = selected.latitude
    elif eff_lat is None:
        eff_lat = profile.latitude

    eff_lon = request.longitude
    if eff_lon is None and selected is not None and selected.longitude is not None:
        eff_lon = selected.longitude
    elif eff_lon is None:
        eff_lon = profile.longitude

    use_plot_geo_override = request.plot_id is not None and selected is not None
    loc_ctx = resolve_location_agricultural_context(
        db,
        latitude=eff_lat,
        longitude=eff_lon,
        state=request.state or profile.state,
        district=request.district or profile.district,
        sub_district=request.sub_district if use_plot_geo_override else (request.sub_district or profile.sub_district),
        village=request.village if use_plot_geo_override else (request.village or profile.village),
        geo_type=request.geo_type,
        location_source=request.location_source,
        farmer_profile=profile,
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
            location_context=resolved_loc,
            geo_resolution_status="AMBIGUOUS",
            geo_candidates=geo_candidates,
            data_collection_status={
                "weather": {"status": "DEFERRED_AMBIGUOUS_LOCATION"},
                "soil": {"status": "DEFERRED_AMBIGUOUS_LOCATION"},
                "market": {"status": "DEFERRED_AMBIGUOUS_LOCATION"},
            },
            recommended_alternatives=[],
            decision_plan=None,
            stale_warnings=[ambiguity_msg],
            last_updated_at=datetime.now(timezone.utc).isoformat(),
        )

    eff_state = resolved_loc.get("state") or profile.state
    eff_district = resolved_loc.get("district") or profile.district
    plots = [selected] if selected else list(profile.plots or [])
    total_plot_acres = sum(float(p.acreage) for p in plots if getattr(p, "acreage", None))
    eff_area = request.farm_area if request.farm_area is not None else (total_plot_acres if total_plot_acres > 0 else 1.0)
    eff_unit = request.area_unit if request.farm_area is not None else "acres"

    evidence = {key: loc_ctx.get(key) for key in (
        "weather", "market", "soil", "fuel", "production_records_available", "cultivation_cost_records_available"
    )}
    telemetry = await collect_telemetry(
        resolved_loc.get("latitude"),
        resolved_loc.get("longitude"),
        eff_state,
        eff_district,
        loc_ctx["fuel"] if loc_ctx["fuel"].get("status") == "AVAILABLE" else None,
    )
    evidence["telemetry"] = telemetry
    evidence["fuel"] = telemetry["fuel"] if telemetry.get("fuel") else loc_ctx["fuel"]

    # Hard block only when location itself cannot be resolved at district/state level.
    if not eff_state or not eff_district:
        evidence["missing_evidence"] = ["location"]
        return AutoDecisionResponse(
            location_context=resolved_loc,
            geo_resolution_status=geo_status,
            geo_candidates=geo_candidates,
            data_collection_status=evidence,
            active_plot_id=selected.id if selected else None,
            active_plot_name=selected.plot_name if selected else None,
            active_plot_crop_sowed=getattr(selected, "crop_sowed", None) if selected else None,
            active_plot_current_crop=getattr(selected, "current_crop", None) if selected else None,
            recommended_alternatives=[],
            decision_plan=None,
            stale_warnings=list(loc_ctx.get("stale_warnings", [])) + [
                "Cannot recommend crops until farm state and district are confirmed."
            ],
            last_updated_at=datetime.now(timezone.utc).isoformat(),
        )

    soil_ctx = loc_ctx["soil"]
    soil_input = None
    if soil_ctx.get("status") == "AVAILABLE":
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
    else:
        sg = telemetry.get("soilgrids") or {}
        if sg.get("ph_level") is not None or sg.get("organic_carbon_percent") is not None or sg.get("soil_texture"):
            soil_input = SoilObservationInput(
                soil_ph=sg.get("ph_level"),
                organic_carbon_pct=sg.get("organic_carbon_percent"),
                soil_type=sg.get("soil_texture"),
                source="ISRIC SoilGrids 0-5 cm (Live)",
                data_quality=DataQuality.ESTIMATED,
                evidence_type="ESTIMATED",
            )

    weather_ctx = loc_ctx["weather"]
    live_wx = telemetry.get("open_meteo") or {}
    live_rain = telemetry.get("nasa_power") or {}
    eff_temp = live_wx.get("temperature_c") if live_wx.get("temperature_c") is not None else weather_ctx.get("temperature_c")
    eff_rain = weather_ctx.get("rainfall_mm") if weather_ctx.get("rainfall_mm") is not None else live_rain.get("annual_rainfall_mm")
    climate_input = None
    if eff_temp is not None or eff_rain is not None or weather_ctx.get("humidity_pct") is not None:
        climate_input = ClimateObservationInput(
            temperature_c=eff_temp,
            rainfall_mm=eff_rain,
            humidity_pct=weather_ctx.get("humidity_pct"),
            source=(
                "Open-Meteo Live"
                if live_wx.get("temperature_c") is not None and weather_ctx.get("status") != "AVAILABLE"
                else (weather_ctx.get("source") or "Knowledge Base")
            ),
        )

    profit_weights = MCDAWeightConfig.normalized_from(
        {
            "expected_net_return": 0.45,
            "agro_climatic_suitability": 0.20,
            "water_suitability": 0.10,
            "market_opportunity": 0.10,
            "cultivation_cost_suitability": 0.05,
            "production_and_price_risk": 0.05,
            "market_accessibility": 0.05,
        },
        weights_version="mcda-weights-profit-driven-v1.0",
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
        season=request.season or telemetry.get("season"),
        soil_info=soil_input,
        climate=ClimatePlanInput(current_weather=climate_input) if climate_input is not None else None,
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
        preferences=DecisionPreferencesInput(
            risk_preference=request.risk_preference,
            mcda_weights=profit_weights,
            allow_validated_forecast=True,
            include_conditional_crops=True,
        ),
    )

    try:
        effective_req, profile_notes, persisted_provenance = apply_authoritative_farm_profile(
            plan_req,
            profile=SimpleNamespace(
                id=profile.id,
                plots=plots,
                state=eff_state,
                district=eff_district,
                sub_district=resolved_loc.get("sub_district"),
                village=resolved_loc.get("village"),
                latitude=eff_lat,
                longitude=eff_lon,
            ) if selected else profile,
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

    orig_id = None
    if request.original_crop:
        orig_prof = agricultural_data_service.get_crop_profile(request.original_crop)
        orig_id = orig_prof.crop_id if orig_prof else request.original_crop.strip().lower()

    # Build honest tiered recommendations from real agronomic + financial evidence.
    # Never fabricate profit numbers when market/cost data is incomplete; preserve
    # real observed/cached market projections with explicit provenance instead of
    # hiding all crops when live today-only feeds or ML harvest models are absent.
    primary_candidates = [
        (item, False)
        for item in plan_resp.ranking.primary_ranked_crops
        if item.feasibility_status.value != "INFEASIBLE"
    ]
    conditional_candidates = [
        (item, True)
        for item in plan_resp.ranking.conditional_ranked_crops
        if item.feasibility_status.value != "INFEASIBLE"
    ]
    ranked_pairs = primary_candidates if primary_candidates else conditional_candidates

    orig_net_profit = None
    for item, _ in ranked_pairs:
        if orig_id and item.crop_id == orig_id:
            orig_net_profit = item.financial_summary.expected_net_return_inr
            break

    mandis = loc_ctx["market"].get("mandis") or []
    market_avail = f"{len(mandis)} mandis ({', '.join(mandis[:2])})" if mandis else "No local mandi records cached"
    market_obs_date = loc_ctx["market"].get("last_observation")
    has_live_market = bool(telemetry.get("agmarknet"))

    alt_items_with_sort: list[tuple[tuple, AutoAlternativeCropItem]] = []
    budget_excluded_unknown: list[str] = []
    for item, is_cond in ranked_pairs:
        fin = item.financial_summary
        yield_rng = item.risk_assessment.yield_range_t_ha or {}
        exp_yield = yield_rng.get("expected") or yield_rng.get("mid")
        net_p = fin.expected_net_return_inr
        inv_req = fin.cultivation_investment_inr
        if request.budget_inr is not None:
            if inv_req is None:
                budget_excluded_unknown.append(item.crop_name)
                continue
            if inv_req > request.budget_inr:
                continue
        diff = (
            round(net_p - orig_net_profit, 2)
            if (net_p is not None and orig_net_profit is not None)
            else None
        )
        is_validated_fc = (
            fin.forecast_status == "VALIDATED_FORECAST"
            and bool(fin.forecast_model_version)
        )
        if (
            is_validated_fc
            and fin.financial_status == "complete"
            and fin.cost_coverage_status == "COMPLETE_COSTS"
            and fin.yield_model_status == "ML_VALIDATED"
        ):
            rec_tier = "VALIDATED_FORECAST"
        elif net_p is not None or fin.expected_price_inr_per_tonne is not None or fin.total_costs_inr is not None:
            rec_tier = "EVIDENCE_BACKED_ESTIMATE"
        else:
            rec_tier = "AGRONOMIC_SUITABILITY_ONLY"

        if is_validated_fc:
            price_src_type = "VALIDATED_FORECAST"
        elif fin.forecast_status == "FARMER_PROVIDED":
            price_src_type = "FARMER_PROVIDED"
        elif fin.expected_price_inr_per_tonne is not None:
            price_src_type = "LIVE_MANDI" if has_live_market else "CACHED_MANDI"
        else:
            price_src_type = "UNAVAILABLE"

        item_missing = _dedupe_preserve_order(
            list(item.missing_inputs)
            + [lim for lim in (fin.forecast_limitations or []) if "unavailable" in lim.lower()]
        )

        alt_obj = AutoAlternativeCropItem(
            crop_id=item.crop_id,
            crop_name=item.crop_name,
            suitability_status=item.feasibility_status.value,
            recommendation_tier=rec_tier,
            expected_yield_t_ha=exp_yield,
            expected_price_inr_per_tonne=fin.expected_price_inr_per_tonne,
            total_cultivation_cost_inr=fin.total_costs_inr,
            expected_net_profit_inr=net_p,
            profit_difference_vs_original_inr=diff,
            investment_requirement_inr=inv_req,
            crop_duration_days=KAU_ICAR_SUPPLEMENTAL_METADATA.get(item.crop_id, {}).get("duration_days_typical"),
            forecast_verified=is_validated_fc,
            forecast_model=fin.forecast_model_version,
            price_source_type=price_src_type,
            price_observation_date=market_obs_date,
            cost_coverage_status=fin.cost_coverage_status,
            financial_status=fin.financial_status,
            missing_evidence=item_missing[:5],
            is_conditional=is_cond,
            conservative_return_inr=fin.conservative_return_inr,
            market_availability=market_avail,
            main_risks=list(item.risks)[:3],
            confidence_level=item.evidence_quality,
            data_quality=loc_ctx["market"].get("data_quality") or "UNAVAILABLE",
            explanation=item.rank_explanation,
        )
        risk_safety = item.risk_assessment.risk_safety_score or 0.0
        sort_key = (
            0 if is_cond else 1,
            1 if rec_tier == "VALIDATED_FORECAST" else 0,
            net_p is not None,
            round(net_p, -1) if net_p is not None else float("-inf"),
            risk_safety,
            net_p if net_p is not None else float("-inf"),
            item.total_score if item.total_score is not None else item.observed_weighted_sum,
        )
        alt_items_with_sort.append((sort_key, alt_obj))

    alt_items_with_sort.sort(key=lambda pair: pair[0], reverse=True)
    alt_items = [pair[1] for pair in alt_items_with_sort]

    last_updated_candidates = [
        loc_ctx["weather"].get("last_updated_at"),
        loc_ctx["market"].get("last_updated_at"),
    ]
    last_updated = max((t for t in last_updated_candidates if t), default=datetime.now(timezone.utc).isoformat())

    extra_warnings = list(loc_ctx["stale_warnings"])
    if budget_excluded_unknown:
        extra_warnings.append(
            "Excluded from budget-qualified recommendations due to unknown investment requirement: "
            + ", ".join(budget_excluded_unknown)
            + "."
        )

    return AutoDecisionResponse(
        location_context=resolved_loc,
        geo_resolution_status=geo_status,
        geo_candidates=geo_candidates,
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
            "telemetry": telemetry,
            "missing_evidence": telemetry["missing"],
            "advisory_gaps": evidence.get("advisory_gaps", []),
            "recommendation_status": (
                "EVIDENCE_INSUFFICIENT"
                if not alt_items
                else (
                    "VALIDATED_FORECAST"
                    if any(a.recommendation_tier == "VALIDATED_FORECAST" for a in alt_items)
                    else "EVIDENCE_BACKED_ESTIMATE"
                )
            ),
            "fuel": evidence["fuel"],
            "production_records_available": loc_ctx["production_records_available"],
            "cultivation_cost_records_available": loc_ctx["cultivation_cost_records_available"],
        },
        original_crop_id=orig_id,
        original_crop_net_profit_inr=orig_net_profit,
        active_plot_id=selected.id if selected else None,
        active_plot_name=selected.plot_name if selected else None,
        active_plot_crop_sowed=getattr(selected, "crop_sowed", None) if selected else None,
        active_plot_current_crop=getattr(selected, "current_crop", None) if selected else None,
        recommended_alternatives=alt_items,
        decision_plan=plan_resp,
        stale_warnings=extra_warnings,
        last_updated_at=last_updated,
    )
