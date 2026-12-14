"""Comprehensive tests for Phase 1 Data Reliability, Ingestion, Validation, and Provenance."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid
from unittest.mock import MagicMock, patch

import httpx
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.ingestion.cost_ingestor import CostIngestor
from app.intelligence.ingestion.market_ingestor import MarketIngestor
from app.intelligence.ingestion.weather_ingestor import WeatherIngestor
from app.intelligence.processing.validator import (
    detect_price_outlier,
    validate_cost_record,
    validate_market_record,
    validate_weather_record,
)
from app.main import app
from app.models.climate import WeatherObservation
from app.models.economics import CultivationCostRecord, MarketPriceRawRecord, MarketPriceTrend
from app.services.agmarknet_fetcher import AgmarknetFetcher, RateLimitError
from app.services.data_fetcher import DataFetcherService


client = TestClient(app)


def test_agmarknet_valid_api_response_ingests_with_live_quality():
    """Valid data.gov.in response normalizes aliases, preserves variety/grade, archives raw JSON, and marks LIVE."""
    fetcher = AgmarknetFetcher(timeout_seconds=5, max_retries=1)
    fetcher.api_key = "test-valid-key"
    today_str = datetime.now(timezone.utc).date().strftime("%d/%m/%Y")
    unique_mandi = f"Palakkad APMC {uuid.uuid4().hex[:6]}"

    mock_payload = {
        "records": [
            {
                "state": "Kerala",
                "district": "Palakkad",
                "market": unique_mandi,
                "commodity": "Paddy(Dhan)(Common)",
                "variety": "Jyothi",
                "grade": "FAQ",
                "arrival_date": today_str,
                "min_price": "2650",
                "max_price": "2950",
                "modal_price": "2820",
                "arrival_quantity": "145.5",
            }
        ]
    }

    with patch("httpx.Client") as mock_http:
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = mock_payload
        mock_http.return_value.__enter__.return_value.get.return_value = resp

        records = fetcher.fetch_from_data_gov_api(district="Palakkad", state="Kerala")

    assert len(records) == 1
    assert records[0]["is_live"] is True
    assert records[0]["variety"] == "Jyothi"
    assert records[0]["fetched_at"] is not None

    db = SessionLocal()
    try:
        ingestor = MarketIngestor(fetcher=fetcher)
        run = ingestor.ingest_records(db, records)
        assert run.status == "SUCCESS"
        assert run.records_inserted == 1
        assert run.records_rejected == 0

        stored = (
            db.query(MarketPriceTrend)
            .filter(MarketPriceTrend.mandi_name == unique_mandi)
            .one()
        )
        assert stored.commodity_name == "Paddy (Dhan) Common"
        assert stored.variety == "Jyothi"
        assert stored.grade == "FAQ"
        assert stored.arrival_quantity == 145.5
        assert stored.data_quality == DataQuality.LIVE.value
        assert stored.is_live is True
        assert stored.dedupe_key is not None

        raw_count = db.query(MarketPriceRawRecord).filter(
            MarketPriceRawRecord.source_name == "Agmarknet Live API (data.gov.in)"
        ).count()
        assert raw_count >= 1
    finally:
        db.close()


def test_empty_api_response_skips_without_fabricating_rows():
    """Empty data.gov.in payload produces SKIPPED run and inserts zero rows."""
    fetcher = AgmarknetFetcher(timeout_seconds=5, max_retries=1)
    fetcher.api_key = "test-valid-key"
    db = SessionLocal()
    try:
        before_count = db.query(MarketPriceTrend).count()
        with patch("httpx.Client") as mock_http:
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"records": []}
            mock_http.return_value.__enter__.return_value.get.return_value = resp

            ingestor = MarketIngestor(fetcher=fetcher)
            run = ingestor.ingest_district(db, district="Palakkad", state="Kerala")

        after_count = db.query(MarketPriceTrend).count()
        assert run.status == "SKIPPED"
        assert run.records_inserted == 0
        assert after_count == before_count
    finally:
        db.close()


def test_missing_fetched_at_and_missing_required_fields():
    """Missing fetched_at does not crash; missing required commodity/date/source rejects cleanly."""
    today = datetime.now(timezone.utc).date().isoformat()
    # Missing fetched_at is handled & flagged, not crashed
    res_missing_fetched = validate_market_record(
        {
            "commodity_name": "Coconut",
            "district": "Palakkad",
            "state": "Kerala",
            "mandi_name": "Alathur Mandi",
            "modal_price": 32.0,
            "price_unit": "piece",
            "observation_date": today,
            "official_source": "Agmarknet APMC",
            "is_live": False,
        }
    )
    assert res_missing_fetched.status == ValidationStatus.FLAGGED
    assert res_missing_fetched.normalized is not None
    assert res_missing_fetched.normalized["fetched_at"] is not None

    # Missing observation_date and commodity_name must be REJECTED
    res_invalid = validate_market_record({"modal_price": 100.0, "district": "Palakkad"})
    assert res_invalid.status == ValidationStatus.REJECTED
    assert res_invalid.normalized is None
    assert any("commodity_name" in r for r in res_invalid.reasons)
    assert any("observation_date" in r for r in res_invalid.reasons)


def test_invalid_prices_and_units_rejected():
    """Negative prices, inverted min>max, and invalid units are strictly rejected."""
    today = datetime.now(timezone.utc).date().isoformat()
    neg = validate_market_record({
        "commodity_name": "Banana",
        "district": "Palakkad",
        "mandi_name": "Palakkad Mandi",
        "modal_price": -50.0,
        "price_unit": "quintal",
        "observation_date": today,
        "official_source": "Test Source",
    })
    assert neg.status == ValidationStatus.REJECTED

    inverted = validate_market_record({
        "commodity_name": "Banana",
        "district": "Palakkad",
        "mandi_name": "Palakkad Mandi",
        "modal_price": 3000.0,
        "min_price": 3500.0,
        "max_price": 2500.0,
        "price_unit": "quintal",
        "observation_date": today,
        "official_source": "Test Source",
    })
    assert inverted.status == ValidationStatus.REJECTED

    bad_unit = validate_market_record({
        "commodity_name": "Banana",
        "district": "Palakkad",
        "mandi_name": "Palakkad Mandi",
        "modal_price": 3000.0,
        "price_unit": "crate_unknown",
        "observation_date": today,
        "official_source": "Test Source",
    })
    assert bad_unit.status == ValidationStatus.REJECTED


def test_duplicate_records_idempotent_and_historical_dates_preserved():
    """
    Re-ingesting identical observation skips duplicates; ingesting a second date
    APPENDS a new row without overwriting the prior day's historical price.
    """
    mandi = f"Alathur Test {uuid.uuid4().hex[:6]}"
    day1 = (datetime.now(timezone.utc).date() - timedelta(days=2)).isoformat()
    day2 = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()

    rec_day1 = {
        "commodity_name": "Banana (Nendran)",
        "district": "Palakkad",
        "state": "Kerala",
        "mandi_name": mandi,
        "modal_price": 4100.0,
        "min_price": 3800.0,
        "max_price": 4300.0,
        "price_unit": "quintal",
        "observation_date": day1,
        "official_source": "Agmarknet Live API (data.gov.in)",
        "fetched_at": datetime.now(timezone.utc),
        "is_live": False,
    }
    rec_day2 = {
        **rec_day1,
        "modal_price": 4350.0,
        "max_price": 4500.0,
        "observation_date": day2,
    }

    db = SessionLocal()
    try:
        ingestor = MarketIngestor()
        run1 = ingestor.ingest_records(db, [rec_day1])
        assert run1.records_inserted == 1

        # Re-ingest duplicate day1
        run_dup = ingestor.ingest_records(db, [rec_day1])
        assert run_dup.records_inserted == 0
        assert run_dup.records_skipped_duplicate == 1

        # Ingest day2 -> must APPEND, never overwrite day1
        run2 = ingestor.ingest_records(db, [rec_day2])
        assert run2.records_inserted == 1

        rows = (
            db.query(MarketPriceTrend)
            .filter(MarketPriceTrend.mandi_name == mandi)
            .order_by(MarketPriceTrend.observation_date.asc())
            .all()
        )
        assert len(rows) == 2
        assert float(rows[0].modal_price) == 4100.0
        assert float(rows[1].modal_price) == 4350.0

        # /market/history returns both chronological observations
        hist_resp = client.get("/api/v1/market/history", params={"crop": "Banana (Nendran)", "district": "Palakkad"})
        assert hist_resp.status_code == 200
        hist_prices = [h["modal_price"] for h in hist_resp.json()["history"] if h["mandi"] == mandi]
        assert hist_prices == [4100.0, 4350.0]

        # /market/prices returns latest snapshot (day2 = 4350.0) per commodity/mandi
        prices_resp = client.get("/api/v1/market/prices", params={"district": "Palakkad", "crop": "Banana"})
        assert prices_resp.status_code == 200
        matching = [p for p in prices_resp.json() if p["mandi_name"] == mandi]
        assert len(matching) == 1
        assert matching[0]["modal_price"] == 4350.0
    finally:
        db.close()


def test_api_timeout_and_rate_limit_handled_gracefully():
    """Timeout and HTTP 429 rate limit log failure into IngestionRun without crashing."""
    fetcher = AgmarknetFetcher(timeout_seconds=1, max_retries=2)
    fetcher.api_key = "test-valid-key"
    db = SessionLocal()
    try:
        with patch("httpx.Client") as mock_http, patch("time.sleep"):
            mock_http.return_value.__enter__.return_value.get.side_effect = httpx.TimeoutException("Timed out")
            ingestor = MarketIngestor(fetcher=fetcher)
            run_timeout = ingestor.ingest_district(db, district="Palakkad")
        assert run_timeout.status == "FAILED"
        assert "timed out" in (run_timeout.error_message or "").lower()

        with patch("httpx.Client") as mock_http, patch("time.sleep"):
            rate_resp = MagicMock()
            rate_resp.status_code = 429
            rate_resp.headers = {"Retry-After": "1"}
            mock_http.return_value.__enter__.return_value.get.return_value = rate_resp
            ingestor = MarketIngestor(fetcher=fetcher)
            run_429 = ingestor.ingest_district(db, district="Palakkad")
        assert run_429.status == "FAILED"
        assert "429" in (run_429.error_message or "")
    finally:
        db.close()


def test_fallback_data_never_marked_live_or_fresh():
    """Archival fallback from AgmarknetFetcher / DataFetcherService is never marked is_live or is_fresh."""
    fetcher = AgmarknetFetcher()
    fetcher.api_key = ""
    fallback = fetcher.fetch_live_mandi_prices(district="Palakkad", allow_archive_fallback=True)
    assert len(fallback) > 0
    for item in fallback:
        assert "fetched_at" in item
        assert item["fetched_at"] is None
        assert item["is_live"] is False
        assert item["is_fresh"] is False
        assert item["data_quality"] == DataQuality.STALE.value

    # Ensure DataFetcherService does not overwrite is_fresh=True when DB has no rows
    service = DataFetcherService()
    with patch("app.services.agmarknet_fetcher.agmarknet_fetcher.fetch_live_mandi_prices", return_value=fallback):
        # Use a district unlikely to have DB rows in isolated test or mock DB empty
        with patch("sqlalchemy.orm.query.Query.all", return_value=[]):
            df_items = service.fetch_mandi_prices("Palakkad")
    assert len(df_items) > 0
    for entry in df_items:
        assert entry["is_live"] is False
        assert entry["is_fresh"] is False
        assert entry["data_quality"] == DataQuality.STALE.value


def test_outlier_price_spike_is_flagged_and_retained_not_deleted():
    """IQR / MAD outlier detection flags sudden price spike for review without deleting it."""
    hist = [2800.0, 2820.0, 2850.0, 2790.0, 2810.0, 2840.0]
    outlier_msg = detect_price_outlier(9500.0, hist)
    assert outlier_msg is not None
    assert "IQR" in outlier_msg or "MAD" in outlier_msg

    mandi = f"Outlier Mandi {uuid.uuid4().hex[:6]}"
    today = datetime.now(timezone.utc).date()
    batch = [
        {
            "commodity_name": "Paddy (Dhan) Common",
            "district": "Palakkad",
            "state": "Kerala",
            "mandi_name": mandi,
            "modal_price": p,
            "min_price": p - 100,
            "max_price": p + 100,
            "price_unit": "quintal",
            "observation_date": (today - timedelta(days=len(hist) - idx)).isoformat(),
            "official_source": "Agmarknet Live API",
            "fetched_at": datetime.now(timezone.utc),
            "is_live": True,
        }
        for idx, p in enumerate(hist)
    ]

    db = SessionLocal()
    try:
        ingestor = MarketIngestor()
        ingestor.ingest_records(db, batch)
        spike_run = ingestor.ingest_records(
            db,
            [
                {
                    "commodity_name": "Paddy (Dhan) Common",
                    "district": "Palakkad",
                    "state": "Kerala",
                    "mandi_name": mandi,
                    "modal_price": 9500.0,
                    "min_price": 9000.0,
                    "max_price": 9800.0,
                    "price_unit": "quintal",
                    "observation_date": today.isoformat(),
                    "official_source": "Agmarknet Live API",
                    "fetched_at": datetime.now(timezone.utc),
                    "is_live": True,
                }
            ],
        )
        assert spike_run.records_inserted == 1
        assert spike_run.records_flagged == 1
        flagged_row = (
            db.query(MarketPriceTrend)
            .filter(MarketPriceTrend.mandi_name == mandi, MarketPriceTrend.observation_date == today)
            .one()
        )
        assert flagged_row.validation_status == ValidationStatus.FLAGGED.value
        assert "outlier" in (flagged_row.validation_notes or "").lower()
    finally:
        db.close()


def test_weather_historical_ingestion_validation_and_none_alert_guard():
    """Open-Meteo archive weather ingests idempotently; invalid weather rejected; None temps don't crash alerts."""
    # None temperature guard
    alerts = DataFetcherService._build_weather_alerts(
        [{"date": "2026-12-01", "temperature_min_c": None, "temperature_max_c": None, "precipitation_mm": 60.0}]
    )
    assert len(alerts) == 1 and alerts[0]["type"] == "heavy_rain"

    # Invalid weather rejection
    bad_w = validate_weather_record({
        "district": "Palakkad",
        "latitude": 10.78,
        "longitude": 76.65,
        "observation_date": "2026-11-25",
        "rainfall_mm": -5.0,
        "relative_humidity_pct": 120.0,
    })
    assert bad_w.status == ValidationStatus.REJECTED

    mock_archive = {
        "daily": {
            "time": ["2026-11-20", "2026-11-21"],
            "precipitation_sum": [12.4, 0.0],
            "temperature_2m_max": [33.1, 34.0],
            "temperature_2m_min": [23.5, 24.1],
            "temperature_2m_mean": [28.0, 28.8],
            "relative_humidity_2m_mean": [78.0, 74.0],
            "wind_speed_10m_max": [11.2, 9.8],
            "shortwave_radiation_sum": [17.5, 19.2],
            "et0_fao_evapotranspiration": [3.9, 4.3],
        },
        "hourly": {
            "time": ["2026-11-20T00:00", "2026-11-20T01:00"],
            "soil_moisture_0_to_7cm": [0.31, 0.33],
        },
    }

    ingestor = WeatherIngestor(timeout_seconds=5, max_retries=1)
    with patch.object(ingestor, "_http_get_with_retry", return_value=mock_archive):
        records = ingestor.fetch_historical_weather(
            latitude=10.7867,
            longitude=76.6547,
            district="Palakkad",
            state="Kerala",
            start_date=date(2026, 11, 20),
            end_date=date(2026, 11, 21),
        )
    assert len(records) == 2
    assert records[0]["soil_moisture_0_to_7cm"] == 0.32

    db = SessionLocal()
    try:
        run1 = ingestor.ingest_observations(db, records)
        assert run1.records_inserted == 2
        run2 = ingestor.ingest_observations(db, records)
        assert run2.records_inserted == 0
        assert run2.records_skipped_duplicate == 2

        wh_resp = client.get("/api/v1/weather/history", params={"district": "Palakkad"})
        assert wh_resp.status_code == 200
        wh_json = wh_resp.json()
        assert wh_json["status"] == "available"
        assert wh_json["spatial_precision"] == "DISTRICT_CENTROID"
        assert len(wh_json["observations"]) >= 2
    finally:
        db.close()


