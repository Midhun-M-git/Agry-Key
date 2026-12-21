"""Phase 5 Integrated Financial Decision Engine.

Integrates Phase 3 (Crop Suitability + Regional Yield Estimation), Phase 4 (Cultivation Cost Estimation),
and Phase 2 / Market Intelligence (AGMARKNET MarketPriceTrend + validated MarketPriceForecasterService)
into a transparent, unit-safe, provenance-tracked financial comparison & risk assessment service.

Does NOT duplicate Phase 3/4 services or replace FinancialCropOptimizer.
Never fabricates prices, yields, forecasts, or scenario ranges when evidence is missing.
"""

from datetime import date, datetime, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP
import logging
from statistics import mean
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.evaluation.model_metrics import compute_forecast_metrics
from app.intelligence.forecasting.price_forecaster import price_forecaster_service
from app.intelligence.ingestion.fuel_ingestor import calculate_transport_cost, fuel_ingestor
from app.intelligence.processing.normalizer import normalize_commodity_name, normalize_district_name, normalize_state_name
from app.intelligence.processing.evidence import market_evidence, today_ist
from app.models.economics import DistrictCropProduction, MarketPriceTrend
from app.models.forecasting import ForecastModelVersion, PriceForecastHistory
from app.services.agricultural_data_service import agricultural_data_service
from app.services.crop_suitability_service import crop_suitability_service
from app.services.cultivation_cost_service import ACRES_PER_HECTARE, cultivation_cost_service
from app.services.forecast_evaluation import (
    ACTUAL_EVALUATION_VERSION,
    aggregate_observed_price,
    deduplicate_forecasts,
    forecast_issued_before_target_period,
    market_observation_query,
    target_observation_window,
)
from app.services.yield_estimation_service import yield_estimation_service

logger = logging.getLogger(__name__)

TWO_PLACES = Decimal("0.01")
FOUR_PLACES = Decimal("0.0001")

# Supported mass conversions from tonnes to target market price units
MASS_UNITS_FROM_TONNE: Dict[str, Decimal] = {
    "tonne": Decimal("1"),
    "ton": Decimal("1"),
    "metric ton": Decimal("1"),
    "quintal": Decimal("10"),
    "qtl": Decimal("10"),
    "100kg": Decimal("10"),
    "kg": Decimal("1000"),
    "kilogram": Decimal("1000"),
}

# Explicit post-harvest marketable yield defaults (% sold after grading/spoilage) when farmer does not specify.
# Always exposed as an explicit assumption and lowers confidence when unverified by farmer.
DOCUMENTED_MARKETABLE_YIELD_ASSUMPTIONS: Dict[str, Tuple[Decimal, str]] = {
    "paddy": (Decimal("94.0"), "Assumed 94% marketable paddy after cleaning/moisture loss (not farmer-verified)"),
    "banana": (Decimal("90.0"), "Assumed 90% marketable banana after bunch grading/handling loss (not farmer-verified)"),
    "coconut": (Decimal("95.0"), "Assumed 95% marketable coconut after sorting (not farmer-verified)"),
    "groundnut": (Decimal("92.0"), "Assumed 92% marketable pods after drying/culling (not farmer-verified)"),
    "vegetables": (Decimal("88.0"), "Assumed 88% marketable fresh vegetables after sorting/spoilage (not farmer-verified)"),
    "tapioca": (Decimal("93.0"), "Assumed 93% marketable tubers after trimming/culling (not farmer-verified)"),
    "ginger": (Decimal("90.0"), "Assumed 90% marketable green rhizomes after cleaning/culling (not farmer-verified)"),
}

MIN_HISTORICAL_PRICE_DATES_FOR_SCENARIOS = 3
MIN_FORECAST_EVAL_SAMPLES = 3

# Confidence levels permitted to back a reliable recommendation.
RELIABLE_CONFIDENCE_LEVELS = ("HIGH", "MEDIUM")


def is_reliable_financial_projection(item: Dict[str, Any]) -> bool:
    """True only when a completed projection is backed by sufficient evidence:

    - financial status ``complete`` (price + yield + itemized costs present),
    - ``COMPLETE_COSTS`` coverage (every cost category accounted for as valued,
      confirmed-zero, or farmer-attested not-applicable — never missing-as-zero),
    - ``HIGH``/``MEDIUM`` evidence confidence.

    Projections failing any condition remain visible in responses but must not
    be promoted as reliable winners.
    """
    return (
        item.get("status") == "complete"
        and item.get("cost_coverage_status") == "COMPLETE_COSTS"
        and item.get("confidence_level") in RELIABLE_CONFIDENCE_LEVELS
    )


def _published_yield(db, crop, state, district, season):
    """Report observed yield separately from model estimates and literature baselines."""
    if db is None:
        return None
    production = DistrictCropProduction
    row = (db.query(production).filter(
        production.state.ilike(state),
        production.district.ilike(district),
        production.crop_name.ilike(normalize_commodity_name(crop)),
        production.season.ilike(season or "ANNUAL"),
        production.validation_status == ValidationStatus.VALID.value,
        production.publication_date <= today_ist(),
        production.calculated_yield_t_ha.isnot(None),
    ).order_by(production.agricultural_year.desc(), production.publication_date.desc(),
               production.id.desc()).first())
    if row is None:
        return None
    return {"tonnes_per_ha": float(row.calculated_yield_t_ha), "source": row.official_source,
            "year": row.agricultural_year, "season": row.season,
            "published": row.publication_date.isoformat()}


