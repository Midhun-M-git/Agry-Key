"""Market Price Forecasting Orchestrator, Version Registry, and Uncertainty Calibration."""

from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Any, Dict, List, Optional
import numpy as np
from sqlalchemy import case
from sqlalchemy.orm import Session

from app.intelligence.constants import DataQuality
from app.intelligence.evaluation.backtesting import walk_forward_backtest
from app.intelligence.forecasting.models import MODEL_REGISTRY
from app.intelligence.processing.evidence import today_ist
from app.intelligence.processing.feature_builder import (
    _advance_period,
    build_causal_features,
    load_market_series,
    load_weather_series_for_district,
)
from app.models.forecasting import ForecastModelVersion, PriceForecastHistory

UNCERTAINTY_DISCLAIMER = "Prediction interval — not a guaranteed minimum or maximum selling price."

# Promotion floors (H5): a model may be promoted only with sufficient
# walk-forward evidence, regardless of caller. Six folds is the production
# minimum already recommended in docs/M6_1_AGRICULTURAL_DATA_READINESS_AUDIT.md
# §10.2 (>= 6-12 folds); 24 observations matches the monthly readiness gate.
MIN_PROMOTION_FOLDS = 6
MIN_PROMOTION_OBSERVATIONS = 24
BASELINE_MODEL_NAMES = ("naive", "seasonal_naive")


def _weather_dataset_hash(weather_df) -> str:
    """Hash the weather inputs actually loaded for a training/serving run.

    Weather is an XGBoost input, so a weather change must be able to
    invalidate an artifact even when prices are unchanged (M8). Empty-input
    hash is stable so weather-free evaluations remain comparable.
    """
    columns = ["rainfall_mm", "temp_mean_c", "et0_evapotranspiration_mm", "soil_moisture_0_to_7cm"]
    if weather_df is None or len(weather_df) == 0 or "observation_date" not in getattr(weather_df, "columns", []):
        return hashlib.sha256(b"weather:empty").hexdigest()
    rows = []
    for _, row in weather_df.sort_values("observation_date").iterrows():
        def _v(col):
            if col not in weather_df.columns:
                return None
            val = row[col]
            return None if val is None or (isinstance(val, float) and math.isnan(val)) else round(float(val), 4)
        rows.append([str(row["observation_date"])[:10]] + [_v(c) for c in columns])
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("utf-8")).hexdigest()


