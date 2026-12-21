"""Provider weather parsing and completeness checks without network calls."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from app.services.data_fetcher import DataFetcherService, _weather_clock

IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture
def payload():
    now = datetime.now(IST)
    return {
        "current": {"time": now.replace(tzinfo=None).isoformat(),
                    "temperature_2m": 26, "relative_humidity_2m": 70},
        "daily": {
            "time": [(now.date() + timedelta(days=i)).isoformat() for i in range(7)],
            "precipitation_sum": [60, 1, 2, 3, 4, 5, 0],
            "temperature_2m_max": [32] * 7,
        },
    }


def weather(payload):
    with patch("httpx.Client") as client:
        client.return_value.__enter__.return_value.get.return_value.json.return_value = payload
        return DataFetcherService().fetch_climate_baseline(10.78, 76.65)


def test_complete_week_uses_provider_time_and_accepts_zero_rain(payload):
    result = weather(payload)
    assert result["timestamp"] == payload["current"]["time"] + "+05:30"
    assert result["utc_offset_seconds"] == 19800
    assert result["total_precipitation_mm"] == 75
    assert result["avg_max_temperature_c"] == 32


@pytest.mark.parametrize("bad", [None, -1, float("nan"), float("inf"), "bad", True])
def test_incomplete_week_keeps_other_alerts_without_total(payload, bad):
    payload["daily"]["precipitation_sum"][1] = bad
    result = weather(payload)
    assert result["total_precipitation_mm"] is None
    assert result["forecast"][1]["precipitation_mm"] is None
    assert [a["type"] for a in result["alerts"]] == ["heavy_rain"]


@pytest.mark.parametrize("day", ["2000-01-01", "2099-01-01", "broken", None, "duplicate"])
def test_invalid_dates_cannot_trigger_forecast_or_alert(payload, day):
    dates = payload["daily"]["time"]
    dates[0] = dates[1] if day == "duplicate" else day
    result = weather(payload)
    assert not result["alerts"]
    assert result["total_precipitation_mm"] is None
    assert result["avg_max_temperature_c"] is None
    assert all(row["date"] != dates[0] for row in result["forecast"])


@pytest.mark.parametrize("field,bad", [
    ("time", None), ("time", "2020-01-01T00:00"), ("time", "bad"),
    ("temperature_2m", float("inf")), ("temperature_2m", True),
    ("relative_humidity_2m", 101),
])
def test_unreliable_conditions_fail_closed(payload, field, bad):
    payload["current"][field] = bad
    result = weather(payload)
    assert not result["is_live"] and result["current"] is None
    assert not result["alerts"] and not result.get("timestamp")


def test_current_observation_age_and_offset_boundaries():
    now = datetime(2026, 12, 31, 23, 45, tzinfo=timezone.utc)
    for minutes, valid in [(-181, False), (-180, True), (15, True), (16, False)]:
        raw = (now + timedelta(minutes=minutes)).isoformat()
        clock = _weather_clock({"utc_offset_seconds": 3600}, {"time": raw}, now)
        assert (clock is not None) == valid
        if valid:
            assert clock.utcoffset() == timedelta(hours=1)


def test_invalid_optional_arrays_are_not_interpreted_as_zero(payload):
    payload["daily"].update(temperature_2m_max=[25], precipitation_sum=None,
                            precipitation_probability_max=[101], wind_speed_10m_max=[-1])
    payload["hourly"] = None
    result = weather(payload)
    assert result["total_precipitation_mm"] is None
    assert result["avg_max_temperature_c"] is None
    assert result["forecast"][0]["precipitation_probability_percent"] is None
    assert result["forecast"][0]["wind_speed_max_kmh"] is None


@pytest.mark.parametrize("rain,expected", [(0, "0 mm"), (None, "Unavailable")])
def test_advisory_distinguishes_dry_week_from_missing_week(rain, expected):
    from app.agents.advisory import advisory_agent

    intel = {
        "district": "Palakkad",
        "environment": {"climate": {"total_precipitation_mm": rain, "climate_condition": "Unknown"}},
        "economics": {"input_costs": {
            "diesel_price_per_liter": 90, "labour_rate_per_day": 500, "urea_bag_price": 200,
        }},
    }
    prompt = advisory_agent._construct_prompt(intel, [], [], {})
    assert f"Forecast total rain (7 days): {expected}" in prompt
    assert "None" not in prompt
