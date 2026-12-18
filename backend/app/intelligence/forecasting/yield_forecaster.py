"""Separate Supervised Crop Yield Regression Engine with Fold-Specific Sklearn Pipelines."""

from dataclasses import dataclass, field
from datetime import date
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

try:
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler
except ImportError:
    ColumnTransformer = None
    RandomForestRegressor = None
    SimpleImputer = None
    Ridge = None
    Pipeline = None
    OneHotEncoder = None
    StandardScaler = None

try:
    from xgboost import XGBRegressor
except ImportError:
    XGBRegressor = None

from app.intelligence.constants import ValidationStatus
from app.intelligence.evaluation.model_metrics import compute_forecast_metrics
from app.intelligence.ingestion.soil_ingestor import soil_ingestor
from app.intelligence.processing.normalizer import normalize_commodity_name, normalize_district_name
from app.models.climate import WeatherObservation
from app.models.economics import DistrictCropProduction

MIN_YIELD_TRAINING_ROWS = 10
MIN_YIELD_BACKTEST_FOLDS = 3

NUMERIC_YIELD_FEATURES = [
    "cultivated_area_ha",
    "lag_yield_t_ha",
    "year_num",
    "soil_ph",
    "soil_oc_pct",
    "soil_available_n_kg_ha",
    "soil_total_n_cg_kg",
    "soil_p_kg_ha",
    "soil_k_kg_ha",
    "weather_rain_7d",
    "weather_rain_30d",
    "weather_rain_60d",
    "weather_rain_90d",
    "weather_temp_mean_30d",
    "weather_temp_anomaly_30d",
    "weather_et0_mean_30d",
    "weather_soil_moisture_14d",
]

CATEGORICAL_YIELD_FEATURES = [
    "crop_name",
    "district",
    "season",
    "soil_texture",
    "soil_source_classification",
]


@dataclass
class YieldBacktestResult:
    model_name: str
    status: str  # "EVALUATED" | "INSUFFICIENT_DATA"
    folds: int = 0
    mae: Optional[float] = None
    rmse: Optional[float] = None
    baseline_mae: Optional[float] = None
    baseline_rmse: Optional[float] = None
    passed_validation_gate: bool = False
    residuals: List[float] = field(default_factory=list)
    gate_notes: str = ""


