"""Regression tests for AI grounding, Malayalam NLP, forecast horizon, and legacy agent fixes."""

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.agents.advisory import advisory_agent
from app.agents.llm_client import llm_client
from app.agents.verifier import verifier_agent
from app.core.database import SessionLocal
from app.main import app
from app.models.climate import WeatherObservation
from app.models.economics import FuelPriceIndex, MarketPriceTrend
from app.models.forecasting import ForecastModelVersion
from app.services.data_fetcher import data_fetcher_service
from app.services.voice_intelligence_service import (
    _fetch_forecast_facts,
    _fetch_optimizer_facts,
    _fetch_weather_facts,
    _infer_forecast_horizon,
    answer_voice_query,
    classify_intent,
    extract_crop,
)


def test_malayalam_crop_extraction_and_rice_paddy_separation():
    assert extract_crop("പാലക്കാട് വാഴ വില എത്രയാണ്?") == "banana"
    assert extract_crop("വാഴപ്പഴം നിരക്ക്") == "banana"
    assert extract_crop("തെങ്ങിന്റെ വില") == "coconut"
    assert extract_crop("തേങ്ങ വില") == "coconut"
    assert extract_crop("കൊപ്ര വില") == "copra"
    assert extract_crop("നെല്ലിന്റെ വില") == "paddy"
    assert extract_crop("അരി വില") == "rice"
    assert extract_crop("ഇഞ്ചി വില") == "ginger"
    assert extract_crop("കപ്പ വില") == "tapioca"
    assert extract_crop("നിലക്കടല വില") == "groundnut"
    assert extract_crop("കുരുമുളക് വില") == "black pepper"
    assert extract_crop("മുളക് വില") == "chilli"


def test_malayalam_intents_and_no_dutch_weather_keywords():
    assert classify_intent("പാലക്കാട് വാഴ വില എത്രയാണ്?") == "market_price"
    assert classify_intent("അടുത്ത മാസം വാഴ വില എത്രയാകും?") == "price_forecast"
    assert classify_intent("വാഴ വില പ്രവചനം") == "price_forecast"
    assert classify_intent("പാലക്കാട് മഴ പെയ്യുമോ?") == "weather"
    assert classify_intent("നാളെ മഴയുണ്ടോ?") == "weather"
    assert classify_intent("ഇന്ന് ചൂട് എത്രയാണ്?") == "weather"
    assert classify_intent("കാലാവസ്ഥ എങ്ങനെയാണ്?") == "weather"
    assert classify_intent("താപനില എത്രയാണ്?") == "weather"
    assert classify_intent("ഏത് വിള നടാം ലാഭം") == "best_crop"
    assert classify_intent("ഈ മണ്ണ് വാഴയ്ക്ക് അനുയോജ്യമാണോ?") == "land_suitability"
    assert classify_intent("weers regen temperatuur klimaat") == "general"


def test_infer_forecast_horizon():
    assert _infer_forecast_horizon("What will be the banana price next month?") == 1
    assert _infer_forecast_horizon("അടുത്ത മാസം വാഴ വില?") == 1
    assert _infer_forecast_horizon("banana price forecast") == 1
    assert _infer_forecast_horizon("banana price in 3 months") == 3
    assert _infer_forecast_horizon("മൂന്ന് മാസം കഴിഞ്ഞ് വില") == 3
    assert _infer_forecast_horizon("banana price at harvest") == 6
    assert _infer_forecast_horizon("6 month price forecast") == 6
    assert _infer_forecast_horizon("ആറ് മാസം കഴിഞ്ഞ് വില") == 6


def test_forecast_missing_crop_and_unavailable_data_quality():
    db = SessionLocal()
    try:
        missing = _fetch_forecast_facts(db, "Palakkad", None, "price next month")
        assert missing["data_quality"] == "unavailable"
        assert missing["note"] == "missing_crop"

        with patch(
            "app.intelligence.forecasting.price_forecaster.price_forecaster_service.forecast_harvest_price",
            return_value={"status": "unavailable", "reason": "no model"},
        ) as mock_fc:
            res = _fetch_forecast_facts(db, "Palakkad", "banana", "banana price next month")
        assert mock_fc.call_args.kwargs["horizon"] == 1
        assert res["data_quality"] == "unavailable"
        assert res["requested_horizon"] == 1

        with patch(
            "app.services.voice_intelligence_service.financial_crop_optimizer.optimize",
            return_value={"status": "unavailable", "strategies": {}},
        ):
            opt = _fetch_optimizer_facts(db, "Kerala", "Palakkad", None, None)
        assert opt["data_quality"] == "unavailable"
    finally:
        db.close()