def test_cultivation_cost_preserves_effective_dates_and_rejects_bad_units():
    """CultivationCostRecord appends effective-date snapshots without overwriting and enforces units."""
    bad_cost = validate_cost_record({
        "crop": "Paddy",
        "cost_category": "seed_cost",
        "amount": 1800,
        "unit": "bucket",
        "district": "Palakkad",
        "effective_date": "2026-06-01",
        "source": "KAU Cost of Cultivation",
    })
    assert bad_cost.status == ValidationStatus.REJECTED

    uid = uuid.uuid4().hex[:6]
    c1 = {
        "crop": f"Paddy-{uid}",
        "cost_category": "seed_cost",
        "amount": "1850.00",
        "unit": "INR/acre",
        "state": "Kerala",
        "district": "Palakkad",
        "effective_date": "2026-06-01",
        "source": "Kerala Dept of Agriculture",
    }
    c2 = {
        **c1,
        "amount": "1950.00",
        "effective_date": "2026-10-01",
    }

    db = SessionLocal()
    try:
        ingestor = CostIngestor()
        r1 = ingestor.ingest_records(db, [c1, c2])
        assert r1.records_inserted == 2
        rows = (
            db.query(CultivationCostRecord)
            .filter(CultivationCostRecord.crop == f"Paddy-{uid}")
            .order_by(CultivationCostRecord.effective_date.asc())
            .all()
        )
        assert len(rows) == 2
        assert rows[0].amount == Decimal("1850.00")
        assert rows[1].amount == Decimal("1950.00")
    finally:
        db.close()


def test_data_quality_status_endpoint_reports_honest_summary():
    """GET /api/v1/data-quality/status returns dataset quality and recent ingestion runs."""
    resp = client.get("/api/v1/data-quality/status")
    assert resp.status_code == 200
    data = resp.json()
    assert "datasets" in data
    assert "market_prices" in data["datasets"]
    assert "weather_observations" in data["datasets"]
    assert "cultivation_costs" in data["datasets"]
    assert "recent_ingestion_runs" in data

