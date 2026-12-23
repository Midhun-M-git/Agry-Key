"""Hermetic tests for FAO-56 Eq. 52 ET0 math and NASA POWER weather fallback."""

import asyncio
from datetime import date

import httpx

from app.services import farm_telemetry


def test_hargreaves_samani_et0_matches_palakkad_physical_range():
    # Palakkad, Kerala (10.78 N), late December dry sunny day (22 C to 33 C)
    et0 = farm_telemetry.hargreaves_samani_et0_mm_day(
        latitude_deg=10.78,
        day_of_year=357,
        t_min_c=22.0,
        t_max_c=33.0,
    )
    assert et0 is not None
    # Physical tropical reference ET0 lies reliably in ~3.5 - 6.5 mm/day
    assert 3.5 <= et0 <= 6.5


def test_hargreaves_samani_rejects_invalid_temperatures():
    assert farm_telemetry.hargreaves_samani_et0_mm_day(
        latitude_deg=10.78, day_of_year=180, t_min_c=35.0, t_max_c=25.0
    ) is None
    assert farm_telemetry.hargreaves_samani_et0_mm_day(
        latitude_deg=120.0, day_of_year=180, t_min_c=20.0, t_max_c=30.0
    ) is None


def test_slow_primary_leaves_time_for_weather_fallback(monkeypatch):
    async def hanging(*args):
        await asyncio.Event().wait()

    async def fallback(*args):
        return {"is_climatology_fallback": True}

    monkeypatch.setattr(farm_telemetry, "_json", hanging)
    monkeypatch.setattr(farm_telemetry, "_nasa_power_weather_fallback", fallback)
    result = asyncio.run(asyncio.wait_for(farm_telemetry._weather(10.78, 76.65), timeout=6))
    assert result["is_climatology_fallback"]


def test_weather_falls_back_to_nasa_power_and_fao56_when_open_meteo_fails(monkeypatch):
    async def fake_json(url, params):
        if "open-meteo" in url:
            raise httpx.ConnectTimeout("simulated timeout")
        return {
            "properties": {
                "parameter": {
                    "T2M": {"DEC": 27.4, "JAN": 27.0, "FEB": 28.5, "MAR": 30.2,
                            "APR": 30.5, "MAY": 29.0, "JUN": 26.8, "JUL": 26.0,
                            "AUG": 26.1, "SEP": 26.5, "OCT": 26.9, "NOV": 27.0},
                    "T2M_MIN": {"DEC": 22.1, "JAN": 21.5, "FEB": 22.5, "MAR": 24.2,
                                "APR": 24.8, "MAY": 24.1, "JUN": 23.2, "JUL": 22.7,
                                "AUG": 22.7, "SEP": 22.8, "OCT": 22.9, "NOV": 22.5},
                    "T2M_MAX": {"DEC": 32.8, "JAN": 32.9, "FEB": 34.7, "MAR": 36.2,
                                "APR": 35.8, "MAY": 33.6, "JUN": 30.2, "JUL": 29.0,
                                "AUG": 29.3, "SEP": 30.2, "OCT": 30.9, "NOV": 31.6},
                    "GWETTOP": {"DEC": 0.48, "JAN": 0.35, "FEB": 0.28, "MAR": 0.30,
                                "APR": 0.42, "MAY": 0.61, "JUN": 0.85, "JUL": 0.90,
                                "AUG": 0.88, "SEP": 0.80, "OCT": 0.72, "NOV": 0.62},
                }
            }
        }

    monkeypatch.setattr(farm_telemetry, "_json", fake_json)
    monkeypatch.setattr(farm_telemetry, "today_ist", lambda: date(2026, 12, 23))

    weather = asyncio.run(farm_telemetry._weather(10.78, 76.65))
    assert weather is not None
    assert weather["temperature_c"] == 27.4
    assert weather["topsoil_m3_m3"] == 0.48
    assert weather["et0_mm"] is not None and 3.5 <= weather["et0_mm"] <= 6.5
    assert weather["et0_method"] == "FAO56_HARGREAVES_SAMANI"
    assert weather["is_climatology_fallback"] is True
    assert weather["source"] == "NASA_POWER_CLIMATOLOGY"