def test_forecast_reports_available_promoted_horizons_on_mismatch():
    db = SessionLocal()
    mv = ForecastModelVersion(
        model_name="log_ets",
        model_version="test-ai-grounding-v1",
        commodity_name="Banana",
        district="TestGroundDist",
        market_name="ALL",
        price_unit="quintal",
        frequency="monthly",
        horizon=1,
        passed_validation_gate=True,
        deployment_status="PROMOTED",
    )
    db.add(mv)
    db.commit()
    try:
        with patch(
            "app.intelligence.forecasting.price_forecaster.price_forecaster_service.forecast_harvest_price",
            return_value={"status": "unavailable", "reason": "no horizon 6 model"},
        ) as mock_fc:
            res = _fetch_forecast_facts(db, "TestGroundDist", "banana", "banana price at harvest")
        assert mock_fc.call_args.kwargs["horizon"] == 6
        assert res["data_quality"] == "unavailable"
        assert res["requested_horizon"] == 6
        assert res["available_horizons"] == [1]
    finally:
        db.delete(mv)
        db.commit()
        db.close()


def test_weather_falls_back_to_db_observation_with_centroid_and_is_live_false():
    db = SessionLocal()
    obs = WeatherObservation(
        state="Kerala",
        district="Palakkad",
        latitude=10.7867,
        longitude=76.6547,
        spatial_precision="DISTRICT_CENTROID",
        observation_date=date(2026, 12, 14),
        observation_type="HISTORICAL_DAILY",
        temp_max_c=34.2,
        temp_min_c=23.1,
        temp_mean_c=28.5,
        rainfall_mm=0.0,
        relative_humidity_pct=62.0,
        source_name="Open-Meteo",
        data_quality="HISTORICAL",
        validation_status="VALID",
        dedupe_key="test-ai-grounding-weather-palakkad-2026-12-14",
    )
    db.add(obs)
    db.commit()
    try:
        with patch(
            "app.services.voice_intelligence_service.data_fetcher_service.fetch_climate_baseline",
            return_value={"status": "unavailable", "is_live": False, "current": None},
        ) as mock_live:
            res = _fetch_weather_facts(db, "Palakkad", None, None)

        mock_live.assert_called_once_with(10.7867, 76.6547)
        assert res["data_quality"] == "historical"
        assert res["weather"]["source"] == "weather_observations_db"
        assert res["weather"]["is_live"] is False
        assert res["weather"]["observation_date"] == "2026-12-14"
        assert res["weather"]["temp_max_c"] == 34.2

        with patch(
            "app.services.voice_intelligence_service.data_fetcher_service.fetch_climate_baseline",
            return_value={"is_live": True, "current": {"temperature_2m": 33.0}},
        ):
            live_res = _fetch_weather_facts(db, "Palakkad", 10.8, 76.7)
        assert live_res["data_quality"] == "ok"
        assert live_res["weather"]["spatial_precision"] == "FARM_COORDINATES"
    finally:
        db.delete(obs)
        db.commit()
        db.close()


def test_chat_endpoint_grounds_prompt_in_db_mandi_prices_and_ml_fallback():
    db = SessionLocal()
    row = MarketPriceTrend(
        commodity_name="Banana",
        sector="CROP",
        state="Kerala",
        district="TestGroundPalakkad",
        mandi_name="Palakkad Mandi",
        observation_date=date(2026, 12, 15),
        modal_price=Decimal("4200.00"),
        min_price=Decimal("3900.00"),
        max_price=Decimal("4500.00"),
        price_unit="quintal",
        official_source="Agmarknet",
        source_id="test_ai_grounding",
        data_quality="HISTORICAL",
        validation_status="VALID",
        is_live=False,
        dedupe_key="test-ai-grounding-banana-2026-12-15",
    )
    db.add(row)
    db.commit()
    captured = {}

    def fake_llm(prompt, system_message=""):
        captured["payload"] = json.loads(prompt)
        return "Banana is Rs.4200 per quintal at Palakkad Mandi (2026-12-15)."

    try:
        client = TestClient(app)
        with patch("app.routers.advisory.llm_client.generate_response", side_effect=fake_llm):
            resp = client.post(
                "/api/v1/advisory/chat",
                json={
                    "question": "What is the price of banana today?",
                    "state": "India",
                    "district": "TestGroundPalakkad",
                    "language": "en",
                },
            )
        assert resp.status_code == 200
        assert "4200" in resp.json()["answer"]
        assert captured["payload"]["intent"] == "market_price"
        assert captured["payload"]["detected_crop"] == "banana"
        assert captured["payload"]["data_quality"] == "ok"
        assert captured["payload"]["grounded_facts"]["prices"][0]["price_inr_per_quintal"] == 4200.0

        with patch(
            "app.routers.advisory.llm_client.generate_response",
            return_value=llm_client.UNAVAILABLE_RESPONSE,
        ):
            ml_resp = client.post(
                "/api/v1/advisory/chat",
                json={
                    "question": "വാഴ വില എത്രയാണ്?",
                    "state": "Kerala",
                    "district": "TestGroundPalakkad",
                    "language": "ml",
                },
            )
        assert ml_resp.status_code == 200
        assert "4200" in ml_resp.json()["answer"]
        assert "Palakkad Mandi" in ml_resp.json()["answer"]
        assert "2026-12-15" in ml_resp.json()["answer"]

        with patch(
            "app.services.voice_intelligence_service.llm_client.generate_response",
            return_value=llm_client.UNAVAILABLE_RESPONSE,
        ):
            voice_ml = answer_voice_query(
                db=db,
                question="വാഴ വില എത്രയാണ്?",
                state="Kerala",
                district="TestGroundPalakkad",
            )
        assert voice_ml["language"] == "ml"
        assert voice_ml["crop"] == "banana"
        assert voice_ml["intent"] == "market_price"
        assert voice_ml["data_quality"] == "ok"
    finally:
        db.delete(row)
        db.commit()
        db.close()