def _build_preprocessor(numeric_cols: List[str], categorical_cols: List[str]) -> Any:
    """Builds a fresh, unfitted ColumnTransformer for fold-specific preprocessing."""
    if ColumnTransformer is None:
        return None
    num_pipe = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("scaler", StandardScaler()),
    ])
    cat_pipe = Pipeline([
        ("imputer", SimpleImputer(strategy="most_frequent")),
        ("encoder", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
    ])
    return ColumnTransformer(
        transformers=[
            ("num", num_pipe, numeric_cols),
            ("cat", cat_pipe, categorical_cols),
        ],
        remainder="drop",
    )


def _season_cutoff_date(year_num: int, season: str) -> date:
    s = (season or "").upper()
    if "VIRIPPU" in s or "KHARIF" in s:
        return date(year_num, 9, 30)
    if "MUNDAKAN" in s or "RABI" in s:
        return date(year_num + 1, 1, 31)
    if "PUNCHA" in s or "SUMMER" in s:
        return date(year_num + 1, 4, 30)
    return date(year_num, 12, 31)


class YieldForecaster:
    """
    Supervised yield regression (tonnes/ha) trained strictly on verified DistrictCropProduction
    + causal historical weather + soil provenance, using fold-specific sklearn Pipelines.
    """

    def load_yield_dataframe(
        self,
        db: Session,
        crop_name: str,
        district: Optional[str] = None,
    ) -> pd.DataFrame:
        norm_crop = normalize_commodity_name(crop_name)
        q = db.query(DistrictCropProduction).filter(
            DistrictCropProduction.crop_name.ilike(norm_crop),
            DistrictCropProduction.validation_status == ValidationStatus.VALID.value,
            DistrictCropProduction.publication_date <= date.today(),
        )
        if district:
            q = q.filter(DistrictCropProduction.district.ilike(normalize_district_name(district)))

        rows = q.order_by(DistrictCropProduction.agricultural_year.asc()).all()
        if not rows:
            return pd.DataFrame()

        # Preload historical weather per district once
        weather_cache: Dict[str, pd.DataFrame] = {}
        soil_cache: Dict[str, Dict[str, Any]] = {}

        records = []
        for r in rows:
            yr_str = str(r.agricultural_year).split("-")[0].strip()
            try:
                yr_num = int(yr_str)
            except ValueError:
                continue
            if yr_num < 1900 or yr_num > date.today().year:
                continue

            dist = r.district
            if dist not in soil_cache:
                soil_cache[dist] = soil_ingestor.resolve_soil_with_provenance(
                    db, state=r.state, district=dist, allow_remote_soilgrids=False
                )
            soil = soil_cache[dist]

            if dist not in weather_cache:
                w_rows = (
                    db.query(WeatherObservation)
                    .filter(
                        WeatherObservation.district.ilike(dist),
                        WeatherObservation.observation_type == "HISTORICAL_DAILY",
                        WeatherObservation.validation_status == ValidationStatus.VALID.value,
                        WeatherObservation.observation_date < date.today(),
                    )
                    .order_by(WeatherObservation.observation_date.asc())
                    .all()
                )
                weather_cache[dist] = pd.DataFrame([
                    {
                        "observation_date": pd.Timestamp(w.observation_date),
                        "rainfall_mm": float(w.rainfall_mm) if w.rainfall_mm is not None else np.nan,
                        "temp_mean_c": float(w.temp_mean_c) if w.temp_mean_c is not None else np.nan,
                        "et0_evapotranspiration_mm": float(w.et0_evapotranspiration_mm) if w.et0_evapotranspiration_mm is not None else np.nan,
                        "soil_moisture_0_to_7cm": float(w.soil_moisture_0_to_7cm) if w.soil_moisture_0_to_7cm is not None else np.nan,
                    }
                    for w in w_rows
                ]) if w_rows else pd.DataFrame()

            w_df = weather_cache[dist]
            cutoff = pd.Timestamp(min(r.publication_date, _season_cutoff_date(yr_num, r.season)))
            r7 = r30 = r60 = r90 = t30 = t_anom = e30 = sm14 = np.nan
            if not w_df.empty:
                sub7 = w_df[(w_df["observation_date"] > cutoff - pd.Timedelta(days=7)) & (w_df["observation_date"] <= cutoff)]
                sub14 = w_df[(w_df["observation_date"] > cutoff - pd.Timedelta(days=14)) & (w_df["observation_date"] <= cutoff)]
                sub30 = w_df[(w_df["observation_date"] > cutoff - pd.Timedelta(days=30)) & (w_df["observation_date"] <= cutoff)]
                sub60 = w_df[(w_df["observation_date"] > cutoff - pd.Timedelta(days=60)) & (w_df["observation_date"] <= cutoff)]
                sub90 = w_df[(w_df["observation_date"] > cutoff - pd.Timedelta(days=90)) & (w_df["observation_date"] <= cutoff)]
                prior = w_df[w_df["observation_date"] <= cutoff]

                if not sub7.empty and sub7["rainfall_mm"].notna().any():
                    r7 = float(sub7["rainfall_mm"].sum())
                if not sub30.empty and sub30["rainfall_mm"].notna().any():
                    r30 = float(sub30["rainfall_mm"].sum())
                if not sub60.empty and sub60["rainfall_mm"].notna().any():
                    r60 = float(sub60["rainfall_mm"].sum())
                if not sub90.empty and sub90["rainfall_mm"].notna().any():
                    r90 = float(sub90["rainfall_mm"].sum())
                if not sub30.empty and sub30["temp_mean_c"].notna().any():
                    t30 = float(sub30["temp_mean_c"].mean())
                    if not prior.empty and prior["temp_mean_c"].notna().any():
                        t_anom = t30 - float(prior["temp_mean_c"].mean())
                if not sub30.empty and sub30["et0_evapotranspiration_mm"].notna().any():
                    e30 = float(sub30["et0_evapotranspiration_mm"].mean())
                if not sub14.empty and sub14["soil_moisture_0_to_7cm"].notna().any():
                    sm14 = float(sub14["soil_moisture_0_to_7cm"].mean())

            records.append({
                "crop_name": r.crop_name,
                "district": dist,
                "season": r.season,
                "agricultural_year": r.agricultural_year,
                "year_num": yr_num,
                "cultivated_area_ha": float(r.cultivated_area_ha),
                "yield_t_ha": float(r.calculated_yield_t_ha),
                "soil_ph": soil.get("ph_level"),
                "soil_oc_pct": soil.get("organic_carbon_percent"),
                "soil_available_n_kg_ha": soil.get("nitrogen_kg_per_hectare"),
                "soil_total_n_cg_kg": soil.get("total_nitrogen_cg_per_kg"),
                "soil_p_kg_ha": soil.get("phosphorus_kg_per_hectare"),
                "soil_k_kg_ha": soil.get("potassium_kg_per_hectare"),
                "soil_texture": soil.get("soil_texture") or "UNKNOWN",
                "soil_source_classification": soil.get("source_classification") or "UNAVAILABLE",
                "weather_rain_7d": r7,
                "weather_rain_30d": r30,
                "weather_rain_60d": r60,
                "weather_rain_90d": r90,
                "weather_temp_mean_30d": t30,
                "weather_temp_anomaly_30d": t_anom,
                "weather_et0_mean_30d": e30,
                "weather_soil_moisture_14d": sm14,
            })

        if not records:
            return pd.DataFrame()
        df = pd.DataFrame(records).sort_values(["year_num", "district", "season"]).reset_index(drop=True)
        # Strictly causal lagged district-season yield (prior year only)
        df["lag_yield_t_ha"] = df.groupby(["district", "season"])["yield_t_ha"].shift(1)
        return df

    @staticmethod
    def _make_estimator(model_name: str) -> Any:
        if model_name == "ridge" and Ridge is not None:
            return Ridge(alpha=1.0)
        if model_name == "random_forest" and RandomForestRegressor is not None:
            return RandomForestRegressor(n_estimators=50, max_depth=4, random_state=42, n_jobs=1)
        if model_name == "xgboost" and XGBRegressor is not None:
            return XGBRegressor(
                n_estimators=40,
                max_depth=3,
                learning_rate=0.08,
                objective="reg:squarederror",
                random_state=42,
                n_jobs=1,
            )
        return None

    def _fit_predict_pipeline(
        self,
        model_name: str,
        train_df: pd.DataFrame,
        test_df: pd.DataFrame,
        num_cols: List[str],
        cat_cols: List[str],
    ) -> Optional[List[float]]:
        est = self._make_estimator(model_name)
        pre = _build_preprocessor(num_cols, cat_cols)
        if est is None or pre is None or Pipeline is None:
            return None
        try:
            pipe = Pipeline([("pre", pre), ("model", est)])
            X_tr = train_df[num_cols + cat_cols]
            y_tr = train_df["yield_t_ha"].to_numpy(dtype=float)
            X_te = test_df[num_cols + cat_cols]
            pipe.fit(X_tr, y_tr)
            preds = pipe.predict(X_te)
            out = []
            for p in preds:
                val = float(p)
                if not math.isfinite(val):
                    return None
                out.append(max(0.0, val))
            return out
        except Exception:
            return None

    def evaluate_yield_models(
        self,
        db: Session,
        crop_name: str,
        district: Optional[str] = None,
    ) -> Dict[str, Any]:
        df = self.load_yield_dataframe(db, crop_name=crop_name, district=district)
        if len(df) < MIN_YIELD_TRAINING_ROWS:
            return {
                "status": "INSUFFICIENT_DATA",
                "reason": f"Requires >= {MIN_YIELD_TRAINING_ROWS} historical production records (found {len(df)}).",
                "observation_count": len(df),
                "results": {},
            }

        years = sorted(df["year_num"].unique())
        if len(years) < 4:
            return {
                "status": "INSUFFICIENT_DATA",
                "reason": f"Requires >= 4 distinct agricultural years for chronological validation (found {len(years)}).",
                "observation_count": len(df),
                "results": {},
            }

        base_actuals: List[float] = []
        base_preds: List[float] = []
        model_preds: Dict[str, List[float]] = {"ridge": [], "random_forest": [], "xgboost": []}
        model_actuals: Dict[str, List[float]] = {"ridge": [], "random_forest": [], "xgboost": []}

        for split_yr in years[2:]:
            # 1. Split training and validation chronologically FIRST
            train_df = df[df["year_num"] < split_yr].copy()
            test_df = df[df["year_num"] == split_yr].copy()
            if len(train_df) < 5 or test_df.empty:
                continue

            # Keep only numeric columns that have >=1 non-null value in train_df so SimpleImputer never fails
            active_num = [c for c in NUMERIC_YIELD_FEATURES if train_df[c].notna().any()]
            active_cat = list(CATEGORICAL_YIELD_FEATURES)

            rolling_mean = float(train_df["yield_t_ha"].mean())
            y_test = [float(v) for v in test_df["yield_t_ha"]]
            base_actuals.extend(y_test)
            base_preds.extend([rolling_mean] * len(y_test))

            # 2-6. Fit encoders/imputers/scalers strictly on train_df inside pipeline, transform test_df, evaluate
            for m_name in model_preds:
                preds = self._fit_predict_pipeline(m_name, train_df, test_df, active_num, active_cat)
                if preds is not None and len(preds) == len(y_test) and np.isfinite(preds).all():
                    model_preds[m_name].extend(preds)
                    model_actuals[m_name].extend(y_test)

        if len(base_actuals) < MIN_YIELD_BACKTEST_FOLDS:
            return {
                "status": "INSUFFICIENT_DATA",
                "reason": "Insufficient chronological test folds for yield validation.",
                "observation_count": len(df),
                "results": {},
            }

        base_metrics = compute_forecast_metrics(base_actuals, base_preds)
        base_rmse = base_metrics["rmse"]
        base_mae = base_metrics["mae"]

        results: Dict[str, Dict[str, Any]] = {}
        passing: List[Tuple[str, float]] = []
        for m_name, preds in model_preds.items():
            acts = model_actuals[m_name]
            if len(preds) < MIN_YIELD_BACKTEST_FOLDS or acts != base_actuals or len(preds) != len(base_actuals):
                results[m_name] = YieldBacktestResult(
                    model_name=m_name,
                    status="INSUFFICIENT_DATA",
                    folds=len(preds),
                ).__dict__
                continue
            m_metrics = compute_forecast_metrics(acts, preds)
            m_rmse = m_metrics["rmse"]
            m_mae = m_metrics["mae"]
            passed = (
                m_rmse is not None
                and base_rmse is not None
                and m_mae is not None
                and base_mae is not None
                and m_rmse < base_rmse
                and m_mae <= base_mae
            )
            residuals = [a - p for a, p in zip(acts, preds)]
            res_obj = YieldBacktestResult(
                model_name=m_name,
                status="EVALUATED",
                folds=len(preds),
                mae=m_mae,
                rmse=m_rmse,
                baseline_mae=base_mae,
                baseline_rmse=base_rmse,
                passed_validation_gate=passed,
                residuals=residuals,
                gate_notes=(
                    f"Beat rolling-mean baseline (RMSE {m_rmse:.3f} < {base_rmse:.3f})"
                    if passed
                    else f"Did not beat rolling-mean baseline (RMSE {m_rmse:.3f} vs {base_rmse:.3f})"
                ),
            )
            results[m_name] = res_obj.__dict__
            if passed:
                passing.append((m_name, m_rmse))

        best_model = min(passing, key=lambda x: x[1])[0] if passing else None
        return {
            "status": "EVALUATED",
            "crop_name": crop_name,
            "district": district or "ALL",
            "observation_count": len(df),
            "baseline_mae": base_mae,
            "baseline_rmse": base_rmse,
            "selected_model": best_model,
            "results": results,
        }

    def predict_crop_yield(
        self,
        db: Session,
        *,
        crop_name: str,
        district: str,
        season: Optional[str] = None,
        area_ha: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Trains & serves a supervised yield prediction ONLY if walk-forward validation passes
        and strictly beats the rolling-mean baseline. Otherwise returns UNAVAILABLE / INSUFFICIENT_DATA.
        """
        # The model only predicts the following year. Older annual releases
        # cannot be relabelled as a current crop season or as plot evidence.
        recent = db.query(DistrictCropProduction.agricultural_year).filter(
            DistrictCropProduction.crop_name.ilike(normalize_commodity_name(crop_name)),
            DistrictCropProduction.district.ilike(normalize_district_name(district)),
            DistrictCropProduction.validation_status == ValidationStatus.VALID.value,
            DistrictCropProduction.publication_date <= date.today(),
            DistrictCropProduction.agricultural_year.startswith(str(date.today().year - 1)),
        )
        if season:
            recent = recent.filter(DistrictCropProduction.season.ilike(season))
        if recent.first() is None:
            return {
                "status": "INSUFFICIENT_DATA", "model_name": None,
                "reason": "No matching prior-year production record for a one-year forecast.",
                "predicted_yield_t_ha": None, "prediction_interval": None,
            }
        eval_res = self.evaluate_yield_models(db, crop_name=crop_name, district=district)
        if eval_res["status"] != "EVALUATED" or not eval_res.get("selected_model"):
            return {
                "status": "INSUFFICIENT_DATA" if eval_res["status"] == "INSUFFICIENT_DATA" else "UNAVAILABLE",
                "reason": eval_res.get("reason") or "No ML yield model outperformed the baseline.",
                "model_name": None,
                "predicted_yield_t_ha": None,
                "prediction_interval": None,
                "baseline_rmse": eval_res.get("baseline_rmse"),
                "model_rmse": None,
                "observation_count": eval_res.get("observation_count", 0),
            }

        best_name = eval_res["selected_model"]
        df = self.load_yield_dataframe(db, crop_name=crop_name, district=district)
        active_num = [c for c in NUMERIC_YIELD_FEATURES if df[c].notna().any()]
        active_cat = list(CATEGORICAL_YIELD_FEATURES)

        candidates = df
        if season:
            candidates = df[df["season"].str.strip().str.upper() == season.strip().upper()]
        candidates = candidates[candidates["year_num"] == date.today().year - 1]
        if candidates.empty:
            return {"status": "UNAVAILABLE", "reason": "No yield history for the requested season.",
                    "predicted_yield_t_ha": None, "prediction_interval": None}
        latest_row = candidates.sort_values("year_num").iloc[[-1]].copy()
        if area_ha is not None and area_ha > 0:
            latest_row["cultivated_area_ha"] = float(area_ha)
        latest_row["year_num"] = int(latest_row["year_num"].iloc[0]) + 1
        latest_row["lag_yield_t_ha"] = float(latest_row["yield_t_ha"].iloc[0])

        preds = self._fit_predict_pipeline(best_name, df, latest_row, active_num, active_cat)
        if not preds:
            return {
                "status": "UNAVAILABLE",
                "reason": "Failed to generate prediction from validated yield pipeline.",
                "model_name": best_name,
                "predicted_yield_t_ha": None,
                "prediction_interval": None,
            }

        pred_val = round(preds[0], 2)
        res_info = eval_res["results"][best_name]
        residuals = res_info.get("residuals", [])
        interval = None
        if len(residuals) >= 3:
            arr = np.asarray(residuals, dtype=float)
            lo = max(0.0, round(pred_val + float(np.quantile(arr, 0.10)), 2))
            hi = max(lo, round(pred_val + float(np.quantile(arr, 0.90)), 2))
            interval = {"min": lo, "max": hi, "confidence_level": 0.80}

        return {
            "status": "ML_VALIDATED",
            "model_name": best_name,
            "model_version": f"yield-{best_name}-v1",
            "predicted_yield_t_ha": pred_val,
            "prediction_interval": interval,
            "baseline_rmse": eval_res["baseline_rmse"],
            "model_rmse": res_info["rmse"],
            "observation_count": eval_res["observation_count"],
        }


yield_forecaster = YieldForecaster()
