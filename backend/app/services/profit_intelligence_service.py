"""Profit Intelligence orchestration service.

Bridges the authenticated farmer's farm context to the existing Phase 3-5
engines (environmental context -> crop suitability -> yield -> cultivation
cost -> market price/forecast -> financial comparison) and persists immutable
prediction snapshots plus farmer-recorded outcomes.

Design rules honoured here:
- Never fabricates prices, yields, costs, or profit figures; missing evidence
  stays missing and incomplete projections are never ranked as winners.
- Farmer/plot ownership is enforced by the router before this service runs.
- Regional supply statistics expose only aggregates above a minimum distinct
  farmer threshold; individual intentions are never returned.
"""

import json
import logging
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.intelligence.decision.units import UnitConversionError, price_to_inr_per_tonne
from app.models.farm import AgriculturalPlot
from app.models.profit import (
    FarmerCropOutcome,
    ProfitPrediction,
    RegionalCropIntention,
)
from app.schemas.profit_intelligence import CropOutcomeActuals
from app.services.agricultural_data_service import agricultural_data_service
from app.services.financial_decision_service import (
    financial_decision_service,
    is_reliable_financial_projection,
)

logger = logging.getLogger(__name__)

# Minimum distinct farmers before regional intention aggregates are disclosed.
MIN_DISTINCT_FARMERS_FOR_REGIONAL_STATS = 5

MODEL_NOTE = (
    "Orchestrates crop_suitability_service + yield_estimation_service + "
    "cultivation_cost_service + financial_decision_service + "
    "price_forecaster_service (validated models only when allow_validated_forecast)."
)


def _r2(v: Any) -> Optional[float]:
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


def _scenario_profit(result: Dict[str, Any], key: str) -> Optional[float]:
    scenarios = result.get("scenarios") or {}
    item = scenarios.get(key) or {}
    return _r2(item.get("net_profit_inr"))


def _budget_status(total_costs: Optional[float], budget: Optional[float]) -> str:
    if budget is None:
        return "BUDGET_NOT_PROVIDED"
    if total_costs is None:
        return "COSTS_INCOMPLETE"
    return "WITHIN_BUDGET" if total_costs <= budget else "EXCEEDS_BUDGET"