def test_fetch_input_costs_returns_newest_fuel_effective_date():
    db = SessionLocal()
    now = datetime.now(timezone.utc)
    older = FuelPriceIndex(
        state="Kerala",
        district="TestFuelDist",
        diesel_rate_per_liter=88.0,
        petrol_rate_per_liter=98.0,
        effective_date=date(2024, 1, 1),
        updated_at=now - timedelta(days=10),
        dedupe_key="test-fuel-older",
    )
    undated = FuelPriceIndex(
        state="Kerala",
        district="TestFuelDist",
        diesel_rate_per_liter=85.0,
        petrol_rate_per_liter=95.0,
        effective_date=None,
        updated_at=now,
        dedupe_key="test-fuel-undated",
    )
    newer = FuelPriceIndex(
        state="Kerala",
        district="TestFuelDist",
        diesel_rate_per_liter=95.5,
        petrol_rate_per_liter=105.5,
        effective_date=date(2026, 12, 10),
        updated_at=now - timedelta(days=2),
        dedupe_key="test-fuel-newer",
    )
    db.add_all([older, undated, newer])
    db.commit()
    try:
        res = data_fetcher_service.fetch_input_costs("TestFuelDist")
        assert res["diesel_price_per_liter"] == 95.5
    finally:
        db.delete(older)
        db.delete(undated)
        db.delete(newer)
        db.commit()
        db.close()


def test_verifier_short_circuits_on_unavailable_strategy():
    with patch.object(verifier_agent.llm, "generate_response") as mock_llm:
        assert (
            verifier_agent.verify_and_localize(
                llm_client.UNAVAILABLE_RESPONSE, "Kerala", "Palakkad"
            )
            == llm_client.UNAVAILABLE_RESPONSE
        )
        assert verifier_agent.verify_and_localize("", "Kerala", "Palakkad") == llm_client.UNAVAILABLE_RESPONSE
        mock_llm.assert_not_called()


def test_advisory_agent_uses_price_forecaster_when_db_provided():
    db = SessionLocal()
    intelligence = {
        "district": "Palakkad",
        "environment": {
            "climate": {
                "avg_max_temperature_c": 33,
                "total_precipitation_mm": 120,
                "climate_condition": "Warm",
            }
        },
        "economics": {
            "input_costs": {
                "diesel_price_per_liter": 95.0,
                "labour_rate_per_day": None,
                "urea_bag_price": None,
            }
        },
    }
    portfolio = {"plots": [{"crops_currently_grown": ["Banana"]}]}
    try:
        with patch.object(
            advisory_agent.data_checker, "gather_district_data", return_value=intelligence
        ), patch.object(
            advisory_agent.dl_client, "get_price_forecast"
        ) as mock_stub, patch(
            "app.intelligence.forecasting.price_forecaster.price_forecaster_service.forecast_harvest_price",
            return_value={"status": "available", "expected_price": 4300.0},
        ) as mock_fc, patch.object(
            advisory_agent.llm, "generate_response", return_value="strategy"
        ):
            assert (
                advisory_agent.generate_strategy(1, "Palakkad", 10.78, 76.65, portfolio, db=db)
                == "strategy"
            )
        mock_stub.assert_not_called()
        mock_fc.assert_called_once()
        assert mock_fc.call_args.kwargs["horizon"] == 1
    finally:
        db.close()
