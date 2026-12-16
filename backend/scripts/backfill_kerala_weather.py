"""Resume the Kerala archive gap. Default mode reports coverage without HTTP or writes."""
import argparse
from datetime import date, timedelta
from math import isfinite
from statistics import mean

from app.core.database import SessionLocal
from app.intelligence.constants import DISTRICT_CENTROIDS
from app.intelligence.ingestion.weather_ingestor import WeatherIngestor
from app.models.climate import HistoricalClimateData, WeatherObservation

START = date(2019, 1, 1)
END = date(2023, 12, 11)
SOURCE = "Open-Meteo Historical Archive"
DAY = timedelta(days=1)


def observations(db, district, start, end):
    state, lat, lon = DISTRICT_CENTROIDS[district]
    rows = db.query(WeatherObservation).filter_by(
        state=state, district=district, latitude=lat, longitude=lon,
        source_name=SOURCE, spatial_precision="DISTRICT_CENTROID",
        observation_type="HISTORICAL_DAILY", data_quality="HISTORICAL",
        validation_status="VALID",
    ).filter(WeatherObservation.observation_date.between(start, end))
    return {row.observation_date: row for row in rows if all(
        value is not None and isfinite(value) for value in (
            row.rainfall_mm, row.temp_min_c, row.temp_max_c, row.temp_mean_c,
            row.et0_evapotranspiration_mm, row.soil_moisture_0_to_7cm,
        )
    )}


def backfill(db, district, apply=False, start=START, end=END):
    state, lat, lon = DISTRICT_CENTROIDS[district]
    archive = WeatherIngestor(timeout_seconds=90, max_retries=3)
    cursor = start
    missing = 0
    while cursor <= end:
        last = min(cursor + 364 * DAY, end)
        required = {cursor + i * DAY for i in range((last - cursor).days + 1)}
        gaps = required.difference(observations(db, district, cursor, last))
        if gaps and apply:
            records = archive.fetch_historical_weather(lat, lon, district, state, cursor, last)
            pending = [r for r in records if date.fromisoformat(r["observation_date"]) in gaps
                       and all(r[k] is not None and isfinite(r[k]) for k in (
                           "rainfall_mm", "temp_min_c", "temp_max_c", "temp_mean_c",
                           "et0_evapotranspiration_mm", "soil_moisture_0_to_7cm"))]
            if pending:
                run = archive.ingest_observations(db, pending, job_name="weather_backfill")
                if run.status == "FAILED":
                    raise RuntimeError(f"Failed archive write for {district} from {cursor}")
            gaps = required.difference(observations(db, district, cursor, last))
        missing += len(gaps)
        cursor = last + DAY
    return missing


def stage_climate(db, district):
    """Use only complete calendar years. Each month averages four monthly rain totals."""
    last = date(2022, 12, 31)
    data = observations(db, district, START, last)
    if len(data) != (last - START).days + 1:
        raise ValueError(f"Incomplete climate history for {district}")
    for month in range(1, 13):
        rows = [r for day, r in data.items() if day.month == month]
        key = f"open-meteo:{district}:2019-2022:{month}"
        summary = db.query(HistoricalClimateData).filter_by(summary_key=key).one_or_none()
        if summary is None:
            summary = HistoricalClimateData(summary_key=key, district=district, month=month)
            db.add(summary)
        summary.source_name = SOURCE
        summary.period_start = START
        summary.period_end = last
        summary.observation_count = len(rows)
        summary.avg_monthly_rainfall_mm = mean(
            sum(r.rainfall_mm for r in rows if r.observation_date.year == year)
            for year in range(START.year, last.year + 1)
        )
        summary.avg_temp_min_c = mean(r.temp_min_c for r in rows)
        summary.avg_temp_max_c = mean(r.temp_max_c for r in rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    incomplete = False
    with SessionLocal() as db:
        for district in ("Palakkad", "Thrissur", "Ernakulam"):
            missing = backfill(db, district, args.apply)
            print(district, "missing or incomplete days:", missing, flush=True)
            if args.apply and not missing:
                stage_climate(db, district)
                db.commit()
            incomplete |= bool(missing)
    if args.apply and incomplete:
        raise SystemExit("Partial archive. Inspect invalid or conflicting days before retrying.")


if __name__ == "__main__":
    main()
