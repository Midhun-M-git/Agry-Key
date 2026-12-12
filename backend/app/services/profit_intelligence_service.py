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

from app.models.farm import AgriculturalPlot
from app.models.profit import (
    FarmerCropOutcome,
    ProfitPrediction,
    RegionalCropIntention,
)
from app.services.agricultural_data_service import agricultural_data_service
from app.services.financial_decision_service import financial_decision_service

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
        if eff_area is None and plot is not None and getattr(plot, "acreage", None):
            eff_area = float(plot.acreage)
            eff_unit = "acres"
        if eff_area is None:
            raise ValueError("farm_area is required when no plot with acreage is selected.")

        # 3. Crop universe: explicit list minus exclusions.
        all_profiles = agricultural_data_service.list_supported_crops()
        if crops:
            target = [c for c in crops]
        else:
            target = [p.crop_name for p in all_profiles]
        excluded = {c.strip().lower() for c in (excluded_crops or [])}
        target = [c for c in target if c.strip().lower() not in excluded]
        if not target:
            raise ValueError("No candidate crops remain after applying exclusions.")

        # 4. Delegate the financial comparison to the existing engine.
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
            farmer_costs_by_crop=farmer_costs_by_crop,
            farmer_prices_by_crop=farmer_prices_by_crop,
            allow_scale_of_finance_estimates=allow_scale_of_finance_estimates,
            preferred_market=preferred_market,
            mandi_distance_km=mandi_distance_km,
            marketable_yield_pct=marketable_yield_pct,
            additional_selling_cost_inr=additional_selling_cost_inr,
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
            model_note=MODEL_NOTE,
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
        """Derive transparent recommendation categories from ranked results."""

        def _entry(item: Dict[str, Any]) -> Dict[str, Any]:
            return {
                "crop_name": item.get("crop_name"),
                "crop_id": item.get("crop_id"),
                "financial_rank": item.get("financial_rank"),
                "expected_net_profit_inr": item.get("expected_net_profit_inr"),
                "roi_percentage": item.get("roi_percentage"),
                "confidence_level": item.get("confidence_level"),
                "budget_feasibility": item.get("budget_feasibility"),
            }

        rec: Dict[str, Any] = {}
        if complete:
            rec["best_expected_profit"] = _entry(complete[0])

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
                complete,
                key=lambda i: (_risk_key(i), i.get("expected_net_profit_inr") or 0),
            )
            rec["best_risk_adjusted"] = _entry(best_risk)

            investable = [
                i for i in complete
                if i.get("cultivation_investment_inr") is not None
            ]
            if investable:
                rec["lowest_investment"] = _entry(
                    min(investable, key=lambda i: i["cultivation_investment_inr"])
                )

            profitable = [i for i in complete if (i.get("expected_net_profit_inr") or 0) > 0]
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
                    i for i in complete
                    if i.get("budget_feasibility") == "WITHIN_BUDGET"
                ]
                rec["budget_compatible"] = (
                    _entry(max(feasible, key=lambda i: i.get("expected_net_profit_inr") or 0))
                    if feasible
                    else None
                )
                if not feasible:
                    rec["budget_note"] = (
                        "No complete projection fits the stated budget; "
                        "funding gap must be resolved before committing capital."
                    )

            with_upside = [
                i for i in complete
                if _scenario_profit(i, "optimistic") is not None
            ]
            if with_upside:
                rec["high_upside"] = _entry(
                    max(with_upside, key=lambda i: _scenario_profit(i, "optimistic"))
                )
        else:
            rec["note"] = (
                "No crop had complete market price, yield, and cost evidence; "
                "no definitive profit winner can be declared."
            )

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
        return {
            "id": prediction.id,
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
    ) -> FarmerCropOutcome:
        """Persist a farmer-reported outcome with basic plausibility screening."""
        if prediction_id is not None:
            pred = self.get_prediction(
                db, prediction_id=prediction_id, farmer_profile_id=farmer_profile_id
            )
            if pred is None:
                raise ValueError("Prediction not found for this farmer.")

        notes: List[str] = []
        anomalies: List[str] = []
        for key in ("yield_kg", "marketable_kg", "revenue_inr", "total_cost_inr", "net_profit_inr"):
            val = actuals.get(key)
            if val is not None and float(val) < 0:
                anomalies.append(f"{key} cannot be negative")
        area_ha = actuals.get("area_ha")
        yld = actuals.get("yield_kg")
        if area_ha and yld is not None:
            per_ha = float(yld) / float(area_ha)
            if per_ha > 100_000:  # >100 t/ha is agronomically implausible
                anomalies.append(f"Reported yield {per_ha:,.0f} kg/ha exceeds plausible bounds")
        if anomalies:
            notes.extend(anomalies)

        outcome = FarmerCropOutcome(
            prediction_id=prediction_id,
            farmer_profile_id=farmer_profile_id,
            crop_name=crop_name.strip(),
            plot_id=plot_id,
            actuals_json=json.dumps(actuals, default=str),
            validation_status="ANOMALY" if anomalies else "SUBMITTED",
            validation_notes="; ".join(notes) if notes else None,
        )
        db.add(outcome)
        db.commit()
        db.refresh(outcome)
        return outcome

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
        predicted_by_crop = {
            (c.get("crop_name") or "").strip().lower(): c
            for c in (results.get("comparison", {}).get("ranked_crops") or [])
            + (results.get("comparison", {}).get("incomplete_or_excluded_crops") or [])
        }

        comparisons = []
        for oc in outcomes:
            try:
                actuals = json.loads(oc.actuals_json)
            except (TypeError, ValueError):
                actuals = {}
            pred = predicted_by_crop.get(oc.crop_name.strip().lower(), {})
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
            if pred.get("expected_yield_t_ha") is not None and actuals.get("yield_t_ha") is not None:
                p_val = _r2(pred.get("expected_yield_t_ha"))
                a_val = _r2(actuals.get("yield_t_ha"))
                deltas["expected_yield_t_ha"] = {
                    "predicted": p_val,
                    "actual": a_val,
                    "delta": round(a_val - p_val, 4),
                }
            comparisons.append(
                {
                    "outcome_id": oc.id,
                    "crop_name": oc.crop_name,
                    "validation_status": oc.validation_status,
                    "created_at": oc.created_at.isoformat() if oc.created_at else None,
                    "actuals": actuals,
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
        """Aggregated declared crop intentions. Individual farmer plans are
        never exposed; crops below the minimum distinct-farmer threshold are
        withheld to protect privacy."""
        q = db.query(RegionalCropIntention)
        if district:
            q = q.filter(RegionalCropIntention.district.ilike(district.strip()))
        if state:
            q = q.filter(RegionalCropIntention.state.ilike(state.strip()))
        if season:
            q = q.filter(RegionalCropIntention.season == season.strip())
        rows = q.all()

        by_crop: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            key = r.crop_id
            agg = by_crop.setdefault(
                key,
                {
                    "crop_id": r.crop_id,
                    "crop_name": r.crop_name,
                    "farmer_ids": set(),
                    "declared_area_ha_total": 0.0,
                    "intention_count": 0,
                    "districts": set(),
                },
            )
            agg["farmer_ids"].add(r.farmer_profile_id)
            agg["intention_count"] += 1
            if r.area_ha is not None:
                agg["declared_area_ha_total"] += float(r.area_ha)
            if r.district:
                agg["districts"].add(r.district)

        crops_out = []
        withheld = 0
        for agg in by_crop.values():
            farmer_count = len(agg["farmer_ids"])
            if farmer_count < MIN_DISTINCT_FARMERS_FOR_REGIONAL_STATS:
                withheld += 1
                continue
            crops_out.append(
                {
                    "crop_id": agg["crop_id"],
                    "crop_name": agg["crop_name"],
                    "declared_intentions": agg["intention_count"],
                    "distinct_farmers": farmer_count,
                    "declared_area_ha_total": round(agg["declared_area_ha_total"], 3),
                    "districts": sorted(agg["districts"]),
                    "participation_coverage": "PARTIAL",
                    "note": (
                        "Declared intentions from participating Agry-Key farmers only; "
                        "not a measure of total regional production or confirmed supply."
                    ),
                }
            )
        crops_out.sort(key=lambda c: c["declared_area_ha_total"], reverse=True)
        return {
            "district": district,
            "state": state,
            "season": season,
            "min_distinct_farmers_required": MIN_DISTINCT_FARMERS_FOR_REGIONAL_STATS,
            "crops": crops_out,
            "withheld_below_threshold": withheld,
            "disclaimer": (
                "Regional supply figures are aggregated farmer declarations, not "
                "verified production; they indicate potential supply pressure only."
            ),
        }


profit_intelligence_service = ProfitIntelligenceService()