class MarketPriceForecasterService:
    """Evaluates, versions, and executes calibrated multi-horizon market price forecasts."""

    @staticmethod
    def _unavailable_response(
        commodity: str,
        district: str,
        market: str = "ALL",
        frequency: str = "monthly",
        horizon: int = 6,
        reason: str = "Insufficient validated historical data for forecasting.",
    ) -> Dict[str, Any]:
        return {
            "status": "unavailable",
            "reason": reason,
            "commodity": commodity,
            "district": district,
            "market": market,
            "frequency": frequency,
            "expected_price": None,
            "lower_prediction_bound": None,
            "upper_prediction_bound": None,
            "price_unit": None,
            "harvest_date": None,
            "forecast_horizon_months": horizon if frequency == "monthly" else None,
            "forecast_horizon_periods": horizon,
            "model_name": None,
            "model_version": None,
            "validation_mae": None,
            "validation_rmse": None,
            "validation_mape": None,
            "validation_smape": None,
            "validation_bias": None,
            "directional_accuracy": None,
            "interval_coverage": None,
            "mean_interval_width": None,
            "winkler_score": None,
            "common_evaluation_origins": None,
            "backtest_folds": None,
            "training_start_date": None,
            "training_end_date": None,
            "interval_width": None,
            "available_date": None,
            "explanation": None,
            "data_quality": DataQuality.UNAVAILABLE.value,
            "disclaimer": UNCERTAINTY_DISCLAIMER,
        }

    def evaluate_and_register_models(
        self,
        db: Session,
        commodity: str,
        district: str,
        market: Optional[str] = None,
        price_unit: Optional[str] = None,
        frequency: str = "monthly",
        horizon: int = 1,
        candidate_models: Optional[List[str]] = None,
        include_flagged: bool = False,
    ) -> Dict[str, Any]:
        """
        Runs chronological walk-forward validation and stores model versions + metrics in DB.
        Models are registered as VALIDATED or REJECTED (never auto-PROMOTED without explicit approval).
        """
        bundle = load_market_series(
            db=db,
            commodity=commodity,
            district=district,
            market=market,
            price_unit=price_unit,
            frequency=frequency,
            include_flagged=include_flagged,
        )
        if bundle is None:
            return {
                "status": "unavailable",
                "reason": "No validated historical price observations found for this commodity and district.",
                "models_registered": [],
            }

        weather_df = load_weather_series_for_district(db, district)
        bt = walk_forward_backtest(
            bundle=bundle,
            weather_df=weather_df,
            horizon=horizon,
            candidate_models=candidate_models,
        )
        if bt["status"] == "unavailable":
            return {
                "status": "unavailable",
                "reason": bt["reason"],
                "observed_count": bt["observed_count"],
                "models_registered": [],
            }

        version_stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        registered = []
        base_mae = bt.get("baseline_mae")
        base_rmse = bt.get("baseline_rmse")

        for m_name, res in bt["results"].items():
            if res["status"] != "EVALUATED":
                continue

            passed = bool(res["passed_validation_gate"])
            dep_status = "VALIDATED" if passed else "REJECTED"
            model_ver = f"v2-{m_name}-{frequency}-h{horizon}-{version_stamp}"

            params_payload = {
                "residuals": res["residuals"],
                "best_baseline": bt.get("best_baseline"),
                "weather_dataset_hash": _weather_dataset_hash(weather_df),
                "common_evaluation_origins": bt.get("common_evaluation_origins"),
                "mean_interval_width": res.get("mean_interval_width"),
                "winkler_score": res.get("winkler_score"),
            }
            mv = ForecastModelVersion(
                model_name=m_name,
                model_version=model_ver,
                commodity_name=bundle.commodity_name,
                district=bundle.district,
                market_name=bundle.market_name,
                price_unit=bundle.price_unit,
                frequency=frequency,
                horizon=horizon,
                training_start_date=bundle.start_date,
                training_end_date=bundle.end_date,
                training_dataset_hash=bundle.dataset_hash,
                observation_count=bundle.observed_count,
                features_used_json=json.dumps(res["features_used"]),
                training_parameters_json=json.dumps(params_payload),
                validation_method="chronological_walk_forward",
                backtest_folds=res["backtest_folds"],
                mae=res["mae"],
                rmse=res["rmse"],
                mape=res["mape"],
                smape=res["smape"],
                bias=res["bias"],
                directional_accuracy=res["directional_accuracy"],
                interval_coverage=res["interval_coverage"],
                baseline_mae=base_mae,
                baseline_rmse=base_rmse,
                passed_validation_gate=passed,
                gate_notes=res["gate_notes"],
                deployment_status=dep_status,
            )
            db.add(mv)
            db.flush()
            registered.append({
                "id": mv.id,
                "model_name": mv.model_name,
                "model_version": mv.model_version,
                "deployment_status": mv.deployment_status,
                "passed_validation_gate": mv.passed_validation_gate,
                "backtest_folds": mv.backtest_folds,
                "mae": mv.mae,
                "rmse": mv.rmse,
                "mape": mv.mape,
                "smape": mv.smape,
                "bias": mv.bias,
                "directional_accuracy": mv.directional_accuracy,
                "interval_coverage": mv.interval_coverage,
                "mean_interval_width": res.get("mean_interval_width"),
                "winkler_score": res.get("winkler_score"),
                "gate_notes": mv.gate_notes,
            })

        db.commit()
        return {
            "status": "evaluated",
            "commodity": bundle.commodity_name,
            "district": bundle.district,
            "market": bundle.market_name,
            "price_unit": bundle.price_unit,
            "frequency": frequency,
            "horizon": horizon,
            "observed_count": bundle.observed_count,
            "missing_ratio": bundle.missing_ratio,
            "best_baseline": bt.get("best_baseline"),
            "selected_candidate_model": bt.get("selected_model"),
            "models_registered": registered,
        }

    def promote_model_version(self, db: Session, model_version_id: int) -> ForecastModelVersion:
        """
        Explicitly promotes a VALIDATED model version that passed validation gates,
        archiving any previously promoted model for the same scope for rollback safety.
        """
        mv = db.query(ForecastModelVersion).filter(ForecastModelVersion.id == model_version_id).first()
        if not mv:
            raise ValueError(f"Model version id={model_version_id} not found.")
        if not mv.passed_validation_gate or mv.deployment_status == "REJECTED":
            raise ValueError("Cannot promote a model that failed the validation gate.")
        # H5: promotion-time evidence floors, enforced here (not only in
        # callers) so no code path can promote on thin or legacy evidence.
        if not mv.training_dataset_hash:
            raise ValueError(
                "Cannot promote a model version without a training dataset hash; "
                "re-run evaluation so the artifact is bound to its training data."
            )
        if (mv.backtest_folds or 0) < MIN_PROMOTION_FOLDS:
            raise ValueError(
                f"Cannot promote: only {mv.backtest_folds or 0} walk-forward folds "
                f"(minimum {MIN_PROMOTION_FOLDS} required). Run a longer evaluation first."
            )
        if (mv.observation_count or 0) < MIN_PROMOTION_OBSERVATIONS:
            raise ValueError(
                f"Cannot promote: only {mv.observation_count or 0} training observations "
                f"(minimum {MIN_PROMOTION_OBSERVATIONS} required)."
            )
        if mv.model_name not in BASELINE_MODEL_NAMES:
            if mv.rmse is None or mv.baseline_rmse is None or not mv.rmse < mv.baseline_rmse:
                raise ValueError(
                    "Cannot promote: model RMSE does not strictly beat the best baseline RMSE; "
                    "promotion requires comparative evidence on identical evaluation windows."
                )
            if mv.mae is not None and mv.baseline_mae is not None and mv.mae > mv.baseline_mae:
                raise ValueError(
                    "Cannot promote: model MAE is worse than the best baseline MAE; "
                    "promotion requires comparative evidence on identical evaluation windows."
                )

        prior_promoted = (
            db.query(ForecastModelVersion)
            .filter(
                ForecastModelVersion.commodity_name == mv.commodity_name,
                ForecastModelVersion.district == mv.district,
                ForecastModelVersion.market_name == mv.market_name,
                ForecastModelVersion.price_unit == mv.price_unit,
                ForecastModelVersion.frequency == mv.frequency,
                ForecastModelVersion.horizon == mv.horizon,
                ForecastModelVersion.deployment_status == "PROMOTED",
                ForecastModelVersion.id != mv.id,
            )
            .all()
        )
        for old in prior_promoted:
            old.deployment_status = "ARCHIVED"

        mv.deployment_status = "PROMOTED"
        db.commit()
        db.refresh(mv)
        return mv

    def forecast_harvest_price(
        self,
        db: Session,
        commodity: str,
        district: str,
        market: Optional[str] = None,
        price_unit: Optional[str] = None,
        frequency: str = "monthly",
        horizon: int = 6,
        allow_validated_candidate: bool = False,
        persist_history: bool = True,
    ) -> Dict[str, Any]:
        """
        Generates a calibrated forecast for target harvest date using a PROMOTED
        (or optionally VALIDATED candidate) model. Fails closed if unavailable.
        """
        bundle = load_market_series(
            db=db,
            commodity=commodity,
            district=district,
            market=market,
            price_unit=price_unit,
            frequency=frequency,
        )
        target_market = bundle.market_name if bundle else (market or "ALL")

        if bundle is None or bundle.observed_count < 4:
            return self._unavailable_response(
                commodity=commodity,
                district=district,
                market=target_market,
                frequency=frequency,
                horizon=horizon,
                reason="Insufficient historical price observations for harvest-date forecasting.",
            )

        allowed_statuses = ["PROMOTED"]
        if allow_validated_candidate:
            allowed_statuses.append("VALIDATED")

        mv = (
            db.query(ForecastModelVersion)
            .filter(
                ForecastModelVersion.commodity_name == bundle.commodity_name,
                ForecastModelVersion.district == bundle.district,
                ForecastModelVersion.market_name == bundle.market_name,
                ForecastModelVersion.price_unit == bundle.price_unit,
                ForecastModelVersion.frequency == frequency,
                ForecastModelVersion.horizon == horizon,
                ForecastModelVersion.passed_validation_gate.is_(True),
                ForecastModelVersion.deployment_status.in_(allowed_statuses),
            )
            .order_by(
                case((ForecastModelVersion.training_dataset_hash == bundle.dataset_hash, 0), else_=1),
                case((ForecastModelVersion.deployment_status == "PROMOTED", 0), else_=1),
                ForecastModelVersion.rmse.asc(),
                ForecastModelVersion.mae.asc(),
                ForecastModelVersion.created_at.desc(),
            )
            .first()
        )
        if mv is None:
            return self._unavailable_response(
                commodity=bundle.commodity_name,
                district=bundle.district,
                market=bundle.market_name,
                frequency=frequency,
                horizon=horizon,
                reason="No validated/promoted forecast model available for this commodity, market, and horizon.",
            )

        forecaster = MODEL_REGISTRY.get(mv.model_name)
        if forecaster is None:
            return self._unavailable_response(
                commodity=bundle.commodity_name,
                district=bundle.district,
                market=bundle.market_name,
                frequency=frequency,
                horizon=horizon,
                reason=f"Registered model '{mv.model_name}' implementation missing.",
            )

        weather_df = load_weather_series_for_district(db, district)

        # H4/M8: reject stale/mismatched artifacts at prediction time. Every
        # version produced by evaluate_and_register_models carries the hash
        # of the exact training inputs; if the current bundle differs, the
        # stored metrics/intervals no longer describe this artifact. Legacy
        # versions without a hash are served with an explicit limitation
        # (new promotions require a hash — see promote_model_version).
        model_params: Dict[str, Any] = {}
        if mv.training_parameters_json:
            try:
                model_params = json.loads(mv.training_parameters_json)
            except Exception:
                model_params = {}
        if mv.training_dataset_hash and mv.training_dataset_hash != bundle.dataset_hash:
            return self._unavailable_response(
                commodity=bundle.commodity_name,
                district=bundle.district,
                market=bundle.market_name,
                frequency=frequency,
                horizon=horizon,
                reason=(
                    "Stale model artifact: the training dataset has changed since this "
                    "model version was evaluated. Re-run backtesting and publish a "
                    "reviewed model before forecasting."
                ),
            )
        stored_weather_hash = model_params.get("weather_dataset_hash")
        if (
            mv.model_name in ("xgboost", "ensemble")
            and stored_weather_hash
            and stored_weather_hash != _weather_dataset_hash(weather_df)
        ):
            return self._unavailable_response(
                commodity=bundle.commodity_name,
                district=bundle.district,
                market=bundle.market_name,
                frequency=frequency,
                horizon=horizon,
                reason=(
                    "Stale model artifact: weather inputs have changed since this "
                    "model version was evaluated. Re-run backtesting and publish a "
                    "reviewed model before forecasting."
                ),
            )

        feat_df = build_causal_features(
            series_df=bundle.series_df,
            frequency=frequency,
            horizon=horizon,
            weather_df=weather_df,
        )
        origin_row = feat_df.iloc[-1]
        origin_date = origin_row["origin_date"]
        target_date = _advance_period(origin_date, frequency, horizon)
        today = today_ist()
        if origin_date > today or target_date <= today or _advance_period(origin_date, frequency, 2) <= today:
            return self._unavailable_response(
                commodity=bundle.commodity_name, district=bundle.district, market=bundle.market_name,
                frequency=frequency, horizon=horizon,
                reason="Forecast requires a recent observed origin and a future target.",
            )
        available_date = min(today, origin_row.get("available_date", origin_date))
        if "target_available_date" in feat_df.columns and "available_date" in feat_df.columns:
            train_feat_slice = feat_df[feat_df["target_available_date"] <= available_date]
        else:
            train_feat_slice = feat_df[feat_df["target_date"] <= origin_date]

        expected_val = forecaster.fit_predict(
            series_df=bundle.series_df,
            train_features_df=train_feat_slice,
            origin_feature_row=origin_row,
            frequency=frequency,
            horizon=horizon,
        )
        if expected_val is None or not math.isfinite(expected_val) or expected_val <= 0:
            return self._unavailable_response(
                commodity=bundle.commodity_name,
                district=bundle.district,
                market=bundle.market_name,
                frequency=frequency,
                horizon=horizon,
                reason="Forecast model could not produce a finite prediction from recent observations.",
            )

        # Optional model explanation (XGBoost only). Never let explanation
        # failures break forecasting; the method label distinguishes exact
        # SHAP values from the labelled gain-importance fallback.
        explanation: Optional[Dict[str, Any]] = None
        if mv.model_name == "xgboost":
            try:
                explain_fn = getattr(forecaster, "explain_prediction", None)
                if explain_fn is not None:
                    explanation = explain_fn(
                        series_df=bundle.series_df,
                        train_features_df=train_feat_slice,
                        origin_feature_row=origin_row,
                        frequency=frequency,
                        horizon=horizon,
                    )
            except Exception:
                explanation = {"status": "unavailable", "method": None, "prediction": None,
                               "top_positive": [], "top_negative": [], "top_features": []}

        # Calibrate uncertainty interval from walk-forward residuals stored with model version
        residuals: List[float] = []
        try:
            residuals = [float(x) for x in model_params.get("residuals", []) if np.isfinite(float(x))]
        except Exception:
            residuals = []

        if len(residuals) >= 3:
            res_arr = np.asarray(residuals, dtype=float)
            q_lo = float(np.quantile(res_arr, 0.10))
            q_hi = float(np.quantile(res_arr, 0.90))
            if (q_hi - q_lo) <= 0 and mv.rmse:
                q_lo, q_hi = -1.28 * mv.rmse, 1.28 * mv.rmse
            lower_bound = max(0.0, round(expected_val + q_lo, 2))
            upper_bound = max(lower_bound, round(expected_val + q_hi, 2))
        elif mv.rmse is not None and mv.rmse > 0:
            lower_bound = max(0.0, round(expected_val - 1.28 * mv.rmse, 2))
            upper_bound = round(expected_val + 1.28 * mv.rmse, 2)
        else:
            lower_bound, upper_bound = None, None

        expected_rounded = round(float(expected_val), 2)
        limitations = []
        if origin_row.get("available_date", origin_date) > today:
            limitations.append("The latest price is a partial-period average and can still change.")
        confidence = None
        if lower_bound is not None and mv.interval_coverage is not None and 0 <= mv.interval_coverage <= 100:
            confidence = round(mv.interval_coverage / 100, 4)
            limitations.append("Confidence reflects historical walk-forward interval coverage only.")
        elif lower_bound is not None:
            limitations.append("Historical interval coverage is unavailable.")
        if not mv.training_dataset_hash:
            limitations.append("Legacy model version without a training dataset hash; freshness cannot be verified.")
        if bundle.missing_ratio > 0:
            limitations.append(f"Historical series has {bundle.missing_ratio * 100:.1f}% missing calendar periods.")
        if mv.backtest_folds < 6:
            limitations.append(f"Limited walk-forward validation folds ({mv.backtest_folds}).")

        if persist_history:
            hist_row = PriceForecastHistory(
                model_version_id=mv.id,
                commodity_name=bundle.commodity_name,
                district=bundle.district,
                market_name=bundle.market_name,
                price_unit=bundle.price_unit,
                frequency=frequency,
                horizon=horizon,
                origin_date=origin_date,
                target_date=target_date,
                expected_price=expected_rounded,
                lower_prediction_bound=lower_bound,
                upper_prediction_bound=upper_bound,
                confidence_level=confidence if confidence is not None else 0.0,
                data_quality=DataQuality.ESTIMATED.value,
                status="AVAILABLE",
                limitations_json=json.dumps(limitations) if limitations else None,
            )
            db.add(hist_row)
            db.commit()

        return {
            "status": "available",
            "commodity": bundle.commodity_name,
            "district": bundle.district,
            "market": bundle.market_name,
            "frequency": frequency,
            "origin_date": origin_date.isoformat(),
            "harvest_date": target_date.isoformat(),
            "forecast_horizon_months": horizon if frequency == "monthly" else None,
            "forecast_horizon_periods": horizon,
            "expected_price": expected_rounded,
            "lower_prediction_bound": lower_bound,
            "upper_prediction_bound": upper_bound,
            "confidence_level": confidence,
            "price_unit": bundle.price_unit,
            "model_name": mv.model_name,
            "model_version": mv.model_version,
            "deployment_status": mv.deployment_status,
            "validation_mae": mv.mae,
            "validation_rmse": mv.rmse,
            "validation_mape": mv.mape,
            "validation_smape": mv.smape,
            "validation_bias": mv.bias,
            "directional_accuracy": mv.directional_accuracy,
            "interval_coverage": mv.interval_coverage,
            "mean_interval_width": model_params.get("mean_interval_width"),
            "winkler_score": model_params.get("winkler_score"),
            "common_evaluation_origins": model_params.get("common_evaluation_origins"),
            "backtest_folds": mv.backtest_folds,
            "training_start_date": mv.training_start_date.isoformat() if mv.training_start_date else None,
            "training_end_date": mv.training_end_date.isoformat() if mv.training_end_date else None,
            "interval_width": (
                round(float(upper_bound) - float(lower_bound), 2)
                if lower_bound is not None and upper_bound is not None else None
            ),
            "available_date": available_date.isoformat(),
            "explanation": explanation,
            "data_quality": DataQuality.ESTIMATED.value,
            "limitations": limitations,
            "disclaimer": UNCERTAINTY_DISCLAIMER,
        }


price_forecaster_service = MarketPriceForecasterService()

