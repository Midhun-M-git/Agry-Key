"""Leak-free historical market dataset aggregation and causal feature engineering."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
import hashlib
import json
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.intelligence.constants import ValidationStatus
from app.intelligence.processing.normalizer import normalize_commodity_name, normalize_district_name
from app.models.climate import WeatherObservation
from app.intelligence.processing.evidence import market_evidence, today_ist
from app.models.economics import MarketPriceTrend

FREQ_TO_PANDAS = {
    "daily": "D",
    "weekly": "W-MON",
    "monthly": "MS",
}

SEASONAL_PERIOD = {
    "daily": 7,
    "weekly": 52,
    "monthly": 12,
}


@dataclass
class HistoricalSeriesBundle:
    commodity_name: str
    district: str
    market_name: str
    price_unit: str
    frequency: str
    series_df: pd.DataFrame  # index: period_date (pd.Timestamp), columns: modal_price, min_price, max_price, arrival_quantity
    observed_count: int
    total_periods: int
    missing_ratio: float
    dataset_hash: str
    start_date: Optional[date]
    end_date: Optional[date]


def _period_start(obs_date: date, frequency: str) -> pd.Timestamp:
    ts = pd.Timestamp(obs_date)
    if frequency == "daily":
        return ts.normalize()
    if frequency == "weekly":
        return (ts - pd.Timedelta(days=ts.weekday())).normalize()
    # monthly: first of month
    return pd.Timestamp(year=ts.year, month=ts.month, day=1)


def _advance_period(origin: date, frequency: str, horizon: int) -> date:
    ts = pd.Timestamp(origin)
    if frequency == "daily":
        return (ts + pd.Timedelta(days=horizon)).date()
    if frequency == "weekly":
        return (ts + pd.Timedelta(weeks=horizon)).date()
    return (ts + pd.DateOffset(months=horizon)).date()


def _period_end(period_start: date, frequency: str) -> date:
    """Last calendar day of the aggregated period that starts at ``period_start``.

    A period aggregate (e.g. a monthly modal price) is only knowable once the
    whole period has elapsed, so features built for that period become
    available at its end — not at its start label.
    """
    if frequency == "daily":
        return period_start
    if frequency == "weekly":
        return period_start + timedelta(days=6)
    return date(period_start.year, period_start.month, monthrange(period_start.year, period_start.month)[1])


def _frequency_feature_spec(frequency: str) -> tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...]]:
    """(lags, rolling-mean windows, rolling-std windows) appropriate to the frequency."""
    if frequency == "weekly":
        return (0, 1, 2, 4, 13, 26, 52), (4, 13, 52), (4, 13)
    if frequency == "daily":
        return (0, 1, 2, 3, 7, 14, 30), (3, 7, 14, 30), (3, 7)
    # monthly (default): unchanged legacy specification
    return (0, 1, 2, 3, 6, 12), (3, 6, 12), (3, 6)


def _kerala_season_code(month: int) -> int:
    # 0 = Virippu (Kharif, May-Sep), 1 = Mundakan (Rabi, Oct-Jan), 2 = Puncha (Summer, Feb-Apr)
    if month in (5, 6, 7, 8, 9):
        return 0
    if month in (10, 11, 12, 1):
        return 1
    return 2


def select_latest_dense_window_mask(
    observed_flags: List[bool],
    *,
    min_observations: int = 24,
    max_missing_ratio: float = 0.20,
) -> int:
    """Returns start index of the longest trailing window meeting density gates.

    Preserves interior gaps as missing (never interpolates). Returns 0 when the full
    sequence already satisfies max_missing_ratio or has fewer than min_observations.
    """
    n = len(observed_flags)
    total_obs = sum(1 for flag in observed_flags if flag)
    if n == 0 or total_obs < min_observations:
        return 0
    if (1.0 - (total_obs / n)) <= max_missing_ratio:
        return 0

    best_start = n
    seen_obs = 0
    for start in range(n - 1, -1, -1):
        if observed_flags[start]:
            seen_obs += 1
        span = n - start
        if seen_obs >= min_observations and (1.0 - (seen_obs / span)) <= max_missing_ratio:
            best_start = start
    return best_start if best_start < n else 0


def select_latest_dense_window(
    grid_df: pd.DataFrame,
    *,
    min_observations: int = 24,
    max_missing_ratio: float = 0.20,
) -> pd.DataFrame:
    """Trims only sparse leading pre-history so recent dense series stay eligible."""
    if grid_df.empty or "modal_price" not in grid_df.columns:
        return grid_df
    flags = grid_df["modal_price"].notna().tolist()
    start_idx = select_latest_dense_window_mask(
        flags,
        min_observations=min_observations,
        max_missing_ratio=max_missing_ratio,
    )
    return grid_df.iloc[start_idx:] if start_idx > 0 else grid_df


def load_market_series(
    db: Session,
    commodity: str,
    district: str,
    market: Optional[str] = None,
    price_unit: Optional[str] = None,
    frequency: str = "monthly",
    include_flagged: bool = False,
) -> Optional[HistoricalSeriesBundle]:
    """
    Loads validated historical observations from market_price_trends for a single
    (commodity, district, market, unit). Never invents or interpolates missing prices.
    """
    if frequency not in FREQ_TO_PANDAS:
        raise ValueError(f"Unsupported frequency '{frequency}'. Must be one of {list(FREQ_TO_PANDAS.keys())}.")

    norm_comm = normalize_commodity_name(commodity)
    norm_dist = normalize_district_name(district)

    # The legacy flag cannot override evidence checks in training or serving.
    query = db.query(MarketPriceTrend).filter(
        MarketPriceTrend.commodity_name.ilike(norm_comm),
        MarketPriceTrend.district.ilike(norm_dist),
        *market_evidence(),
    )
    if market and market.upper() != "ALL":
        query = query.filter(MarketPriceTrend.mandi_name.ilike(market.strip()))

    rows = query.order_by(MarketPriceTrend.observation_date.asc()).all()
    if not rows:
        return None

    # Enforce strict unit homogeneity (use dominant unit if price_unit not explicitly specified)
    if price_unit:
        chosen_unit = price_unit.strip().lower()
    else:
        unit_counts: Dict[str, int] = {}
        for r in rows:
            u = r.price_unit.lower()
            unit_counts[u] = unit_counts.get(u, 0) + 1
        chosen_unit = max(unit_counts.items(), key=lambda x: x[1])[0]

    filtered = [r for r in rows if r.price_unit.lower() == chosen_unit]
    if not filtered:
        return None

    records = []
    for r in filtered:
        records.append({
            "period_date": _period_start(r.observation_date, frequency),
            "modal_price": float(r.modal_price),
            "min_price": float(r.min_price) if r.min_price is not None else np.nan,
            "max_price": float(r.max_price) if r.max_price is not None else np.nan,
            "arrival_quantity": float(r.arrival_quantity) if r.arrival_quantity is not None else np.nan,
        })

    raw_df = pd.DataFrame(records)

    # Aggregate within each period: arrival-weighted average if arrivals are positive, else median
    def _agg_period(grp: pd.DataFrame) -> pd.Series:
        arr = grp["arrival_quantity"].dropna()
        if len(arr) == len(grp) and arr.sum() > 0:
            weights = grp["arrival_quantity"].to_numpy(dtype=float)
            modal = float(np.average(grp["modal_price"].to_numpy(dtype=float), weights=weights))
        else:
            modal = float(grp["modal_price"].median())
        min_p = float(grp["min_price"].median()) if grp["min_price"].notna().any() else np.nan
        max_p = float(grp["max_price"].median()) if grp["max_price"].notna().any() else np.nan
        arr_sum = float(grp["arrival_quantity"].sum()) if grp["arrival_quantity"].notna().any() else np.nan
        return pd.Series({
            "modal_price": round(modal, 4),
            "min_price": min_p,
            "max_price": max_p,
            "arrival_quantity": arr_sum,
        })

    agg_df = raw_df.groupby("period_date", sort=True).apply(_agg_period, include_groups=False)
    agg_df.index = pd.DatetimeIndex(agg_df.index)
    agg_df = agg_df.sort_index()

    # Reindex to continuous calendar grid WITHOUT filling missing prices (missing stays NaN!)
    full_idx = pd.date_range(start=agg_df.index.min(), end=agg_df.index.max(), freq=FREQ_TO_PANDAS[frequency])
    grid_df = agg_df.reindex(full_idx)
    if frequency == "monthly":
        grid_df = select_latest_dense_window(grid_df, min_observations=24, max_missing_ratio=0.20)

    observed_count = int(grid_df["modal_price"].notna().sum())
    total_periods = int(len(grid_df))
    missing_ratio = float(1.0 - (observed_count / total_periods)) if total_periods > 0 else 1.0

    # Hash every model input consumed from this bundle (modal/min/max price and
    # arrivals), not just the modal price: a change to any input must invalidate
    # previously evaluated model versions. Values are rounded so summation order
    # in period aggregation cannot flip the hash on floating-point noise.
    def _hash_value(v: float) -> Optional[float]:
        return None if pd.isna(v) else round(float(v), 4)

    as_of = today_ist()
    hash_payload = json.dumps(
        [
            [
                idx.date().isoformat(),
                _period_end(idx.date(), frequency) <= as_of,
                _hash_value(row["modal_price"]),
                _hash_value(row["min_price"]),
                _hash_value(row["max_price"]),
                _hash_value(row["arrival_quantity"]),
            ]
            for idx, row in grid_df.iterrows()
        ],
        separators=(",", ":"),
    )
    dataset_hash = hashlib.sha256(hash_payload.encode("utf-8")).hexdigest()

    return HistoricalSeriesBundle(
        commodity_name=norm_comm,
        district=norm_dist,
        market_name=market.strip() if (market and market.upper() != "ALL") else "ALL",
        price_unit=chosen_unit,
        frequency=frequency,
        series_df=grid_df,
        observed_count=observed_count,
        total_periods=total_periods,
        missing_ratio=round(missing_ratio, 4),
        dataset_hash=dataset_hash,
        start_date=grid_df.index.min().date() if total_periods > 0 else None,
        end_date=grid_df.index.max().date() if total_periods > 0 else None,
    )


def load_weather_series_for_district(db: Session, district: str) -> pd.DataFrame:
    """Loads valid historical (non-forecast) weather observations for causal feature joining."""
    norm_dist = normalize_district_name(district)
    rows = (
        db.query(WeatherObservation)
        .filter(
            WeatherObservation.district.ilike(norm_dist),
            WeatherObservation.observation_type == "HISTORICAL_DAILY",
            WeatherObservation.validation_status == ValidationStatus.VALID.value,
            WeatherObservation.observation_date < today_ist(),
        )
        .order_by(WeatherObservation.observation_date.asc())
        .all()
    )
    if not rows:
        return pd.DataFrame(
            columns=[
                "observation_date",
                "rainfall_mm",
                "temp_mean_c",
                "et0_evapotranspiration_mm",
                "soil_moisture_0_to_7cm",
            ]
        )

    df = pd.DataFrame([
        {
            "observation_date": pd.Timestamp(r.observation_date),
            "rainfall_mm": float(r.rainfall_mm) if r.rainfall_mm is not None else np.nan,
            "temp_mean_c": float(r.temp_mean_c) if r.temp_mean_c is not None else np.nan,
            "et0_evapotranspiration_mm": float(r.et0_evapotranspiration_mm) if r.et0_evapotranspiration_mm is not None else np.nan,
            "soil_moisture_0_to_7cm": float(r.soil_moisture_0_to_7cm) if r.soil_moisture_0_to_7cm is not None else np.nan,
        }
        for r in rows
    ])
    return df.sort_values("observation_date").reset_index(drop=True)


def build_causal_features(
    series_df: pd.DataFrame,
    frequency: str = "monthly",
    horizon: int = 1,
    weather_df: Optional[pd.DataFrame] = None,
) -> pd.DataFrame:
    """
    Constructs strictly causal lag, rolling, seasonal, and weather features for direct horizon-h prediction.

    Leakage Guarantees:
    - Features at row `origin_date` depend ONLY on prices/arrivals/weather at `date <= origin_date`.
    - Target `target_price` is `modal_price` shifted backward by `horizon` periods (`P_{t+h}`).
    - `target_date` is recorded explicitly so walk-forward splits filter training samples by `target_date <= cutoff`.
    """
    df = series_df.copy().sort_index()
    prices = df["modal_price"]

    feat = pd.DataFrame(index=df.index)
    feat["origin_date"] = [idx.date() for idx in df.index]
    feat["target_date"] = [_advance_period(idx.date(), frequency, horizon) for idx in df.index]
    feat["horizon"] = int(horizon)
    # Availability semantics: the origin period's aggregate price is knowable
    # only at the end of that period. ``available_date`` is therefore the
    # causal cutoff for weather windows and for deciding which training rows
    # have matured (their target period's aggregate is known) at an origin.
    feat["available_date"] = [_period_end(idx.date(), frequency) for idx in df.index]
    feat["target_available_date"] = [_period_end(td, frequency) for td in feat["target_date"]]

    # Causal lags (lag 0 is latest price observed at origin t), frequency-specific
    lags, rolling_mean_windows, rolling_std_windows = _frequency_feature_spec(frequency)
    for lag in lags:
        feat[f"price_lag_{lag}"] = prices.shift(lag)

    # Causal rolling stats strictly up to origin t
    for window in rolling_mean_windows:
        feat[f"rolling_mean_{window}"] = prices.rolling(window=window, min_periods=max(2, (window + 1) // 2)).mean()
    for window in rolling_std_windows:
        feat[f"rolling_std_{window}"] = prices.rolling(window=window, min_periods=max(2, (window + 1) // 2)).std().fillna(0.0)

    # Arrival & spread features (strictly causal)
    arr = df["arrival_quantity"]
    feat["arrival_lag_0"] = arr
    feat["arrival_mean_3"] = arr.rolling(window=3, min_periods=1).mean()
    feat["price_spread_pct"] = np.where(
        (prices > 0) & df["min_price"].notna() & df["max_price"].notna(),
        (df["max_price"] - df["min_price"]) / prices,
        0.0,
    )

    # Deterministic calendar features of known future target date
    t_months = [td.month for td in feat["target_date"]]
    feat["target_month"] = t_months
    feat["target_month_sin"] = [math.sin(2.0 * math.pi * m / 12.0) for m in t_months]
    feat["target_month_cos"] = [math.cos(2.0 * math.pi * m / 12.0) for m in t_months]
    feat["kerala_season_code"] = [_kerala_season_code(m) for m in t_months]
    feat["origin_year"] = [od.year for od in feat["origin_date"]]
    if frequency in ("daily", "weekly"):
        # Annual seasonality at sub-monthly frequencies needs a day-of-year
        # encoding; month-only features cannot express it.
        t_doys = [td.timetuple().tm_yday for td in feat["target_date"]]
        feat["target_doy_sin"] = [math.sin(2.0 * math.pi * d / 365.25) for d in t_doys]
        feat["target_doy_cos"] = [math.cos(2.0 * math.pi * d / 365.25) for d in t_doys]

    # Strictly causal historical weather features (windows ending at origin_date, <= origin_date)
    if weather_df is not None and not weather_df.empty:
        w = weather_df.copy()
        w["observation_date"] = pd.to_datetime(w["observation_date"])
        rain_7, rain_30, rain_60, rain_90 = [], [], [], []
        dry_30, temp_30, temp_anom_30, et0_30, balance_30, sm_14 = [], [], [], [], [], []
        for od, avail_date in zip(feat["origin_date"], feat["available_date"]):
            # Weather is known up to the origin period's availability date —
            # the same instant at which that period's aggregate price is known.
            # (Previously windows ended at the period-start label, lagging the
            # price information by up to a full period.)
            end_ts = pd.Timestamp(avail_date)
            sub7 = w[(w["observation_date"] > end_ts - pd.Timedelta(days=7)) & (w["observation_date"] <= end_ts)]
            sub14 = w[(w["observation_date"] > end_ts - pd.Timedelta(days=14)) & (w["observation_date"] <= end_ts)]
            sub30 = w[(w["observation_date"] > end_ts - pd.Timedelta(days=30)) & (w["observation_date"] <= end_ts)]
            sub60 = w[(w["observation_date"] > end_ts - pd.Timedelta(days=60)) & (w["observation_date"] <= end_ts)]
            sub90 = w[(w["observation_date"] > end_ts - pd.Timedelta(days=90)) & (w["observation_date"] <= end_ts)]
            prior_all = w[w["observation_date"] <= end_ts]

            r7 = float(sub7["rainfall_mm"].sum()) if not sub7.empty and sub7["rainfall_mm"].notna().any() else np.nan
            r30 = float(sub30["rainfall_mm"].sum()) if not sub30.empty and sub30["rainfall_mm"].notna().any() else np.nan
            r60 = float(sub60["rainfall_mm"].sum()) if not sub60.empty and sub60["rainfall_mm"].notna().any() else np.nan
            r90 = float(sub90["rainfall_mm"].sum()) if not sub90.empty and sub90["rainfall_mm"].notna().any() else np.nan

            d30 = float((sub30["rainfall_mm"].dropna() < 2.5).sum()) if not sub30.empty and sub30["rainfall_mm"].notna().any() else np.nan
            t30 = float(sub30["temp_mean_c"].mean()) if not sub30.empty and sub30["temp_mean_c"].notna().any() else np.nan
            t_base = float(prior_all["temp_mean_c"].mean()) if not prior_all.empty and prior_all["temp_mean_c"].notna().any() else np.nan
            t_anom = (t30 - t_base) if (not math.isnan(t30) and not math.isnan(t_base)) else np.nan

            e30_mean = float(sub30["et0_evapotranspiration_mm"].mean()) if not sub30.empty and sub30["et0_evapotranspiration_mm"].notna().any() else np.nan
            e30_sum = float(sub30["et0_evapotranspiration_mm"].sum()) if not sub30.empty and sub30["et0_evapotranspiration_mm"].notna().any() else np.nan
            bal30 = (r30 - e30_sum) if (not math.isnan(r30) and not math.isnan(e30_sum)) else np.nan

            if "soil_moisture_0_to_7cm" in sub14.columns and sub14["soil_moisture_0_to_7cm"].notna().any():
                sm_val = float(sub14["soil_moisture_0_to_7cm"].mean())
            else:
                sm_val = np.nan

            rain_7.append(r7)
            rain_30.append(r30)
            rain_60.append(r60)
            rain_90.append(r90)
            dry_30.append(d30)
            temp_30.append(t30)
            temp_anom_30.append(t_anom)
            et0_30.append(e30_mean)
            balance_30.append(bal30)
            sm_14.append(sm_val)

        feat["weather_rain_sum_7d"] = rain_7
        feat["weather_rain_sum_30d"] = rain_30
        feat["weather_rain_sum_60d"] = rain_60
        feat["weather_rain_sum_90d"] = rain_90
        feat["weather_dry_spell_days_30d"] = dry_30
        feat["weather_temp_mean_30d"] = temp_30
        feat["weather_temp_anomaly_30d"] = temp_anom_30
        feat["weather_et0_mean_30d"] = et0_30
        feat["weather_rain_et0_balance_30d"] = balance_30
        feat["weather_soil_moisture_mean_14d"] = sm_14

    # Target at t+h (explicitly aligned; never used as an input feature)
    feat["target_price"] = prices.shift(-horizon)
    return feat


FEATURE_COLUMNS_BASE: List[str] = [
    "price_lag_0",
    "price_lag_1",
    "price_lag_2",
    "price_lag_3",
    "price_lag_6",
    "price_lag_12",
    "rolling_mean_3",
    "rolling_mean_6",
    "rolling_mean_12",
    "rolling_std_3",
    "rolling_std_6",
    "arrival_lag_0",
    "arrival_mean_3",
    "price_spread_pct",
    "target_month",
    "target_month_sin",
    "target_month_cos",
    "kerala_season_code",
    "origin_year",
    "horizon",
]

# Frequency-specific base feature columns (monthly list above remains the
# backwards-compatible ``FEATURE_COLUMNS_BASE``). Daily/weekly series get
# lags/windows matched to their own periodicity plus day-of-year encodings.
FEATURE_COLUMNS_BY_FREQUENCY: Dict[str, List[str]] = {
    "monthly": FEATURE_COLUMNS_BASE,
    "weekly": [
        "price_lag_0", "price_lag_1", "price_lag_2", "price_lag_4",
        "price_lag_13", "price_lag_26", "price_lag_52",
        "rolling_mean_4", "rolling_mean_13", "rolling_mean_52",
        "rolling_std_4", "rolling_std_13",
        "arrival_lag_0", "arrival_mean_3", "price_spread_pct",
        "target_month", "target_month_sin", "target_month_cos",
        "target_doy_sin", "target_doy_cos",
        "kerala_season_code", "origin_year", "horizon",
    ],
    "daily": [
        "price_lag_0", "price_lag_1", "price_lag_2", "price_lag_3",
        "price_lag_7", "price_lag_14", "price_lag_30",
        "rolling_mean_3", "rolling_mean_7", "rolling_mean_14", "rolling_mean_30",
        "rolling_std_3", "rolling_std_7",
        "arrival_lag_0", "arrival_mean_3", "price_spread_pct",
        "target_month", "target_month_sin", "target_month_cos",
        "target_doy_sin", "target_doy_cos",
        "kerala_season_code", "origin_year", "horizon",
    ],
}


def feature_columns_for_frequency(frequency: str) -> List[str]:
    """Base (non-weather) feature columns for ``frequency``; monthly is the default."""
    return list(FEATURE_COLUMNS_BY_FREQUENCY.get(frequency, FEATURE_COLUMNS_BASE))


WEATHER_FEATURE_COLUMNS: List[str] = [
    "weather_rain_sum_7d",
    "weather_rain_sum_30d",
    "weather_rain_sum_60d",
    "weather_rain_sum_90d",
    "weather_dry_spell_days_30d",
    "weather_temp_mean_30d",
    "weather_temp_anomaly_30d",
    "weather_et0_mean_30d",
    "weather_rain_et0_balance_30d",
    "weather_soil_moisture_mean_14d",
]