def _r2(v: Decimal) -> Decimal:
    return v.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def convert_tonnes_to_price_unit(tonnes: Decimal, price_unit: str) -> Optional[Decimal]:
    """Converts metric tonnes into target mass price unit; returns None for incompatible non-mass units."""
    key = (price_unit or "").strip().lower()
    factor = MASS_UNITS_FROM_TONNE.get(key)
    if factor is None:
        return None
    return (tonnes * factor).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def reconcile_and_evaluate_forecasts(
    db: Session,
    *,
    commodity: Optional[str] = None,
    district: Optional[str] = None,
    as_of_date: Optional[date] = None,
    persist_actuals: bool = False,
) -> Dict[str, Any]:
    """
    Reconcile matured forecasts against observed prices for their full target periods.
    Forecasts must be issued before the target period, have `origin_date < target_date`,
    and have a closed target period by the cutoff; repeated runs for the same comparison
    target count once. At least 3 unique outcomes are required for sufficient evidence.
    """
    # At runtime, exclude today's still-open market period. Explicit historical
    # cutoffs are interpreted as end-of-day dates but can never extend into today or the future.
    last_closed_day = today_ist() - timedelta(days=1)
    cutoff = min(as_of_date, last_closed_day) if as_of_date else last_closed_day
    q = (
        db.query(PriceForecastHistory)
        .join(
            ForecastModelVersion,
            ForecastModelVersion.id == PriceForecastHistory.model_version_id,
        )
        .filter(
            ForecastModelVersion.passed_validation_gate.is_(True),
            PriceForecastHistory.target_date <= cutoff,
            PriceForecastHistory.expected_price.isnot(None),
            PriceForecastHistory.status.in_(["AVAILABLE", "EVALUATED"]),
        )
    )
    if commodity and commodity.strip():
        q = q.filter(PriceForecastHistory.commodity_name.ilike(f"%{commodity.strip()}%"))
    if district and district.strip():
        q = q.filter(PriceForecastHistory.district.ilike(f"%{district.strip()}%"))

    candidates = q.order_by(
        PriceForecastHistory.target_date.asc(),
        PriceForecastHistory.created_at.desc(),
        PriceForecastHistory.id.desc(),
    ).all()
    eligible_forecasts = []
    for forecast in candidates:
        if forecast.origin_date >= forecast.target_date:
            continue
        period_start, period_end = target_observation_window(
            forecast.frequency, forecast.target_date
        )
        if period_end <= cutoff and forecast_issued_before_target_period(
            forecast, period_start
        ):
            eligible_forecasts.append(forecast)
    forecasts = deduplicate_forecasts(eligible_forecasts)
    if not forecasts:
        return {
            "status": "unavailable",
            "reason": "No pre-target forecast history records with closed target periods exist by the evaluation cutoff.",
            "as_of_date": cutoff.isoformat(),
            "sample_count": 0,
            "sufficient_evidence": False,
            "metrics": None,
            "records": [],
        }

    actuals: List[float] = []
    preds: List[float] = []
    lowers: List[Optional[float]] = []
    uppers: List[Optional[float]] = []
    origins: List[Optional[float]] = []
    matched_records: List[Dict[str, Any]] = []

    for fc in forecasts:
        # Enforce strict causal gap and wait until the whole target period is known.
        if fc.origin_date >= fc.target_date:
            continue
        period_start, period_end = target_observation_window(fc.frequency, fc.target_date)
        if period_end > cutoff:
            continue

        # Always derive the label from verified observations in the target period.
        # Stored actuals from older evaluator versions are cached data, not authority.
        m_q = market_observation_query(
            db,
            commodity=fc.commodity_name,
            district=fc.district,
            price_unit=fc.price_unit,
            start_date=period_start,
            end_date=period_end,
            market_name=fc.market_name,
        )
        actual_val = aggregate_observed_price(m_q.all())
        if actual_val is not None and persist_actuals:
            fc.actual_price = Decimal(str(actual_val))
            fc.actual_evaluation_version = ACTUAL_EVALUATION_VERSION
            fc.status = "EVALUATED"

        if actual_val is None:
            continue

        # Also fetch origin price strictly at origin_date for directional accuracy (no lookahead)
        orig_row = (
            market_observation_query(
                db,
                commodity=fc.commodity_name,
                district=fc.district,
                price_unit=fc.price_unit,
                end_date=fc.origin_date,
            )
            .order_by(MarketPriceTrend.observation_date.desc())
            .first()
        )

        pred_val = float(fc.expected_price)
        actuals.append(actual_val)
        preds.append(pred_val)
        lowers.append(float(fc.lower_prediction_bound) if fc.lower_prediction_bound is not None else None)
        uppers.append(float(fc.upper_prediction_bound) if fc.upper_prediction_bound is not None else None)
        origins.append(float(orig_row.modal_price) if orig_row is not None else None)

        mv = (
            db.query(ForecastModelVersion).filter(ForecastModelVersion.id == fc.model_version_id).first()
            if fc.model_version_id
            else None
        )
        matched_records.append({
            "forecast_id": fc.id,
            "commodity": fc.commodity_name,
            "district": fc.district,
            "mandi": fc.market_name,
            "model_version": mv.model_version if mv else None,
            "forecast_created_at": fc.created_at.isoformat() if fc.created_at else None,
            "origin_date": fc.origin_date.isoformat(),
            "target_date": fc.target_date.isoformat(),
            "predicted_price": pred_val,
            "actual_observed_price": actual_val,
            "actual_evaluation_version": ACTUAL_EVALUATION_VERSION,
            "price_unit": fc.price_unit,
        })

    if persist_actuals and matched_records:
        db.commit()

    sample_count = len(actuals)
    if sample_count == 0:
        return {
            "status": "unavailable",
            "reason": "No matched actual market observations are available for closed target periods yet.",
            "as_of_date": cutoff.isoformat(),
            "sample_count": 0,
            "sufficient_evidence": False,
            "metrics": None,
            "records": [],
        }

    metrics = compute_forecast_metrics(
        actuals=actuals,
        predictions=preds,
        origins=origins,
        lowers=lowers,
        uppers=uppers,
    )
    sufficient = sample_count >= MIN_FORECAST_EVAL_SAMPLES
    return {
        "status": "evaluated" if sufficient else "insufficient_samples",
        "reason": (
            None
            if sufficient
            else f"Only {sample_count} out-of-sample observation(s) available; minimum {MIN_FORECAST_EVAL_SAMPLES} required to judge model accuracy."
        ),
        "as_of_date": cutoff.isoformat(),
        "sample_count": sample_count,
        "sufficient_evidence": sufficient,
        "metrics": {
            "mae": metrics["mae"],
            "rmse": metrics["rmse"],
            "mape": metrics["mape"],
            "smape": metrics["smape"],
            "directional_accuracy": metrics["directional_accuracy"],
            "interval_coverage": metrics["interval_coverage"],
        },
        "records": matched_records,
    }


