"""One-month expanding-window ablation on an isolated, validated SQLite snapshot."""
from dataclasses import replace
from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import settings
from app.intelligence.evaluation.backtesting import walk_forward_backtest
from app.intelligence.processing.feature_builder import load_market_series, load_weather_series_for_district

# Promoted architectures at the December 2026 snapshot. Refit on identical origins.
INCUMBENTS = {
    ("Ernakulam", "Banana"): "log_ets",
    ("Ernakulam", "Ginger (Green)"): "log_ets",
    ("Palakkad", "Ginger (Green)"): "ensemble",
}


def compare(bundle, weather):
    # Exclude the incomplete December 2026 price month.
    if bundle is None:
        raise ValueError("No validated prices")
    series = bundle.series_df.loc["2019-01":"2026-11"]
    split = len(series) * 4 // 5
    train = series.modal_price.iloc[:split]
    if train.count() < 24 or train.isna().mean() > 0.2 or bundle.missing_ratio > 0.2:
        raise ValueError("Insufficient historical coverage")
    bundle = replace(bundle, series_df=series, observed_count=int(series.modal_price.count()),
                     total_periods=len(series), end_date=series.index[-1].date())
    incumbent = INCUMBENTS.get((bundle.district, bundle.commodity_name), "naive")
    models = ["naive", "seasonal_naive", "xgboost"]
    # k is the origin index. The first held-out target is at index split.
    price = walk_forward_backtest(bundle, None, 1, models, min_train_periods=split - 1)
    combined = walk_forward_backtest(
        bundle, weather, 1, list(dict.fromkeys(models + [incumbent])), min_train_periods=split - 1
    )
    results = combined["results"]
    arms = [price["results"]["xgboost"], results["xgboost"], results[combined["best_baseline"]],
            results[incumbent]]
    expected = (series.modal_price.notna() & series.modal_price.shift().notna()).iloc[split:].sum()
    if any(a["status"] != "EVALUATED" or a["backtest_folds"] != expected for a in arms):
        raise ValueError("Unmatched forecast folds")
    return split, len(series) - split, expected, arms


def main():
    engine = create_engine(settings.DATABASE_URL)
    if engine.dialect.name != "sqlite":
        raise SystemExit("Provide an isolated SQLite snapshot")
    with Session(engine) as db:
        for district in ("Palakkad", "Thrissur", "Ernakulam"):
            weather = load_weather_series_for_district(db, district)
            if (weather.empty or weather.observation_date.min().date() > date(2019, 1, 1)
                    or weather.observation_date.max().date() < date(2026, 11, 1)
                    or weather.isna().any().any()
                    or not weather.observation_date.diff().dropna().dt.days.eq(1).all()):
                raise ValueError(f"Incomplete weather for {district}")
            for crop in ("Banana", "Coconut", "Ginger (Green)", "Cassava / Tapioca"):
                bundle = load_market_series(db, crop, district, price_unit="quintal", frequency="monthly")
                train, test, folds, arms = compare(bundle, weather)
                metrics = [" / ".join(f"{a[k]:.2f}" for k in ("rmse", "mae", "mape", "directional_accuracy"))
                           for a in arms[:2]]
                refs = [f"{a['model_name']} {a['rmse']:.2f} / {a['mae']:.2f}" for a in arms[2:]]
                print("|", district, "|", crop, "|", f"{train}/{test}/{folds}", "|",
                      " | ".join(metrics + refs), "|", flush=True)


if __name__ == "__main__":
    main()
