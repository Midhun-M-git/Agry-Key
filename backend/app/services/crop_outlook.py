"""Plot-independent, district-level evidence for explaining crop alternatives."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from app.intelligence.processing.evidence import today_ist
from app.models.climate import WeatherObservation
from app.models.farm import AgriculturalPlot
from app.models.user import FarmerProfile
from app.services.agricultural_data_service import agricultural_data_service


def crop_outlook(db, state, district, profile_id, crop_ids, live_temperatures=None):
    if not state or not district or not crop_ids:
        return {}
    now = datetime.now(timezone.utc)
    today = today_ist()
    plot = AgriculturalPlot
    reports = db.query(plot.current_crop, func.count(plot.id)).join(
        FarmerProfile, FarmerProfile.id == plot.farmer_profile_id
    ).filter(
        func.lower(FarmerProfile.state) == state.lower(),
        func.lower(FarmerProfile.district) == district.lower(),
        FarmerProfile.id != profile_id, plot.farmer_confirmed.is_(True),
        plot.crop_sowed.is_(True), plot.sowed_at.between(now - timedelta(days=90), now),
        plot.current_crop.isnot(None),
    ).group_by(plot.current_crop).all()
    counts = {}
    for name, count in reports:
        profile = agricultural_data_service.get_crop_profile(name)
        if profile:
            counts[profile.crop_id] = counts.get(profile.crop_id, 0) + count

    weather = WeatherObservation
    forecasts = db.query(weather).filter(
        func.lower(weather.state) == state.lower(), func.lower(weather.district) == district.lower(),
        weather.observation_type == "FORECAST_DAILY", weather.validation_status == "VALID",
        weather.observation_date.between(today, today + timedelta(days=6)),
        weather.fetched_at.between(now - timedelta(hours=36), now),
    ).order_by(weather.fetched_at).all()
    by_day = {row.observation_date.isoformat(): (row.temp_min_c, row.temp_max_c) for row in forecasts}
    # Keep a single spatial basis throughout the outlook.
    if live_temperatures and today.isoformat() in live_temperatures:
        by_day = live_temperatures
    results = {}
    for crop_id in crop_ids:
        crop = agricultural_data_service.get_crop_profile(crop_id)
        if not crop:
            continue
        low, high = crop.temp_tolerable_c
        days = 0
        within_range = 0
        for offset in range(7):
            minimum, maximum = by_day.get((today + timedelta(days=offset)).isoformat(), (None, None))
            if minimum is None or maximum is None or minimum > maximum:
                break
            days += 1
            within_range += int(low <= minimum and maximum <= high)
        results[crop_id] = {
            "district": district, "as_of": today.isoformat(),
            "other_plot_reports": sum(counts.values()),
            "matching_plot_reports": counts.get(crop_id, 0),
            "forecast_days": days, "temperature_days_in_range": within_range,
        }
    return results