class FinancialDecisionService:
    """Orchestrates integrated multi-crop financial comparison, risk assessment, and ranking."""

    @staticmethod
    def _resolve_market_price(
        *,
        db: Optional[Session],
        crop_name: str,
        canonical_market_name: str,
        state: str,
        district: str,
        preferred_market: Optional[str] = None,
        farmer_price_per_unit: Optional[float] = None,
        farmer_price_unit: str = "quintal",
        allow_validated_forecast: bool = False,
    ) -> Dict[str, Any]:
        """
        Resolves expected selling price + historical distribution + optional validated forecast.
        Never fabricates prices or forecasts when absent.
        """
        # 1. Explicit farmer-entered selling price override
        if farmer_price_per_unit is not None:
            p_dec = Decimal(str(farmer_price_per_unit))
            return {
                "price_status": "farmer_provided",
                "expected_price": float(_r2(p_dec)),
                "price_unit": farmer_price_unit.strip().lower(),
                "price_source_type": "FARMER_PROVIDED",
                "price_source": "Farmer Entered Selling Price",
                "market_name": preferred_market or "Farmer Expected Sale Market",
                "commodity": canonical_market_name,
                "observation_date": date.today().isoformat(),
                "forecast_generation_date": None,
                "target_date": None,
                "model_version": None,
                "historical_average_price": None,
                "historical_observation_count": 0,
                "distinct_observation_dates": 0,
                "scenario_price_range": None,
                "scenario_price_basis": "unavailable_single_farmer_quote",
                "forecast_available": False,
                "volatility_cv": None,
            }

        if db is None:
            return {"price_status": "unavailable", "reason": "Database session unavailable to query market prices."}

        # 2. Check validated / promoted forecast first (never fabricated if unavailable)
        candidate_commodities = list(dict.fromkeys([canonical_market_name, crop_name]))
        forecast_res: Optional[Dict[str, Any]] = None
        from app.intelligence.decision.catalog_adapter import KAU_ICAR_SUPPLEMENTAL_METADATA
        crop = agricultural_data_service.get_crop_profile(crop_name)
        days = KAU_ICAR_SUPPLEMENTAL_METADATA.get(crop.crop_id, {}).get("duration_days_typical") if crop else None
        origin = today_ist()
        target = origin + timedelta(days=days) if days else None
        for comm in candidate_commodities if target else ():
            fc = price_forecaster_service.forecast_harvest_price(
                db=db,
                commodity=comm,
                district=district,
                market=preferred_market,
                frequency="monthly",
                horizon=(target.year - origin.year) * 12 + target.month - origin.month,
                allow_validated_candidate=allow_validated_forecast,
                persist_history=False,
            )
            if (fc.get("status") == "available" and fc.get("expected_price") is not None
                    and str(fc.get("harvest_date"))[:7] == target.isoformat()[:7]):
                forecast_res = fc
                break

        # 3. Query historical & latest observed MarketPriceTrend records (excluding REJECTED & demo_seed)
        all_rows: List[MarketPriceTrend] = []
        matched_comm = canonical_market_name
        for comm in candidate_commodities:
            q = db.query(MarketPriceTrend).filter(
                *market_evidence(),
                MarketPriceTrend.commodity_name.ilike(comm),
                MarketPriceTrend.state.ilike(state),
                MarketPriceTrend.district.ilike(district),
            )
            if preferred_market and preferred_market.strip():
                q = q.filter(MarketPriceTrend.mandi_name.ilike(preferred_market.strip()))
            rows = q.order_by(MarketPriceTrend.observation_date.desc(), MarketPriceTrend.fetched_at.desc()).all()
            if rows:
                all_rows = rows
                matched_comm = rows[0].commodity_name
                break

        if forecast_res is not None:
            exp_p = float(forecast_res["expected_price"])
            lo_b = forecast_res.get("lower_prediction_bound")
            hi_b = forecast_res.get("upper_prediction_bound")
            scen_range = (
                {"conservative": float(lo_b), "expected": exp_p, "optimistic": float(hi_b)}
                if lo_b is not None and hi_b is not None
                else None
            )
            fc_unit = (forecast_res.get("price_unit") or "quintal").strip().lower()
            fc_market = forecast_res.get("market") or "ALL"
            fc_rows = [
                r for r in all_rows
                if (r.price_unit or "").strip().lower() == fc_unit
                and (fc_market == "ALL" or (r.mandi_name or "").strip().lower() == fc_market.strip().lower())
            ]
            # A different mandi cannot establish freshness for this forecast.
            fc_dates = sorted({r.observation_date for r in fc_rows if r.observation_date is not None})
            return {
                "price_status": "forecast",
                "expected_price": exp_p,
                "price_unit": fc_unit,
                "historical_price_unit": fc_unit,
                "currency": "INR",
                "price_source_type": "VALIDATED_FORECAST",
                "price_source": f"MarketPriceForecaster ({forecast_res.get('model_name')})",
                "market_name": fc_market,
                "commodity": forecast_res.get("commodity") or matched_comm,
                "observation_date": forecast_res.get("origin_date"),
                "observation_window_start": fc_dates[0].isoformat() if fc_dates else None,
                "observation_window_end": fc_dates[-1].isoformat() if fc_dates else None,
                "is_stale": any(
                    (getattr(r, "data_quality", None) or "").upper() == "STALE"
                    for r in fc_rows if r.observation_date == fc_dates[-1]
                ) if fc_dates else None,
                "forecast_generation_date": datetime.now(timezone.utc).date().isoformat(),
                "target_date": forecast_res.get("harvest_date"),
                "model_version": forecast_res.get("model_version"),
                "historical_average_price": round(mean(float(r.modal_price) for r in fc_rows), 2) if len(fc_dates) >= 2 else None,
                "historical_observation_count": len(fc_rows),
                "distinct_observation_dates": len(fc_dates),
                "scenario_price_range": scen_range,
                "scenario_price_basis": "validated_forecast_interval" if scen_range else "unavailable_uncalibrated_interval",
                "forecast_available": True,
                "validation_mae": forecast_res.get("validation_mae"),
                "validation_rmse": forecast_res.get("validation_rmse"),
                "volatility_cv": None,
            }

        if not all_rows:
            return {
                "price_status": "unavailable",
                "reason": (
                    f"No verified market price observations or forecasts found for '{canonical_market_name}' "
                    f"in {district}, {state}" + (f" ({preferred_market})." if preferred_market else ".")
                ),
            }

        # Group by primary unit matching latest observation to avoid mixing incompatible units across rows
        latest = all_rows[0]
        target_unit = (latest.price_unit or "quintal").strip().lower()
        unit_rows = [r for r in all_rows if (r.price_unit or "").strip().lower() == target_unit]
        latest_date = latest.observation_date
        same_date_rows = [r for r in unit_rows if r.observation_date == latest_date] if latest_date else [latest]

        # When multiple mandis/varieties report on the latest date (e.g. Banana across 3 Palakkad mandis),
        # use the mean modal price if preferred_market was not specified, else latest matching mandi price.
        if preferred_market:
            expected_price = float(latest.modal_price)
            chosen_market = latest.mandi_name
        else:
            expected_price = round(mean(float(r.modal_price) for r in same_date_rows), 2)
            distinct_markets = sorted({r.mandi_name for r in same_date_rows})
            chosen_market = distinct_markets[0] if len(distinct_markets) == 1 else f"{len(distinct_markets)} {district} mandis ({', '.join(distinct_markets[:2])})"

        distinct_dates = sorted({r.observation_date for r in unit_rows if r.observation_date is not None})
        hist_avg = round(mean(float(r.modal_price) for r in unit_rows), 2) if len(unit_rows) >= 2 else None

        # Only build scenario price bounds when >= 3 distinct historical observation dates exist
        scen_range = None
        scen_basis = "insufficient_historical_dates"
        cv: Optional[float] = None
        if len(distinct_dates) >= MIN_HISTORICAL_PRICE_DATES_FOR_SCENARIOS:
            # Daily modal means across distinct dates -> genuine empirical dispersion
            daily_modals = [
                mean(float(r.modal_price) for r in unit_rows if r.observation_date == d)
                for d in distinct_dates
            ]
            p_min = round(min(daily_modals), 2)
            p_max = round(max(daily_modals), 2)
            p_avg = round(mean(daily_modals), 2)
            if p_avg > 0:
                std_dev = (sum((x - p_avg) ** 2 for x in daily_modals) / len(daily_modals)) ** 0.5
                cv = round((std_dev / p_avg) * 100.0, 2)
            scen_range = {
                "conservative": p_min,
                "expected": expected_price,
                "optimistic": p_max,
            }
            scen_basis = "empirical_historical_price_range"

        return {
            "price_status": "observed",
            "expected_price": expected_price,
            "price_unit": target_unit,
            "historical_price_unit": target_unit,
            "currency": "INR",
            "price_source_type": "LATEST_OBSERVED" if len(distinct_dates) < 2 else "OBSERVED_WITH_HISTORY",
            "price_source": latest.official_source,
            "market_name": chosen_market,
            "commodity": matched_comm,
            "observation_date": latest_date.isoformat() if latest_date else None,
            "observation_window_start": distinct_dates[0].isoformat() if distinct_dates else None,
            "observation_window_end": distinct_dates[-1].isoformat() if distinct_dates else None,
            "is_stale": any((getattr(r, "data_quality", None) or "").upper() == "STALE" for r in same_date_rows),
            "forecast_generation_date": None,
            "target_date": None,
            "model_version": None,
            "historical_average_price": hist_avg,
            "historical_observation_count": len(unit_rows),
            "distinct_observation_dates": len(distinct_dates),
            "scenario_price_range": scen_range,
            "scenario_price_basis": scen_basis,
            "forecast_available": False,
            "volatility_cv": cv,
        }

    def evaluate_crop_financials(
        self,
        *,
        crop_name: str,
        state: str = "Kerala",
        district: str = "Palakkad",
        taluk: Optional[str] = None,
        area_acres: Optional[float] = None,
        area_ha: Optional[float] = None,
        season: Optional[str] = None,
        soil_type: Optional[str] = None,
        soil_ph: Optional[float] = None,
        nitrogen_kg_ha: Optional[float] = None,
        phosphorus_kg_ha: Optional[float] = None,
        potassium_kg_ha: Optional[float] = None,
        organic_carbon_pct: Optional[float] = None,
        drainage: Optional[str] = None,
        irrigation_available: Optional[bool] = None,
        water_source: Optional[str] = None,
        rainfall_mm: Optional[float] = None,
        temperature_c: Optional[float] = None,
        humidity_pct: Optional[float] = None,
        use_regional_soil_estimate: bool = False,
        soil_data_quality: Optional[str] = None,
        soil_source_label: Optional[str] = None,
        soil_evidence_type: Optional[str] = None,
        soil_observation_date: Optional[str] = None,
        soil_retrieved_at: Optional[str] = None,
        soil_geographic_scope: Optional[str] = None,
        soil_confidence: Optional[str] = None,
        soil_limitations: Optional[List[str]] = None,
        field_provenance: Optional[Dict[str, str]] = None,
        farmer_costs: Optional[List[Dict[str, Any]]] = None,
        allow_scale_of_finance_estimates: bool = False,
        preferred_market: Optional[str] = None,
        mandi_distance_km: Optional[float] = None,
        vehicle_efficiency_km_per_litre: Optional[float] = None,
        vehicle_capacity_tonnes: Optional[float] = None,
        tolls_inr: float = 0.0,
        driver_charges_inr: float = 0.0,
        loading_unloading_inr: float = 0.0,
        farmer_price_per_unit: Optional[float] = None,
        farmer_price_unit: str = "quintal",
        marketable_yield_pct: Optional[float] = None,
        additional_selling_cost_inr: float = 0.0,
        allow_validated_forecast: bool = False,
        cost_basis: Optional[str] = None,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        """Evaluates full financial outlook for a single crop by composing Phase 3, Phase 4, and Market/Forecast data."""
        norm_state = normalize_state_name(state) if state else "Kerala"
        norm_district = normalize_district_name(district) if district else "Palakkad"
        profile = agricultural_data_service.get_crop_profile(crop_name)

        if profile is None:
            return {
                "crop_name": crop_name,
                "crop_id": crop_name.strip().lower().replace(" ", "_"),
                "cost_basis": (cost_basis or "A2").strip().upper(),
                "completeness_status": "unavailable",
                "status": "unsupported_crop",
                "suitability_score": 0.0,
                "suitability_grade": "UNSUPPORTED",
                "expected_yield_t_ha": None,
                "expected_production_tonnes": None,
                "marketable_yield_pct": None,
                "marketable_production_in_price_unit": None,
                "production_unit": None,
                "market_price": None,
                "expected_revenue_inr": None,
                "cultivation_investment_inr": None,
                "additional_selling_expenses_inr": None,
                "total_costs_inr": None,
                "expected_net_profit_inr": None,
                "profit_per_acre_inr": None,
                "profit_per_hectare_inr": None,
                "roi_percentage": None,
                "break_even_price_per_unit": None,
                "scenarios_status": "insufficient_data",
                "scenarios": None,
                "confidence_level": "INSUFFICIENT",
                "risk_factors": [f"Crop '{crop_name}' is not in the supported regional agronomic catalog."],
                "missing_information": ["supported_crop_profile"],
                "data_provenance": {},
                "assumptions": [],
                "explanation": f"Cannot perform financial evaluation for unsupported crop '{crop_name}'.",
                "disclaimer": "Financial projection is scenario-based and not a guaranteed income.",
            }

        # Resolve area consistently
        if area_ha is not None:
            resolved_ha = Decimal(str(area_ha))
            resolved_acres = resolved_ha * ACRES_PER_HECTARE
        elif area_acres is not None:
            resolved_acres = Decimal(str(area_acres))
            resolved_ha = resolved_acres / ACRES_PER_HECTARE
        else:
            raise ValueError("Farm area ('area_acres' or 'area_ha' > 0) is required.")

        # 1. Phase 3: Crop Suitability
        suit_res = crop_suitability_service.assess_all(
            crop=profile.crop_name,
            state=norm_state,
            district=norm_district,
            taluk=taluk,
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
            area_ha=float(resolved_ha),
            use_regional_soil_estimate=use_regional_soil_estimate,
            soil_data_quality=soil_data_quality,
            soil_source_label=soil_source_label,
            soil_evidence_type=soil_evidence_type,
            soil_observation_date=soil_observation_date,
            soil_retrieved_at=soil_retrieved_at,
            soil_geographic_scope=soil_geographic_scope,
            soil_confidence=soil_confidence,
            soil_limitations=soil_limitations,
            field_provenance=field_provenance,
            db=db,
        )
        suit_item = suit_res["assessments"][0]

        # 2. Phase 3: Regional Yield Estimation
        yield_res = yield_estimation_service.estimate_crop_yield(
            profile.crop_name,
            state=norm_state,
            district=norm_district,
            taluk=taluk,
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
            area_ha=float(resolved_ha),
            use_regional_soil_estimate=use_regional_soil_estimate,
            soil_data_quality=soil_data_quality,
            soil_source_label=soil_source_label,
            soil_evidence_type=soil_evidence_type,
            soil_observation_date=soil_observation_date,
            soil_retrieved_at=soil_retrieved_at,
            soil_geographic_scope=soil_geographic_scope,
            soil_confidence=soil_confidence,
            soil_limitations=soil_limitations,
            field_provenance=field_provenance,
            db=db,
        )

        # 3. Phase 4: Cultivation Cost Estimation (transport left separate if missing so no double-counting)
        expected_t_ha = (
            yield_res["expected_yield_range"]["expected"]
            if yield_res.get("expected_yield_range")
            else None
        )
        cost_res = cultivation_cost_service.estimate_cost(
            crop_name=profile.crop_name,
            state=norm_state,
            district=norm_district,
            area_acres=float(resolved_acres) if area_acres is not None else None,
            area_ha=float(resolved_ha) if area_ha is not None else None,
            farmer_costs=farmer_costs,
            mandi_distance_km=None,  # keep selling-phase freight separate unless DB/farmer/SLTC includes it
            expected_yield_t_ha=expected_t_ha,
            allow_scale_of_finance_estimates=allow_scale_of_finance_estimates,
            season=season,
            cost_basis=cost_basis,
            db=db,
        )

        # 4. Market Price & Forecast Resolution
        price_info = self._resolve_market_price(
            db=db,
            crop_name=profile.crop_name,
            canonical_market_name=profile.canonical_market_name,
            state=norm_state,
            district=norm_district,
            preferred_market=preferred_market,
            farmer_price_per_unit=farmer_price_per_unit,
            farmer_price_unit=farmer_price_unit,
            allow_validated_forecast=allow_validated_forecast,
        )

        # Collect missing info & risk factors transparently
        missing_info: List[str] = list(dict.fromkeys(
            suit_item.get("missing_inputs", []) + cost_res.get("missing_expense_categories", [])
        ))
        risk_factors: List[str] = []
        assumptions: List[str] = []

        if suit_item["confidence_level"] in ("LOW", "INSUFFICIENT"):
            risk_factors.append("Missing soil/climate field information lowers agronomic certainty.")

        # Marketable yield handling (never silently assume 100%)
        if marketable_yield_pct is not None:
            mkt_pct = Decimal(str(marketable_yield_pct))
            mkt_source = "FARMER_PROVIDED"
            mkt_assumed = False
            mkt_note = f"Farmer specified {float(mkt_pct):.1f}% marketable yield."
        else:
            mkt_pct, mkt_note = DOCUMENTED_MARKETABLE_YIELD_ASSUMPTIONS.get(
                profile.crop_id,
                (Decimal("90.0"), "Assumed 90% marketable yield after post-harvest grading/loss (not farmer-verified)"),
            )
            mkt_source = "DOCUMENTED_ASSUMPTION"
            mkt_assumed = True
            missing_info.append("farmer_verified_marketable_yield_pct")
        assumptions.append(mkt_note)

        # Check yield availability
        yield_range = yield_res.get("expected_yield_range")
        total_prod_tonnes_dict = yield_res.get("total_expected_production")
        if yield_range is None or total_prod_tonnes_dict is None:
            missing_info.append("standardized_tonnes_per_ha_yield")
            risk_factors.append(yield_res.get("explanation") or "Standardized tonnage yield unavailable.")

        # Check cost completeness (do NOT silently treat 0-item aggregate-only as ₹0 cost!)
        has_itemized_cost = (
            cost_res["data_provenance"]["farmer_provided_categories"]
            + cost_res["data_provenance"]["official_benchmark_categories"]
            + cost_res["data_provenance"]["estimated_categories"]
        ) > 0
        if not has_itemized_cost:
            missing_info.append("itemized_cultivation_costs")
            risk_factors.append(
                "No itemized farmer, database, or enabled SLTC cultivation costs available; "
                "cannot assume ₹0 cultivation cost."
            )
        elif cost_res["data_provenance"]["estimated_categories"] > 0:
            risk_factors.append(
                f"{cost_res['data_provenance']['estimated_categories']} cost categories use indicative estimates."
            )

        # Cost completeness contract: every one of the 13 standard categories
        # must be accounted for as VERIFIED_OR_ESTIMATED_VALUE, CONFIRMED_ZERO
        # (farmer-entered 0), NOT_APPLICABLE (farmer attested), or UNKNOWN
        # (missing). A missing category is never silently treated as ₹0 — it is
        # excluded from totals AND counted here so recommendations can gate on it.
        cost_coverage_detail: Dict[str, Any] = {
            "valued_categories": 0,
            "confirmed_zero_categories": 0,
            "not_applicable_categories": 0,
            "unknown_categories": [],
        }
        for _row in cost_res["expense_breakdown"]:
            _st = _row["status"]
            if _st == "MISSING":
                cost_coverage_detail["unknown_categories"].append(_row["category"])
            elif _st == "NOT_APPLICABLE":
                cost_coverage_detail["not_applicable_categories"] += 1
            elif (
                _st == "FARMER_PROVIDED"
                and _row.get("total_cost_inr") is not None
                and _row["total_cost_inr"] == 0
            ):
                cost_coverage_detail["confirmed_zero_categories"] += 1
            elif (
                _row.get("total_cost_inr") is not None
                or _row.get("cost_per_acre_inr") is not None
                or _row.get("cost_per_hectare_inr") is not None
            ):
                cost_coverage_detail["valued_categories"] += 1
            else:
                # A non-MISSING row with no resolved value at all (e.g. area
                # could not be resolved) is UNKNOWN, not a verified value.
                cost_coverage_detail["unknown_categories"].append(_row["category"])
        _accounted = (
            cost_coverage_detail["valued_categories"]
            + cost_coverage_detail["confirmed_zero_categories"]
            + cost_coverage_detail["not_applicable_categories"]
        )
        if _accounted == 0:
            cost_coverage_status = "INSUFFICIENT_COSTS"
        elif cost_coverage_detail["unknown_categories"]:
            cost_coverage_status = "PARTIAL_COSTS"
        else:
            cost_coverage_status = "COMPLETE_COSTS"
        cost_coverage_detail["status"] = cost_coverage_status
        cost_coverage_detail["total_categories"] = len(cost_res["expense_breakdown"])

        # Check market price & forecast status
        if price_info.get("price_status") == "unavailable":
            missing_info.append("market_selling_price")
            risk_factors.append(price_info.get("reason", "Market price unavailable for region/crop."))
        else:
            if not price_info.get("forecast_available"):
                risk_factors.append("No validated forecasting model available; using current/observed market price.")
            if price_info.get("distinct_observation_dates", 0) < MIN_HISTORICAL_PRICE_DATES_FOR_SCENARIOS:
                risk_factors.append(
                    f"Limited market history ({price_info.get('distinct_observation_dates', 0)} observation date(s)); "
                    "historical volatility & scenario ranges unavailable."
                )

        # Determine unit compatibility between production (tonnes) and price unit
        unit_compatible = True
        mkt_prod_expected: Optional[Decimal] = None
        if total_prod_tonnes_dict is not None and price_info.get("price_status") != "unavailable":
            price_unit = price_info["price_unit"]
            gross_expected_t = Decimal(str(total_prod_tonnes_dict["expected"]))
            gross_in_price_unit = convert_tonnes_to_price_unit(gross_expected_t, price_unit)
            if gross_in_price_unit is None:
                unit_compatible = False
                risk_factors.append(
                    f"Unit mismatch: expected production is in tonnes, which cannot safely convert to market price unit '{price_unit}'."
                )
            else:
                mkt_prod_expected = (gross_in_price_unit * (mkt_pct / Decimal("100"))).quantize(
                    FOUR_PLACES, rounding=ROUND_HALF_UP
                )

        # Avoid double-counting transport between cultivation cost and additional selling expenses
        cost_breakdown_by_cat = {x["category"]: x for x in cost_res["expense_breakdown"]}
        transport = cost_breakdown_by_cat["transportation"]
        exempt = transport["status"] == "NOT_APPLICABLE"
        transport_in_cultivation = not exempt and transport["status"] != "MISSING" and transport.get("total_cost_inr") is not None
        additional_selling_dec = Decimal(str(additional_selling_cost_inr))
        selling_exp_dec = additional_selling_dec
        selling_exp_notes: List[str] = []
        if additional_selling_cost_inr > 0:
            selling_exp_notes.append(f"Farmer/explicit selling fees: ₹{additional_selling_cost_inr:,.2f}")

        fuel_row = (
            fuel_ingestor.get_latest_diesel_rate(db, norm_state, norm_district)
            if db is not None else None
        )

        def _post_harvest_freight_inr(marketable_tonnes: Decimal) -> Tuple[Decimal, str]:
            """Post-harvest freight for a given marketable tonnage.

            Returns (cost_inr, model_description). Returns (0, ...) when transport
            is already inside cultivation costs, distance/yield inputs are absent,
            or the quantity is non-positive. Scenario profits call this per
            scenario so freight scales with each scenario's marketable output.
            """
            if exempt or transport_in_cultivation or mandi_distance_km is None or marketable_tonnes <= 0:
                return Decimal("0.00"), "none"
            if (
                fuel_row is not None
                and fuel_row.diesel_rate_per_liter > 0
                and vehicle_efficiency_km_per_litre is not None
                and vehicle_capacity_tonnes is not None
            ):
                tc = calculate_transport_cost(
                    one_way_distance_km=float(mandi_distance_km),
                    diesel_price_inr_per_litre=float(fuel_row.diesel_rate_per_liter),
                    quantity_tonnes=float(marketable_tonnes),
                    cultivated_area_ha=float(resolved_ha),
                    vehicle_efficiency_km_per_litre=vehicle_efficiency_km_per_litre,
                    vehicle_capacity_tonnes=vehicle_capacity_tonnes,
                    tolls_inr=tolls_inr,
                    driver_charges_inr=driver_charges_inr,
                    loading_unloading_inr=loading_unloading_inr,
                )
                if tc["status"] == "ESTIMATED" and tc["total_transport_cost_inr"] is not None:
                    return Decimal(str(tc["total_transport_cost_inr"])), (
                        f"fuel-indexed transport ({tc['number_of_trips']} trip(s), "
                        f"diesel ₹{fuel_row.diesel_rate_per_liter:.2f}/L)"
                    )
            return Decimal("0"), "unavailable"

        if exempt:
            assumptions.append("Transportation marked not applicable. No additional freight was charged.")
        elif transport_in_cultivation:
            assumptions.append(
                f"Transportation (₹{cost_breakdown_by_cat['transportation']['total_cost_inr']:,.2f}) is already included "
                "inside cultivation expenses and excluded from additional selling expenses to avoid double-counting."
            )
        elif mandi_distance_km is not None and total_prod_tonnes_dict is not None:
            # Post-harvest freight strictly on marketable tonnes, only when transport wasn't in cultivation costs
            marketable_tonnes = Decimal(str(total_prod_tonnes_dict["expected"])) * (mkt_pct / Decimal("100"))
            freight_cost, freight_model = _post_harvest_freight_inr(marketable_tonnes)
            if freight_model == "unavailable":
                missing_info.append("verified_transport_cost")
                risk_factors.append("Transport cost unavailable. Confirm fuel rate, vehicle and driver details.")
            if freight_cost > 0:
                selling_exp_dec += freight_cost
                selling_exp_notes.append(
                    f"Post-harvest {freight_model} ({mandi_distance_km} km): ₹{float(freight_cost):,.2f}"
                )

        cult_inv_dec = (
            Decimal(str(cost_res["total_investment_inr"]))
            if has_itemized_cost and cost_res.get("total_investment_inr") is not None
            else None
        )

        # Determine overall financial status
        if not unit_compatible:
            overall_status = "unsupported_unit"
        elif "verified_transport_cost" in missing_info or mkt_prod_expected is None or price_info.get("price_status") == "unavailable" or cult_inv_dec is None:
            overall_status = "incomplete_data"
        else:
            overall_status = "complete"

        completeness_status = (
            "unavailable"
            if overall_status != "complete" or cost_coverage_status == "INSUFFICIENT_COSTS"
            else ("partial" if cost_coverage_status == "PARTIAL_COSTS" else "complete")
        )

        expected_rev: Optional[Decimal] = None
        net_profit: Optional[Decimal] = None
        profit_per_acre: Optional[Decimal] = None
        profit_per_ha: Optional[Decimal] = None
        roi_pct: Optional[Decimal] = None
        roi_on_cultivation_inr: Optional[Decimal] = None
        break_even_price: Optional[Decimal] = None
        total_all_costs: Optional[Decimal] = None

        if overall_status == "complete" and mkt_prod_expected is not None and cult_inv_dec is not None:
            price_dec = Decimal(str(price_info["expected_price"]))
            expected_rev = _r2(mkt_prod_expected * price_dec)
            total_all_costs = _r2(cult_inv_dec + selling_exp_dec)
            net_profit = _r2(expected_rev - total_all_costs)
            profit_per_acre = _r2(net_profit / resolved_acres)
            profit_per_ha = _r2(net_profit / resolved_ha)
            # ROI is defined on TOTAL projected expenses (cultivation + selling)
            # so it cannot be inflated by excluded cost categories.
            if total_all_costs > Decimal("0"):
                roi_pct = ((net_profit / total_all_costs) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            if cult_inv_dec > Decimal("0"):
                roi_on_cultivation_inr = ((net_profit / cult_inv_dec) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            if mkt_prod_expected > Decimal("0"):
                break_even_price = _r2(total_all_costs / mkt_prod_expected)

        # Defensible Scenarios (Conservative / Expected / Optimistic)
        # Never invent +/- % ranges when historical price variation or validated forecast interval is absent!
        scenarios_status = "insufficient_historical_data"
        scenarios_out: Optional[Dict[str, Any]] = None
        if (
            overall_status == "complete"
            and total_prod_tonnes_dict is not None
            and cult_inv_dec is not None
            and price_info.get("scenario_price_range") is not None
        ):
            p_range = price_info["scenario_price_range"]
            p_unit = price_info["price_unit"]
            scenarios_built: Dict[str, Any] = {}
            valid_all = True
            for s_key, y_key in (("conservative", "min"), ("expected", "expected"), ("optimistic", "max")):
                t_gross = Decimal(str(total_prod_tonnes_dict[y_key]))
                conv_gross = convert_tonnes_to_price_unit(t_gross, p_unit)
                if conv_gross is None:
                    valid_all = False
                    break
                mkt_qty = (conv_gross * (mkt_pct / Decimal("100"))).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)
                s_price = Decimal(str(p_range[s_key]))
                s_rev = _r2(mkt_qty * s_price)
                # Freight is recomputed per scenario on that scenario's
                # marketable tonnage so costs stay internally consistent.
                s_marketable_tonnes = t_gross * (mkt_pct / Decimal("100"))
                s_freight, _ = _post_harvest_freight_inr(s_marketable_tonnes)
                s_cost = _r2(cult_inv_dec + additional_selling_dec + s_freight)
                s_prof = _r2(s_rev - s_cost)
                s_roi = (
                    float(((s_prof / s_cost) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
                    if s_cost > Decimal("0")
                    else None
                )
                s_roi_cult = (
                    float(((s_prof / cult_inv_dec) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
                    if cult_inv_dec > Decimal("0")
                    else None
                )
                scenarios_built[s_key] = {
                    "yield_tonnes": float(t_gross),
                    "marketable_quantity": float(mkt_qty),
                    "price_per_unit": float(s_price),
                    "expected_revenue_inr": float(s_rev),
                    "total_costs_inr": float(s_cost),
                    "net_profit_inr": float(s_prof),
                    "roi_percentage": s_roi,
                    "roi_on_cultivation_investment_percentage": s_roi_cult,
                }
            if valid_all:
                scenarios_status = "available"
                scenarios_out = scenarios_built

        # Evidence-based confidence classification (strictly governed by weakest link!)
        sub_confs = [
            suit_item["confidence_level"],
            yield_res["confidence_level"],
            cost_res["confidence_level"] if has_itemized_cost else "INSUFFICIENT",
            "INSUFFICIENT" if price_info.get("price_status") == "unavailable" else (
                "HIGH" if price_info.get("forecast_available") or price_info.get("distinct_observation_dates", 0) >= 3 else "MEDIUM"
            ),
        ]
        if overall_status != "complete" or "INSUFFICIENT" in sub_confs:
            overall_confidence = "INSUFFICIENT" if overall_status != "complete" else "LOW"
        elif "LOW" in sub_confs or mkt_assumed:
            overall_confidence = "LOW" if sub_confs.count("LOW") >= 2 else "MEDIUM"
        elif all(c == "HIGH" for c in sub_confs) and not mkt_assumed:
            overall_confidence = "HIGH"
        else:
            overall_confidence = "MEDIUM"

        # Recommendation explanation
        if overall_status == "complete":
            explanation = (
                f"{profile.crop_name} scores {suit_item['suitability_score']}/100 ({suit_item['suitability_grade']}) "
                f"for agro-climatic suitability and projects an expected net profit of ₹{float(net_profit):,.2f} "
                f"(ROI {float(roi_pct) if roi_pct is not None else 'N/A'}%, break-even ₹{float(break_even_price):,.2f}/{price_info['price_unit']}) "
                f"under {overall_confidence} data confidence. "
            )
            if scenarios_status != "available":
                explanation += "Scenario ranges omitted due to insufficient multi-day historical market series."
        else:
            explanation = (
                f"{profile.crop_name} suitability is {suit_item['suitability_score']}/100 ({suit_item['suitability_grade']}), "
                f"but financial projection is {overall_status}: missing {', '.join(missing_info[:4])}."
            )

        return {
            "crop_name": profile.crop_name,
            "crop_id": profile.crop_id,
            "canonical_market_name": profile.canonical_market_name,
            "status": overall_status,
            "suitability_score": suit_item["suitability_score"],
            "suitability_grade": suit_item["suitability_grade"],
            "suitability_confidence": suit_item["confidence_level"],
            "expected_yield_t_ha": expected_t_ha,
            "expected_production_tonnes": total_prod_tonnes_dict["expected"] if total_prod_tonnes_dict else None,
            "yield_unit": "tonnes",
            "marketable_yield_pct": float(mkt_pct),
            "marketable_yield_source": mkt_source,
            "marketable_production_in_price_unit": float(mkt_prod_expected) if mkt_prod_expected is not None else None,
            "production_unit": price_info.get("price_unit") if price_info.get("price_status") != "unavailable" else None,
            "market_price": price_info if price_info.get("price_status") != "unavailable" else None,
            "expected_revenue_inr": float(expected_rev) if expected_rev is not None else None,
            "cultivation_investment_inr": float(cult_inv_dec) if cult_inv_dec is not None else None,
            "additional_selling_expenses_inr": float(_r2(selling_exp_dec)) if overall_status == "complete" else (
                float(_r2(selling_exp_dec)) if selling_exp_dec > 0 else 0.0
            ),
            "selling_expense_notes": selling_exp_notes,
            "transport_included_in_cultivation": transport_in_cultivation,
            "included_transport_inr": cost_breakdown_by_cat["transportation"].get("total_cost_inr")
            if transport_in_cultivation else None,
            "total_costs_inr": float(total_all_costs) if total_all_costs is not None else None,
            "expected_net_profit_inr": float(net_profit) if net_profit is not None else None,
            "profit_per_acre_inr": float(profit_per_acre) if profit_per_acre is not None else None,
            "profit_per_hectare_inr": float(profit_per_ha) if profit_per_ha is not None else None,
            "roi_percentage": float(roi_pct) if roi_pct is not None else None,
            "roi_on_cultivation_investment_percentage": (
                float(roi_on_cultivation_inr) if roi_on_cultivation_inr is not None else None
            ),
            "cost_coverage_status": cost_coverage_status,
            "cost_sources": {row["category"]: row["status"] for row in cost_res["expense_breakdown"]},
            "cost_items_inr": {
                row["category"]: row.get("total_cost_inr")
                for row in cost_res["expense_breakdown"]
                if row["status"] != "NOT_APPLICABLE"
            },
            "cost_coverage": cost_coverage_detail,
            "cost_basis": cost_res.get("cost_basis", "A2"),
            "completeness_status": completeness_status,
            "cost_basis_totals": cost_res.get("cost_basis_totals"),
            "optional_cost_observations": cost_res.get("optional_cost_observations"),
            "environmental_input_provenance": suit_res.get("input_provenance"),
            "break_even_price_per_unit": float(break_even_price) if break_even_price is not None else None,
            "scenarios_status": scenarios_status,
            "scenarios": scenarios_out,
            "official_scale_of_finance_reference": cost_res.get("official_scale_of_finance_reference"),
            "confidence_level": overall_confidence,
            "risk_factors": risk_factors,
            "missing_information": list(dict.fromkeys(missing_info)),
            "data_provenance": {
                "suitability_sources": suit_item.get("evidence_sources", []),
                "observed_yield": _published_yield(db, profile.crop_name, norm_state, norm_district, season),
                "yield_baseline": yield_res.get("baseline_yield_per_ha"),
                "cost_summary": cost_res.get("data_provenance"),
                "price_source": price_info,
            },
            "assumptions": assumptions,
            "explanation": explanation,
            "disclaimer": "Financial projection is scenario-based and not a guaranteed income.",
        }

    def compare_crops(
        self,
        *,
        crops: Optional[List[str]] = None,
        state: str = "Kerala",
        district: str = "Palakkad",
        taluk: Optional[str] = None,
        area_acres: Optional[float] = None,
        area_ha: Optional[float] = None,
        season: Optional[str] = None,
        soil_type: Optional[str] = None,
        soil_ph: Optional[float] = None,
        nitrogen_kg_ha: Optional[float] = None,
        phosphorus_kg_ha: Optional[float] = None,
        potassium_kg_ha: Optional[float] = None,
        organic_carbon_pct: Optional[float] = None,
        drainage: Optional[str] = None,
        irrigation_available: Optional[bool] = None,
        water_source: Optional[str] = None,
        rainfall_mm: Optional[float] = None,
        temperature_c: Optional[float] = None,
        humidity_pct: Optional[float] = None,
        use_regional_soil_estimate: bool = False,
        soil_data_quality: Optional[str] = None,
        soil_source_label: Optional[str] = None,
        soil_evidence_type: Optional[str] = None,
        soil_observation_date: Optional[str] = None,
        soil_retrieved_at: Optional[str] = None,
        soil_geographic_scope: Optional[str] = None,
        soil_confidence: Optional[str] = None,
        soil_limitations: Optional[List[str]] = None,
        field_provenance: Optional[Dict[str, str]] = None,
        farmer_costs_by_crop: Optional[Dict[str, List[Dict[str, Any]]]] = None,
        allow_scale_of_finance_estimates: bool = False,
        preferred_market: Optional[str] = None,
        mandi_distance_km: Optional[float] = None,
        vehicle_efficiency_km_per_litre: Optional[float] = None,
        vehicle_capacity_tonnes: Optional[float] = None,
        tolls_inr: float = 0.0,
        driver_charges_inr: float = 0.0,
        loading_unloading_inr: float = 0.0,
        farmer_prices_by_crop: Optional[Dict[str, Dict[str, Any]]] = None,
        marketable_yield_pct: Optional[float] = None,
        additional_selling_cost_inr: float = 0.0,
        additional_selling_costs_by_crop: Optional[Dict[str, float]] = None,
        allow_validated_forecast: bool = False,
        cost_basis: Optional[str] = None,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        """
        Compares all requested/supported crops and separates complete ranked financial results
        from incomplete/excluded options. Never ranks incomplete data as valid financial winners.
        """
        target_crops = crops or [p.crop_name for p in agricultural_data_service.list_supported_crops()]
        # Normalize + deduplicate case/whitespace variants of the same crop so a
        # repeated name cannot be evaluated (and counted) twice.
        _seen: set = set()
        _deduped: List[str] = []
        for _c in target_crops:
            _key = (_c or "").strip().lower()
            if _key and _key not in _seen:
                _seen.add(_key)
                _deduped.append(_c.strip())
        target_crops = _deduped
        costs_map = {k.strip().lower(): v for k, v in (farmer_costs_by_crop or {}).items()}
        prices_map = {k.strip().lower(): v for k, v in (farmer_prices_by_crop or {}).items()}
        selling_map = {k.strip().lower(): v for k, v in (additional_selling_costs_by_crop or {}).items()}

        complete_results: List[Dict[str, Any]] = []
        incomplete_results: List[Dict[str, Any]] = []

        for c_name in target_crops:
            c_key = c_name.strip().lower()
            p_override = prices_map.get(c_key) or {}
            res = self.evaluate_crop_financials(
                crop_name=c_name,
                state=state,
                district=district,
                taluk=taluk,
                area_acres=area_acres,
                area_ha=area_ha,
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
                use_regional_soil_estimate=use_regional_soil_estimate,
                soil_data_quality=soil_data_quality,
                soil_source_label=soil_source_label,
                soil_evidence_type=soil_evidence_type,
                soil_observation_date=soil_observation_date,
                soil_retrieved_at=soil_retrieved_at,
                soil_geographic_scope=soil_geographic_scope,
                soil_confidence=soil_confidence,
                soil_limitations=soil_limitations,
                field_provenance=field_provenance,
                farmer_costs=costs_map.get(c_key),
                allow_scale_of_finance_estimates=allow_scale_of_finance_estimates,
                preferred_market=preferred_market,
                mandi_distance_km=mandi_distance_km,
                farmer_price_per_unit=p_override.get("price"),
                farmer_price_unit=p_override.get("unit", "quintal"),
                marketable_yield_pct=marketable_yield_pct,
                additional_selling_cost_inr=(
                    selling_map.get(c_key, additional_selling_cost_inr)
                    if selling_map else additional_selling_cost_inr
                ),
                allow_validated_forecast=allow_validated_forecast,
                cost_basis=cost_basis,
                db=db,
            )
            if res["status"] == "complete":
                complete_results.append(res)
            else:
                incomplete_results.append(res)

        # Rank complete crops by expected net profit descending, with confidence tie-breaker
        conf_order = {"HIGH": 3, "MEDIUM": 2, "LOW": 1, "INSUFFICIENT": 0}
        complete_results.sort(
            key=lambda x: (x["expected_net_profit_inr"], conf_order.get(x["confidence_level"], 0)),
            reverse=True,
        )
        for idx, item in enumerate(complete_results, start=1):
            item["financial_rank"] = idx

        # Recommendation logic: never endorse a LOW-confidence option solely on max profit without caution
        recommended = None
        recommendation_note = "No crops had complete market price, yield, and cultivation cost data for reliable ranking."
        if complete_results:
            reliable = [r for r in complete_results if is_reliable_financial_projection(r)]
            top_profit = complete_results[0]
            if reliable:
                chosen = reliable[0]
                recommended = {
                    "crop_name": chosen["crop_name"],
                    "financial_rank": chosen["financial_rank"],
                    "expected_net_profit_inr": chosen["expected_net_profit_inr"],
                    "roi_percentage": chosen["roi_percentage"],
                    "suitability_score": chosen["suitability_score"],
                    "confidence_level": chosen["confidence_level"],
                }
                if chosen["crop_id"] != top_profit["crop_id"]:
                    recommendation_note = (
                        f"Recommending {chosen['crop_name']} (₹{chosen['expected_net_profit_inr']:,.2f}, "
                        f"{chosen['confidence_level']} confidence) over higher raw profit {top_profit['crop_name']} "
                        f"whose confidence is {top_profit['confidence_level']}."
                    )
                else:
                    recommendation_note = (
                        f"Top ranked crop is {chosen['crop_name']} with expected net profit ₹{chosen['expected_net_profit_inr']:,.2f}, "
                        f"suitability {chosen['suitability_score']}/100 ({chosen['suitability_grade']}), and {chosen['confidence_level']} confidence."
                    )
            else:
                # No reliable projection exists: never promote an unreliable
                # crop as "the recommendation". The best-available figure stays
                # visible via ranking/partial estimates and the caution note.
                recommended = None
                recommendation_note = (
                    "CAUTION: No complete option currently meets the reliability bar "
                    "(HIGH/MEDIUM confidence AND all cost categories accounted for); "
                    f"{top_profit['crop_name']} ranks #1 purely on available inputs "
                    f"(₹{top_profit['expected_net_profit_inr']:,.2f}, "
                    f"{top_profit.get('cost_coverage_status', 'UNKNOWN_COSTS')}, "
                    f"{top_profit['confidence_level']} confidence) but is NOT a "
                    "reliable recommendation. "
                    "Supply verified soil/cost/price data before committing capital."
                )

        resolved_ac = area_acres if area_acres is not None else round(float(Decimal(str(area_ha)) * ACRES_PER_HECTARE), 4)
        resolved_ha = area_ha if area_ha is not None else round(float(Decimal(str(area_acres)) / ACRES_PER_HECTARE), 4)

        return {
            "state": normalize_state_name(state) if state else "Kerala",
            "district": normalize_district_name(district) if district else "Palakkad",
            "cost_basis": (cost_basis or "A2").strip().upper(),
            "farm_area": {"acres": resolved_ac, "hectares": resolved_ha},
            "season": season,
            "preferred_market": preferred_market,
            "complete_count": len(complete_results),
            "incomplete_count": len(incomplete_results),
            "recommended_option": recommended,
            "recommendation_summary": recommendation_note,
            "ranked_crops": complete_results,
            "incomplete_or_excluded_crops": incomplete_results,
            "disclaimer": "Scenario-based decision support only — not a guaranteed profit or market price.",
        }


financial_decision_service = FinancialDecisionService()