class ProfitIntelligenceService:
    """Farm-scoped profit prediction, persistence, outcomes and regional supply."""

    # ------------------------------------------------------------------ predict

    def predict(
        self,
        db: Session,
        *,
        farmer_profile_id: int,
        plot: Optional[AgriculturalPlot],
        state: Optional[str],
        district: Optional[str],
        taluk: Optional[str] = None,
        village: Optional[str] = None,
        block: Optional[str] = None,
        panchayat: Optional[str] = None,
        geo_id: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        coordinate_source: Optional[str] = None,
        farm_area: Optional[float] = None,
        area_unit: str = "acres",
        season: Optional[str] = None,
        crops: Optional[List[str]] = None,
        excluded_crops: Optional[List[str]] = None,
        planting_date: Optional[date] = None,
        budget_inr: Optional[float] = None,
        risk_tolerance: Optional[str] = None,
        preferred_market: Optional[str] = None,
        mandi_distance_km: Optional[float] = None,
        farmer_costs_by_crop: Optional[Dict[str, List[Dict[str, Any]]]] = None,
        farmer_prices_by_crop: Optional[Dict[str, Dict[str, Any]]] = None,
        selling_costs_by_crop: Optional[Dict[str, float]] = None,
        marketable_yield_pct: Optional[float] = None,
        additional_selling_cost_inr: float = 0.0,
        allow_scale_of_finance_estimates: bool = False,
        allow_validated_forecast: bool = False,
        use_regional_soil_estimate: bool = True,
        share_regional_intention: bool = False,
        intended_crop: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Run the full profit pipeline for the farmer and persist the snapshot."""

        # 1. Resolve farm environmental context once (soil SHC -> survey ->
        #    SoilGrids, weather normals) so financial services consume verified
        #    evidence instead of re-deriving it per crop.
        ctx = agricultural_data_service.resolve_environmental_context(
            db=db,
            farmer_profile_id=farmer_profile_id,
            plot_id=plot.id if plot is not None else None,
            state=state,
            district=district,
            taluk=taluk,
            block=block,
            panchayat=panchayat,
            village=village,
            geo_id=geo_id,
            latitude=latitude,
            longitude=longitude,
            coordinate_source=coordinate_source,
            season=season,
            irrigation_available=None,
            water_source=None,
            rainfall_mm=None,
            temperature_c=None,
            humidity_pct=None,
            use_regional_soil_estimate=use_regional_soil_estimate,
            allow_remote_soilgrids=False,
        )

        # 2. Plot area takes precedence when the farmer selected a plot and did
        #    not override the area explicitly.
        eff_area = farm_area
        eff_unit = area_unit
        if eff_area is None and plot is not None and getattr(plot, "acreage", None) is not None:
            eff_area = float(plot.acreage)
            eff_unit = "acres"
        if eff_area is None or eff_area <= 0:
            raise ValueError(
                "A positive farm_area is required; the selected plot has no usable acreage."
            )

        # 3. Crop universe: explicit list minus exclusions.
        all_profiles = agricultural_data_service.list_supported_crops()
        if crops:
            target = [c for c in crops]
        else:
            target = [p.crop_name for p in all_profiles]
        excluded = {c.strip().lower() for c in (excluded_crops or [])}
        # De-duplicate case-insensitively while preserving request order so a
        # repeated crop name cannot produce duplicate ranked rows.
        seen_crops = set()
        deduped = []
        for c in target:
            key = c.strip().lower()
            if key and key not in seen_crops and key not in excluded:
                seen_crops.add(key)
                deduped.append(c.strip())
        target = deduped
        if not target:
            raise ValueError("No candidate crops remain after applying exclusions.")

        # 4. Delegate the financial comparison to the existing engine.
        #    Soil/weather provenance resolved once above is forwarded so each
        #    crop's internal re-resolution preserves field-level evidence
        #    labels (SHC lab, regional survey, SoilGrids, weather observations)
        #    instead of degrading everything to FARMER_PROVIDED.
        soil_res = ctx.get("soil_resolution") or {}
        area_unit_norm = eff_unit.strip().lower()
        is_hectares = area_unit_norm in ("hectares", "hectare", "ha")
        comparison = financial_decision_service.compare_crops(
            crops=target,
            state=ctx.get("state") or state,
            district=ctx.get("district") or district,
            taluk=ctx.get("taluk") or taluk,
            area_acres=None if is_hectares else eff_area,
            area_ha=eff_area if is_hectares else None,
            season=ctx.get("season") or season,
            soil_type=ctx.get("soil_type"),
            soil_ph=ctx.get("soil_ph"),
            nitrogen_kg_ha=ctx.get("nitrogen_kg_ha"),
            phosphorus_kg_ha=ctx.get("phosphorus_kg_ha"),
            potassium_kg_ha=ctx.get("potassium_kg_ha"),
            organic_carbon_pct=ctx.get("organic_carbon_pct"),
            drainage=ctx.get("drainage"),
            irrigation_available=ctx.get("irrigation_available"),
            water_source=ctx.get("water_source"),
            rainfall_mm=ctx.get("rainfall_mm"),
            temperature_c=ctx.get("temperature_c"),
            humidity_pct=ctx.get("humidity_pct"),
            use_regional_soil_estimate=use_regional_soil_estimate,
            soil_data_quality=soil_res.get("data_quality"),
            soil_source_label=soil_res.get("source"),
            soil_evidence_type=soil_res.get("evidence_type"),
            soil_observation_date=soil_res.get("measurement_or_publication_date"),
            soil_retrieved_at=soil_res.get("retrieved_at"),
            soil_geographic_scope=(
                (soil_res.get("geographic_coverage") or {}).get("scope")
            ),
            soil_confidence=soil_res.get("confidence"),
            soil_limitations=soil_res.get("limitations"),
            field_provenance=ctx.get("provenance"),
            farmer_costs_by_crop=farmer_costs_by_crop,
            farmer_prices_by_crop=farmer_prices_by_crop,
            allow_scale_of_finance_estimates=allow_scale_of_finance_estimates,
            preferred_market=preferred_market,
            mandi_distance_km=mandi_distance_km,
            marketable_yield_pct=marketable_yield_pct,
            additional_selling_cost_inr=additional_selling_cost_inr,
            additional_selling_costs_by_crop=selling_costs_by_crop,
            allow_validated_forecast=allow_validated_forecast,
            db=db,
        )

        # 5. Enrich each crop with budget feasibility, then derive transparent
        #    recommendation categories. Incomplete projections are never
        #    presented as reliable winners.
        complete = list(comparison.get("ranked_crops") or [])
        incomplete = list(comparison.get("incomplete_or_excluded_crops") or [])
        for item in complete + incomplete:
            item["budget_feasibility"] = _budget_status(
                _r2(item.get("total_costs_inr")), budget_inr
            )

        recommendations = self._build_recommendations(
            complete, incomplete, budget_inr=budget_inr, risk_tolerance=risk_tolerance
        )

        soil_resolution = ctx.get("soil_resolution")
        payload = {
            "status": "COMPLETED",
            "prediction_context": {
                "state": comparison.get("state"),
                "district": comparison.get("district"),
                "farm_area": comparison.get("farm_area"),
                "season": comparison.get("season"),
                "plot_id": plot.id if plot is not None else None,
                "budget_inr": budget_inr,
                "risk_tolerance": risk_tolerance,
                "soil_resolution": soil_resolution,
            },
            "comparison": comparison,
            "recommendations": recommendations,
            "model_note": MODEL_NOTE,
            "disclaimer": comparison.get(
                "disclaimer",
                "Scenario-based decision support only — not a guaranteed profit.",
            ),
        }

        # 6. Persist immutable snapshot.
        request_snapshot = {
            "state": state,
            "district": district,
            "taluk": taluk,
            "village": village,
            "block": block,
            "panchayat": panchayat,
            "geo_id": geo_id,
            "latitude": latitude,
            "longitude": longitude,
            "coordinate_source": coordinate_source,
            "farm_area": eff_area,
            "area_unit": eff_unit,
            "season": season,
            "crops": target,
            "excluded_crops": sorted(excluded),
            "planting_date": planting_date.isoformat() if planting_date else None,
            "budget_inr": budget_inr,
            "risk_tolerance": risk_tolerance,
            "preferred_market": preferred_market,
            "mandi_distance_km": mandi_distance_km,
            "marketable_yield_pct": marketable_yield_pct,
            "additional_selling_cost_inr": additional_selling_cost_inr,
            "allow_scale_of_finance_estimates": allow_scale_of_finance_estimates,
            "allow_validated_forecast": allow_validated_forecast,
            "use_regional_soil_estimate": use_regional_soil_estimate,
            "share_regional_intention": share_regional_intention,
            "intended_crop": intended_crop,
        }
        recommended = (comparison.get("recommended_option") or {}).get("crop_name")
        # Record which forecast model versions actually contributed so the
        # immutable snapshot stays interpretable after model updates.
        observed_models = sorted(
            {
                (item.get("market_price") or {}).get("model_version")
                for item in complete + incomplete
                if (item.get("market_price") or {}).get("model_version")
            }
        )
        note = MODEL_NOTE
        if observed_models:
            note += f"; forecast_model_versions={','.join(observed_models)}"
        prediction = ProfitPrediction(
            farmer_profile_id=farmer_profile_id,
            plot_id=plot.id if plot is not None else None,
            planting_date=planting_date,
            season=season or ctx.get("season"),
            area_value=float(eff_area),
            area_unit=eff_unit,
            budget_inr=budget_inr,
            risk_tolerance=risk_tolerance,
            request_snapshot_json=json.dumps(request_snapshot, default=str),
            results_json=json.dumps(payload, default=str),
            recommended_crop_name=recommended,
            status="COMPLETED",
            model_note=note,
        )
        db.add(prediction)

        # 7. Optional privacy-aware regional intention declaration.
        intention_id = None
        if share_regional_intention and intended_crop:
            intention_id = self._upsert_intention(
                db,
                farmer_profile_id=farmer_profile_id,
                plot_id=plot.id if plot is not None else None,
                crop_name=intended_crop,
                state=ctx.get("state") or state,
                district=ctx.get("district") or district,
                season=season or ctx.get("season") or "",
                area_ha=(
                    float(eff_area) / 2.471053814671653
                    if not is_hectares
                    else float(eff_area)
                ),
            )

        db.commit()
        db.refresh(prediction)

        return {
            "prediction_id": prediction.id,
            "created_at": prediction.created_at.isoformat() if prediction.created_at else None,
            **payload,
            "regional_intention_id": intention_id,
        }

    # ------------------------------------------------------- recommendations

    @staticmethod
    def _build_recommendations(
        complete: List[Dict[str, Any]],
        incomplete: List[Dict[str, Any]],
        *,
        budget_inr: Optional[float],
        risk_tolerance: Optional[str],
    ) -> Dict[str, Any]:
        """Derive transparent recommendation categories from ranked results.

        Only projections passing ``is_reliable_financial_projection`` (complete
        status + COMPLETE_COSTS coverage + HIGH/MEDIUM confidence) may back a
        recommendation category. Complete-but-partial-cost projections stay
        visible under ``partial_estimates`` with an explicit caveat — they are
        directional estimates, never reliable winners.
        """

        reliable = [i for i in complete if is_reliable_financial_projection(i)]
        partial = [i for i in complete if not is_reliable_financial_projection(i)]

        def _entry(item: Dict[str, Any]) -> Dict[str, Any]:
            return {
                "crop_name": item.get("crop_name"),
                "crop_id": item.get("crop_id"),
                "financial_rank": item.get("financial_rank"),
                "expected_net_profit_inr": item.get("expected_net_profit_inr"),
                "roi_percentage": item.get("roi_percentage"),
                "confidence_level": item.get("confidence_level"),
                "cost_basis": item.get("cost_basis", "A2"),
                "completeness_status": item.get("completeness_status"),
                "cost_coverage_status": item.get("cost_coverage_status"),
                "budget_feasibility": item.get("budget_feasibility"),
            }

        rec: Dict[str, Any] = {}
        pool = reliable
        if pool:
            rec["best_expected_profit"] = _entry(pool[0])

            # Risk-adjusted: LOW tolerance ranks by conservative (pessimistic)
            # scenario profit; HIGH by expected profit; default blends both.
            def _risk_key(item: Dict[str, Any]):
                cons = _scenario_profit(item, "conservative")
                exp = _scenario_profit(item, "expected")
                if risk_tolerance == "LOW":
                    return cons if cons is not None else (item.get("expected_net_profit_inr") or 0)
                if risk_tolerance == "HIGH":
                    return exp if exp is not None else (item.get("expected_net_profit_inr") or 0)
                if cons is None or exp is None:
                    return item.get("expected_net_profit_inr") or 0
                return (cons + exp) / 2.0

            best_risk = max(
                pool,
                key=lambda i: (_risk_key(i), i.get("expected_net_profit_inr") or 0),
            )
            rec["best_risk_adjusted"] = _entry(best_risk)

            investable = [
                i for i in pool
                if i.get("cultivation_investment_inr") is not None
            ]
            if investable:
                rec["lowest_investment"] = _entry(
                    min(investable, key=lambda i: i["cultivation_investment_inr"])
                )

            profitable = [i for i in pool if (i.get("expected_net_profit_inr") or 0) > 0]
            if profitable:
                # Climate risk proxy: fewer documented risk factors first,
                # then higher profit. Clearly heuristic, not a weather model.
                rec["lowest_climate_risk"] = _entry(
                    min(
                        profitable,
                        key=lambda i: (
                            len(i.get("risk_factors") or []),
                            -(i.get("expected_net_profit_inr") or 0),
                        ),
                    )
                )

            if budget_inr is not None:
                feasible = [
                    i for i in pool
                    if i.get("budget_feasibility") == "WITHIN_BUDGET"
                ]
                rec["budget_compatible"] = (
                    _entry(max(feasible, key=lambda i: i.get("expected_net_profit_inr") or 0))
                    if feasible
                    else None
                )
                if not feasible:
                    rec["budget_note"] = (
                        "No reliable projection fits the stated budget; "
                        "funding gap must be resolved before committing capital."
                    )

            with_upside = [
                i for i in pool
                if _scenario_profit(i, "optimistic") is not None
            ]
            if with_upside:
                rec["high_upside"] = _entry(
                    max(with_upside, key=lambda i: _scenario_profit(i, "optimistic"))
                )
        else:
            rec["note"] = (
                "No crop produced a reliable projection (complete evidence, "
                "all cost categories accounted for, HIGH/MEDIUM confidence); "
                "no definitive profit winner can be declared. Partial "
                "estimates are listed separately and are directional only."
            )

        # Complete-but-unreliable projections stay visible, clearly labeled.
        rec["partial_estimates"] = [
            {
                **_entry(i),
                "caveat": (
                    f"Directional estimate only: cost coverage "
                    f"{i.get('cost_coverage_status', 'UNKNOWN')} and "
                    f"{i.get('confidence_level', 'UNKNOWN')} confidence — "
                    "profit excludes unverified cost categories."
                ),
                "unknown_cost_categories": (
                    (i.get("cost_coverage") or {}).get("unknown_categories") or []
                ),
            }
            for i in partial
        ]

        rec["not_recommended"] = [
            {
                "crop_name": i.get("crop_name"),
                "crop_id": i.get("crop_id"),
                "status": i.get("status"),
                "reason": (
                    "Incomplete evidence: " + ", ".join((i.get("missing_information") or [])[:3])
                    if i.get("status") != "complete"
                    else (
                        "Projected net loss under baseline scenario."
                        if (i.get("expected_net_profit_inr") or 0) <= 0
                        else "Not selected by any recommendation category."
                    )
                ),
            }
            for i in incomplete
        ] + [
            {
                "crop_name": i.get("crop_name"),
                "crop_id": i.get("crop_id"),
                "status": i.get("status"),
                "reason": "Projected net loss under baseline scenario.",
            }
            for i in complete
            if (i.get("expected_net_profit_inr") or 0) <= 0
        ]
        return rec

    # ------------------------------------------------------------- persistence

    def get_prediction(self, db: Session, *, prediction_id: int, farmer_profile_id: int) -> Optional[ProfitPrediction]:
        return (
            db.query(ProfitPrediction)
            .filter(
                ProfitPrediction.id == prediction_id,
                ProfitPrediction.farmer_profile_id == farmer_profile_id,
            )
            .first()
        )

    def list_history(
        self,
        db: Session,
        *,
        farmer_profile_id: int,
        limit: int = 20,
        offset: int = 0,
    ) -> Dict[str, Any]:
        limit = max(1, min(int(limit), 100))
        offset = max(0, int(offset))
        q = db.query(ProfitPrediction).filter(
            ProfitPrediction.farmer_profile_id == farmer_profile_id
        )
        total = q.count()
        rows = (
            q.order_by(ProfitPrediction.created_at.desc(), ProfitPrediction.id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "predictions": [
                {
                    "id": p.id,
                    "plot_id": p.plot_id,
                    "planting_date": p.planting_date.isoformat() if p.planting_date else None,
                    "season": p.season,
                    "area_value": p.area_value,
                    "area_unit": p.area_unit,
                    "budget_inr": _r2(p.budget_inr),
                    "recommended_crop_name": p.recommended_crop_name,
                    "status": p.status,
                    "created_at": p.created_at.isoformat() if p.created_at else None,
                }
                for p in rows
            ],
        }

    def _prediction_payload(self, prediction: ProfitPrediction) -> Dict[str, Any]:
        try:
            results = json.loads(prediction.results_json)
        except (TypeError, ValueError):
            results = {}
        try:
            request_snapshot = json.loads(prediction.request_snapshot_json)
        except (TypeError, ValueError):
            request_snapshot = {}
        return {
            "id": prediction.id,
            "request_snapshot": request_snapshot,
            "farmer_profile_id": prediction.farmer_profile_id,
            "plot_id": prediction.plot_id,
            "planting_date": prediction.planting_date.isoformat() if prediction.planting_date else None,
            "season": prediction.season,
            "area_value": prediction.area_value,
            "area_unit": prediction.area_unit,
            "budget_inr": _r2(prediction.budget_inr),
            "risk_tolerance": prediction.risk_tolerance,
            "recommended_crop_name": prediction.recommended_crop_name,
            "status": prediction.status,
            "model_note": prediction.model_note,
            "created_at": prediction.created_at.isoformat() if prediction.created_at else None,
            "results": results,
        }

    def get_prediction_detail(self, db: Session, *, prediction: ProfitPrediction) -> Dict[str, Any]:
        return self._prediction_payload(prediction)

    # ---------------------------------------------------------------- outcomes

    def record_outcome(
        self,
        db: Session,
        *,
        farmer_profile_id: int,
        prediction_id: Optional[int],
        crop_name: str,
        plot_id: Optional[int],
        actuals: Dict[str, Any],
        typed_actuals: Optional[CropOutcomeActuals] = None,
    ) -> FarmerCropOutcome:
        """Persist a farmer-reported outcome with canonical typed interpretation and plausibility checks.

        IMPORTANT: Capture-only telemetry. Does NOT modify MCDA weights or forecast parameters;
        model calibration is a separate, human-reviewed step.
        """
        if prediction_id is not None:
            pred = self.get_prediction(
                db, prediction_id=prediction_id, farmer_profile_id=farmer_profile_id
            )
            if pred is None:
                raise ValueError("Prediction not found for this farmer.")

        notes: List[str] = []
        anomalies: List[str] = []
        raw_actuals = {k: v for k, v in (actuals or {}).items() if k != "_typed_actuals"}

        if typed_actuals is not None:
            resolved_typed = typed_actuals
        else:
            resolved_typed, parse_notes = CropOutcomeActuals.from_raw_actuals(raw_actuals)
            notes.extend(parse_notes)

        for key in (
            "yield_kg",
            "marketable_kg",
            "revenue_inr",
            "total_cost_inr",
            "net_profit_inr",
            "actual_cost_inr",
            "actual_yield_t_ha",
            "actual_realised_price_inr_per_tonne",
        ):
            val = raw_actuals.get(key)
            if val is not None:
                try:
                    if float(val) < 0:
                        anomalies.append(f"{key} cannot be negative")
                except (TypeError, ValueError):
                    pass

        area_ha = raw_actuals.get("area_ha")
        yld = raw_actuals.get("yield_kg")
        if area_ha and yld is not None:
            try:
                per_ha = float(yld) / float(area_ha)
                if per_ha > 100_000:  # >100 t/ha is agronomically implausible
                    anomalies.append(f"Reported yield {per_ha:,.0f} kg/ha exceeds plausible bounds")
            except (TypeError, ValueError, ZeroDivisionError):
                pass
        if (
            resolved_typed.actual_yield_t_ha.is_available
            and resolved_typed.actual_yield_t_ha.value is not None
            and float(resolved_typed.actual_yield_t_ha.value) > 100.0
        ):
            anomalies.append(
                f"Reported actual_yield_t_ha ({resolved_typed.actual_yield_t_ha.value} t/ha) exceeds plausible bounds"
            )
        if anomalies:
            notes.extend(anomalies)

        # Canonicalize to the supported crop profile when possible so
        # predicted-vs-actual matching is not defeated by free-text variants.
        profile = agricultural_data_service.get_crop_profile(crop_name)
        canonical_crop = profile.crop_name if profile else crop_name.strip()

        stored_payload = {
            **raw_actuals,
            "_typed_actuals": resolved_typed.model_dump(mode="json"),
        }
        outcome = FarmerCropOutcome(
            prediction_id=prediction_id,
            farmer_profile_id=farmer_profile_id,
            crop_name=canonical_crop,
            plot_id=plot_id,
            actuals_json=json.dumps(stored_payload, default=str),
            validation_status="ANOMALY" if anomalies else "SUBMITTED",
            validation_notes="; ".join(notes) if notes else None,
        )
        db.add(outcome)
        db.commit()
        db.refresh(outcome)
        return outcome

    def get_outcome(
        self, db: Session, *, outcome_id: int, farmer_profile_id: int
    ) -> Optional[FarmerCropOutcome]:
        return (
            db.query(FarmerCropOutcome)
            .filter(
                FarmerCropOutcome.id == outcome_id,
                FarmerCropOutcome.farmer_profile_id == farmer_profile_id,
            )
            .first()
        )

    @staticmethod
    def _extract_outcome_payloads(
        oc: FarmerCropOutcome,
    ) -> tuple[Dict[str, Any], Optional[Dict[str, Any]], Optional[CropOutcomeActuals]]:
        try:
            raw_loaded = json.loads(oc.actuals_json)
        except (TypeError, ValueError):
            raw_loaded = {}
        if not isinstance(raw_loaded, dict):
            raw_loaded = {}
        typed_dict = raw_loaded.get("_typed_actuals")
        clean_actuals = {k: v for k, v in raw_loaded.items() if k != "_typed_actuals"}
        typed_obj: Optional[CropOutcomeActuals] = None
        if isinstance(typed_dict, dict):
            try:
                typed_obj = CropOutcomeActuals.model_validate(typed_dict)
            except Exception:
                typed_obj = None
        if typed_obj is None:
            typed_obj, _ = CropOutcomeActuals.from_raw_actuals(clean_actuals)
            typed_dict = typed_obj.model_dump(mode="json")
        return clean_actuals, typed_dict, typed_obj

    @staticmethod
    def _compute_metric_errors(
        pred: Dict[str, Any],
        typed_obj: Optional[CropOutcomeActuals],
        raw_actuals: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Computes numeric predicted-vs-actual errors without fabricating missing values."""
        # Yield error (t/ha)
        pred_yield = pred.get("expected_yield_t_ha")
        act_yield = (
            typed_obj.actual_yield_t_ha.value
            if typed_obj is not None and typed_obj.actual_yield_t_ha.is_available
            else raw_actuals.get("yield_t_ha")
        )
        if pred_yield is not None and act_yield is not None:
            py = float(pred_yield)
            ay = float(act_yield)
            yield_err = {
                "status": "available",
                "unit": "t/ha",
                "predicted": round(py, 4),
                "actual": round(ay, 4),
                "absolute_error": round(ay - py, 4),
                "percentage_error_pct": round(((ay - py) / py) * 100.0, 2) if py != 0 else None,
            }
        else:
            yield_err = {
                "status": "unavailable",
                "unit": "t/ha",
                "reason": "Missing predicted expected_yield_t_ha or actual_yield_t_ha.",
            }

        # Realised price error (INR/tonne)
        pred_price_inr_t: Optional[float] = None
        mp = pred.get("market_price")
        if isinstance(mp, dict) and mp.get("expected_price") is not None:
            p_unit = mp.get("price_unit") or pred.get("production_unit") or "quintal"
            try:
                pred_price_inr_t = price_to_inr_per_tonne(float(mp["expected_price"]), str(p_unit))
            except (TypeError, ValueError, UnitConversionError):
                pred_price_inr_t = None
        act_price = (
            typed_obj.actual_realised_price_inr_per_tonne.value
            if typed_obj is not None and typed_obj.actual_realised_price_inr_per_tonne.is_available
            else None
        )
        if pred_price_inr_t is not None and act_price is not None:
            ap = float(act_price)
            price_err = {
                "status": "available",
                "unit": "INR/t",
                "predicted": round(pred_price_inr_t, 2),
                "actual": round(ap, 2),
                "absolute_error": round(ap - pred_price_inr_t, 2),
                "percentage_error_pct": round(((ap - pred_price_inr_t) / pred_price_inr_t) * 100.0, 2)
                if pred_price_inr_t != 0
                else None,
            }
        else:
            price_err = {
                "status": "unavailable",
                "unit": "INR/t",
                "reason": "Missing predicted market price or actual_realised_price_inr_per_tonne.",
            }

        # Cost variance (INR)
        pred_cost = pred.get("total_costs_inr")
        act_cost = (
            typed_obj.actual_cost_inr.value
            if typed_obj is not None and typed_obj.actual_cost_inr.is_available
            else raw_actuals.get("total_cost_inr")
        )
        if pred_cost is not None and act_cost is not None:
            pc = float(pred_cost)
            ac = float(act_cost)
            cost_var = {
                "status": "available",
                "unit": "INR",
                "predicted": round(pc, 2),
                "actual": round(ac, 2),
                "variance_inr": round(ac - pc, 2),
                "percentage_variance_pct": round(((ac - pc) / pc) * 100.0, 2) if pc != 0 else None,
            }
        else:
            cost_var = {
                "status": "unavailable",
                "unit": "INR",
                "reason": "Missing predicted total_costs_inr or actual_cost_inr.",
            }

        return {
            "yield_error": yield_err,
            "price_error": price_err,
            "cost_variance": cost_var,
        }

    def compare_outcome_to_prediction(
        self, db: Session, *, outcome: FarmerCropOutcome
    ) -> Dict[str, Any]:
        """Returns predicted-vs-actual numeric errors for a single outcome, or explicit 'unavailable' status."""
        clean_actuals, typed_dict, typed_obj = self._extract_outcome_payloads(outcome)
        if outcome.prediction_id is None:
            return {
                "status": "unavailable",
                "outcome_id": outcome.id,
                "prediction_id": None,
                "crop_name": outcome.crop_name,
                "reason": "Outcome is unlinked (prediction_id is None); predicted-vs-actual comparison is unavailable.",
                "yield_error": None,
                "price_error": None,
                "cost_variance": None,
                "typed_actuals": typed_dict,
                "calibration_policy_note": "Capture-only telemetry; calibration is a separate human-reviewed step.",
            }

        prediction = self.get_prediction(
            db, prediction_id=outcome.prediction_id, farmer_profile_id=outcome.farmer_profile_id
        )
        if prediction is None:
            return {
                "status": "unavailable",
                "outcome_id": outcome.id,
                "prediction_id": outcome.prediction_id,
                "crop_name": outcome.crop_name,
                "reason": "Linked prediction snapshot could not be resolved.",
                "yield_error": None,
                "price_error": None,
                "cost_variance": None,
                "typed_actuals": typed_dict,
            }

        try:
            results = json.loads(prediction.results_json)
        except (TypeError, ValueError):
            results = {}

        predicted_by_crop: Dict[str, Dict[str, Any]] = {}
        for c in (results.get("comparison", {}).get("ranked_crops") or []) + (
            results.get("comparison", {}).get("incomplete_or_excluded_crops") or []
        ):
            for key in {
                (c.get("crop_name") or "").strip().lower(),
                (c.get("crop_id") or "").strip().lower(),
            }:
                if key:
                    predicted_by_crop[key] = c

        pred = predicted_by_crop.get(outcome.crop_name.strip().lower(), {})
        if not pred:
            oc_profile = agricultural_data_service.get_crop_profile(outcome.crop_name)
            if oc_profile is not None:
                pred = predicted_by_crop.get(oc_profile.crop_id.strip().lower(), {})

        if not pred:
            return {
                "status": "unavailable",
                "outcome_id": outcome.id,
                "prediction_id": outcome.prediction_id,
                "crop_name": outcome.crop_name,
                "reason": f"Crop '{outcome.crop_name}' was not found inside linked prediction #{prediction.id}.",
                "yield_error": None,
                "price_error": None,
                "cost_variance": None,
                "typed_actuals": typed_dict,
            }

        errors = self._compute_metric_errors(pred, typed_obj, clean_actuals)
        return {
            "status": "available",
            "outcome_id": outcome.id,
            "prediction_id": outcome.prediction_id,
            "crop_name": outcome.crop_name,
            **errors,
            "typed_actuals": typed_dict,
            "calibration_policy_note": "Capture-only telemetry; calibration is a separate human-reviewed step.",
        }

    def get_actual_outcome(
        self, db: Session, *, prediction: ProfitPrediction
    ) -> Dict[str, Any]:
        """Compare stored prediction results with farmer-recorded outcomes."""
        outcomes = (
            db.query(FarmerCropOutcome)
            .filter(FarmerCropOutcome.prediction_id == prediction.id)
            .order_by(FarmerCropOutcome.created_at.desc())
            .all()
        )
        try:
            results = json.loads(prediction.results_json)
        except (TypeError, ValueError):
            results = {}
        # Match outcomes to predictions by canonical crop name AND crop_id so
        # free-text variants ("basmati paddy") still resolve when a profile
        # exists, and legacy rows stored before canonicalization still match.
        predicted_by_crop: Dict[str, Dict[str, Any]] = {}
        for c in (results.get("comparison", {}).get("ranked_crops") or []) + (
            results.get("comparison", {}).get("incomplete_or_excluded_crops") or []
        ):
            for key in {
                (c.get("crop_name") or "").strip().lower(),
                (c.get("crop_id") or "").strip().lower(),
            }:
                if key:
                    predicted_by_crop[key] = c

        comparisons = []
        for oc in outcomes:
            actuals, typed_dict, typed_obj = self._extract_outcome_payloads(oc)
            pred = predicted_by_crop.get(oc.crop_name.strip().lower(), {})
            if not pred:
                oc_profile = agricultural_data_service.get_crop_profile(oc.crop_name)
                if oc_profile is not None:
                    pred = predicted_by_crop.get(oc_profile.crop_id.strip().lower(), {})
            deltas = {}
            pairs = (
                ("expected_net_profit_inr", "net_profit_inr"),
                ("expected_revenue_inr", "revenue_inr"),
                ("total_costs_inr", "total_cost_inr"),
                ("expected_yield_t_ha", None),
            )
            for p_key, a_key in pairs:
                p_val = _r2(pred.get(p_key))
                a_val = _r2(actuals.get(a_key)) if a_key else None
                if p_val is not None and a_val is not None:
                    deltas[p_key] = {
                        "predicted": p_val,
                        "actual": a_val,
                        "delta": round(a_val - p_val, 2),
                    }
            # Yield comparison needs unit harmonisation (t/ha vs kg) — only
            # compare when the farmer reported yield in tonnes/ha.
            eff_yield = (
                typed_obj.actual_yield_t_ha.value
                if typed_obj is not None and typed_obj.actual_yield_t_ha.is_available
                else actuals.get("yield_t_ha")
            )
            if pred.get("expected_yield_t_ha") is not None and eff_yield is not None:
                p_val = _r2(pred.get("expected_yield_t_ha"))
                a_val = _r2(eff_yield)
                deltas["expected_yield_t_ha"] = {
                    "predicted": p_val,
                    "actual": a_val,
                    "delta": round(a_val - p_val, 4),
                }
            metric_errors = self._compute_metric_errors(pred, typed_obj, actuals) if pred else None
            comparisons.append(
                {
                    "outcome_id": oc.id,
                    "crop_name": oc.crop_name,
                    "validation_status": oc.validation_status,
                    "created_at": oc.created_at.isoformat() if oc.created_at else None,
                    "actuals": actuals,
                    "typed_actuals": typed_dict,
                    "metric_errors": metric_errors,
                    "prediction_deltas": deltas,
                }
            )
        return {
            "prediction_id": prediction.id,
            "outcome_count": len(comparisons),
            "comparisons": comparisons,
        }

    # ------------------------------------------------------- regional supply

    @staticmethod
    def _upsert_intention(
        db: Session,
        *,
        farmer_profile_id: int,
        plot_id: Optional[int],
        crop_name: str,
        state: Optional[str],
        district: Optional[str],
        season: str,
        area_ha: Optional[float],
    ) -> int:
        profile = agricultural_data_service.get_crop_profile(crop_name)
        crop_id = profile.crop_id if profile else crop_name.strip().lower().replace(" ", "_")
        canon_name = profile.crop_name if profile else crop_name.strip()
        norm_district = (district or "").strip()
        existing = (
            db.query(RegionalCropIntention)
            .filter(
                RegionalCropIntention.farmer_profile_id == farmer_profile_id,
                RegionalCropIntention.crop_id == crop_id,
                RegionalCropIntention.district == norm_district,
                RegionalCropIntention.season == (season or ""),
            )
            .first()
        )
        if existing is not None:
            existing.area_ha = area_ha
            existing.plot_id = plot_id
            db.commit()
            return existing.id
        row = RegionalCropIntention(
            farmer_profile_id=farmer_profile_id,
            plot_id=plot_id,
            crop_id=crop_id,
            crop_name=canon_name,
            state=state,
            district=norm_district,
            season=season or "",
            area_ha=area_ha,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id

    def regional_supply(
        self,
        db: Session,
        *,
        district: Optional[str] = None,
        season: Optional[str] = None,
        state: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Aggregated declared crop intentions.

        Privacy policy (documented): the minimum distinct-farmer threshold is
        enforced per (crop_id, district, season) bucket — the smallest unit
        that could identify a geographic cohort. A bucket is disclosed only
        when it contains >= MIN_DISTINCT_FARMERS_FOR_REGIONAL_STATS distinct
        farmers; suppressed buckets contribute nothing to crop totals,
        district lists, or counts, so unfiltered queries cannot leak small
        cohorts through aggregation. Crop-level figures sum only disclosed
        buckets. Individual farmer intentions are never returned.
        """
        q = db.query(RegionalCropIntention)
        # Escape LIKE wildcards so user input cannot broaden matching beyond
        # the literal district/state the caller asked for.
        def _like_literal(value: str) -> str:
            return value.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

        if district:
            q = q.filter(
                RegionalCropIntention.district.ilike(_like_literal(district), escape="\\")
            )
        if state:
            q = q.filter(
                RegionalCropIntention.state.ilike(_like_literal(state), escape="\\")
            )
        if season:
            q = q.filter(RegionalCropIntention.season == season.strip())
        rows = q.all()

        # Bucket by (crop, district, season); dedupe farmers within a bucket.
        buckets: Dict[tuple, Dict[str, Any]] = {}
        for r in rows:
            key = (r.crop_id, r.district or "", r.season or "")
            b = buckets.setdefault(
                key,
                {
                    "crop_id": r.crop_id,
                    "crop_name": r.crop_name,
                    "district": r.district or "",
                    "season": r.season or "",
                    "farmer_ids": set(),
                    "declared_area_ha_total": 0.0,
                    "intention_count": 0,
                },
            )
            b["farmer_ids"].add(r.farmer_profile_id)
            b["intention_count"] += 1
            if r.area_ha is not None:
                b["declared_area_ha_total"] += float(r.area_ha)

        disclosed = [b for b in buckets.values() if len(b["farmer_ids"]) >= MIN_DISTINCT_FARMERS_FOR_REGIONAL_STATS]
        withheld_buckets = len(buckets) - len(disclosed)

        by_crop: Dict[str, Dict[str, Any]] = {}
        for b in disclosed:
            agg = by_crop.setdefault(
                b["crop_id"],
                {
                    "crop_id": b["crop_id"],
                    "crop_name": b["crop_name"],
                    "farmer_ids": set(),
                    "declared_area_ha_total": 0.0,
                    "intention_count": 0,
                    "districts": set(),
                    "seasons": set(),
                },
            )
            agg["farmer_ids"] |= b["farmer_ids"]
            agg["intention_count"] += b["intention_count"]
            agg["declared_area_ha_total"] += b["declared_area_ha_total"]
            if b["district"]:
                agg["districts"].add(b["district"])
            if b["season"]:
                agg["seasons"].add(b["season"])

        crops_out = []
        for agg in by_crop.values():
            crops_out.append(
                {
                    "crop_id": agg["crop_id"],
                    "crop_name": agg["crop_name"],
                    "declared_intentions": agg["intention_count"],
                    "distinct_farmers": len(agg["farmer_ids"]),
                    "declared_area_ha_total": round(agg["declared_area_ha_total"], 3),
                    "districts": sorted(agg["districts"]),
                    "seasons": sorted(agg["seasons"]),
                    "participation_coverage": "PARTIAL",
                    "note": (
                        "Aggregated declared intentions from participating "
                        "Agry-Key farmers in districts meeting the minimum "
                        "cohort threshold; not a measure of total regional "
                        "production or confirmed supply."
                    ),
                }
            )
        crops_out.sort(key=lambda c: c["declared_area_ha_total"], reverse=True)
        return {
            "district": district,
            "state": state,
            "season": season,
            "min_distinct_farmers_required": MIN_DISTINCT_FARMERS_FOR_REGIONAL_STATS,
            "privacy_policy": (
                "Threshold applied per crop/district/season cohort; cohorts below "
                "the minimum are fully suppressed and contribute nothing to "
                "totals or district lists."
            ),
            "crops": crops_out,
            "withheld_below_threshold": withheld_buckets,
            "disclaimer": (
                "Regional supply figures are aggregated farmer declarations, not "
                "verified production; they indicate potential supply pressure only."
            ),
        }


profit_intelligence_service = ProfitIntelligenceService()
