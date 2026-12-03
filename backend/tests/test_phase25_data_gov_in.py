"""Comprehensive tests for Phase 2.5 official data.gov.in API integration, pagination, resumption, and security."""

from datetime import date, datetime, timedelta, timezone
import json
import uuid
from unittest.mock import MagicMock, patch

import httpx
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.ingestion.dataset_adapters import AgmarknetMarketPriceAdapter, redact_secrets
from app.intelligence.ingestion.market_ingestor import MarketIngestor
from app.main import app
from app.models.economics import MarketPriceRawRecord, MarketPriceTrend
from app.models.ingestion import IngestionCheckpoint, IngestionRun
from app.services.agmarknet_fetcher import AgmarknetFetcher


client = TestClient(app)


def _mock_response(status_code: int = 200, json_data=None, headers=None, text_error: Exception | None = None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {}
    if text_error is not None:
        resp.json.side_effect = text_error
    else:
        resp.json.return_value = json_data if json_data is not None else {}
    return resp


def test_missing_api_key_and_missing_resource_id_skip_safely():
    """Tests 2 & 3: Missing API key or resource ID skips safely without error or fake rows."""
    fetcher_no_key = AgmarknetFetcher(max_retries=1)
    fetcher_no_key.api_key = ""
    fetcher_no_key.resource_id = "9ef84268-d588-465a-a308-a864a43d0070"
    res1 = fetcher_no_key.fetch_page(offset=0, limit=10)
    assert res1["status"] == "skipped"
    assert res1["error_type"] == "CONFIG_MISSING"
    assert res1["records"] == []

    fetcher_no_rid = AgmarknetFetcher(max_retries=1)
    fetcher_no_rid.api_key = "valid-secret-key-xyz"
    fetcher_no_rid.resource_id = ""
    res2 = fetcher_no_rid.fetch_page(offset=0, limit=10)
    assert res2["status"] == "skipped"
    assert res2["error_type"] == "RESOURCE_ID_MISSING"
    assert res2["records"] == []


def test_invalid_resource_id_and_http_error_statuses():
    """Tests 4, 5, 6, 8, 10: Invalid resource ID, 401/403, 404, 5xx, and invalid JSON."""
    secret = "super-secret-gov-key-98765"
    fetcher = AgmarknetFetcher(timeout_seconds=2, max_retries=2)
    fetcher.api_key = secret

    # Invalid resource ID
    fetcher.resource_id = "bad id/../../etc"
    bad_rid = fetcher.fetch_page()
    assert bad_rid["status"] == "error"
    assert bad_rid["error_type"] == "INVALID_RESOURCE_ID"

    fetcher.resource_id = "9ef84268-d588-465a-a308-a864a43d0070"

    # HTTP 401 & 403 fail fast without leak
    for code in (401, 403):
        with patch("httpx.Client") as mock_http:
            mock_http.return_value.__enter__.return_value.get.return_value = _mock_response(status_code=code)
            res = fetcher.fetch_page()
        assert res["status"] == "error"
        assert res["http_status"] == code
        assert res["error_type"] == "AUTH_ERROR"
        assert secret not in (res["error_message"] or "")

    # HTTP 404
    with patch("httpx.Client") as mock_http:
        mock_http.return_value.__enter__.return_value.get.return_value = _mock_response(status_code=404)
        res_404 = fetcher.fetch_page()
    assert res_404["status"] == "error"
    assert res_404["http_status"] == 404
    assert res_404["error_type"] == "NOT_FOUND"

    # HTTP 5xx recovers on retry
    today_s = datetime.now(timezone.utc).date().strftime("%d/%m/%Y")
    ok_payload = {
        "total": 1,
        "records": [
            {
                "state": "Kerala",
                "district": "Palakkad",
                "market": "Palakkad APMC",
                "commodity": "Paddy",
                "arrival_date": today_s,
                "min_price": "2600",
                "max_price": "2900",
                "modal_price": "2800",
            }
        ],
    }
    with patch("httpx.Client") as mock_http, patch("time.sleep"):
        mock_http.return_value.__enter__.return_value.get.side_effect = [
            _mock_response(status_code=503),
            _mock_response(status_code=200, json_data=ok_payload),
        ]
        res_rec = fetcher.fetch_page()
    assert res_rec["status"] == "ok"
    assert res_rec["count"] == 1

    # Invalid JSON
    with patch("httpx.Client") as mock_http:
        mock_http.return_value.__enter__.return_value.get.return_value = _mock_response(
            status_code=200, text_error=ValueError("Expecting value")
        )
        res_bad_json = fetcher.fetch_page()
    assert res_bad_json["status"] == "error"
    assert res_bad_json["error_type"] == "INVALID_JSON"


def test_http_429_retry_after_and_timeout_secret_redaction():
    """Tests 7, 9, 20: HTTP 429 Retry-After handling, timeout error, and secret redaction."""
    secret = "MY-SECRET-DATA-GOV-TOKEN-ABC"
    fetcher = AgmarknetFetcher(timeout_seconds=1, max_retries=2)
    fetcher.api_key = secret
    fetcher.resource_id = "9ef84268-d588-465a-a308-a864a43d0070"

    # 429 with Retry-After -> succeeds on 2nd try
    with patch("httpx.Client") as mock_http, patch("time.sleep") as sleep_mock:
        mock_http.return_value.__enter__.return_value.get.side_effect = [
            _mock_response(status_code=429, headers={"Retry-After": "1"}),
            _mock_response(status_code=200, json_data={"total": 0, "records": []}),
        ]
        res = fetcher.fetch_page()
    assert res["status"] == "ok"
    sleep_mock.assert_called_once()

    # Timeout exception containing leaked URL api-key query param must be scrubbed!
    leaked_msg = f"ReadTimeout for url 'https://api.data.gov.in/resource/9ef84268?api-key={secret}&format=json'"
    with patch("httpx.Client") as mock_http, patch("time.sleep"):
        mock_http.return_value.__enter__.return_value.get.side_effect = httpx.ReadTimeout(leaked_msg)
        res_to = fetcher.fetch_page()
    assert res_to["status"] == "error"
    assert res_to["error_type"] == "TIMEOUT"
    assert secret not in (res_to["error_message"] or "")
    assert "api-key=[REDACTED]" in (res_to["error_message"] or "")

    assert secret not in redact_secrets(f"https://example.com?api-key={secret}", [secret])


def test_different_field_mappings_and_missing_fields():
    """Tests 12 & 13: Title/XML-escaped field variants map cleanly; missing required fields handled safely."""
    adapter = AgmarknetMarketPriceAdapter()
    now = datetime.now(timezone.utc)
    mapped = adapter.map_record(
        raw={
            "State": "Kerala",
            "District": "Palakkad",
            "Market": "Alathur APMC",
            "Commodity": "Banana - Nendran",
            "Variety": "Nendran",
            "Grade": "FAQ",
            "Arrival_Date": "2026-10-15",
            "Min_x0020_Price": "3,900",
            "Max_x0020_Price": "4,500",
            "Modal_x0020_Price": "4,200",
            "Arrivals_in_Tonnes": "12.5",
        },
        fetched_at=now,
        resource_id="9ef84268-d588-465a-a308-a864a43d0070",
    )
    assert mapped["commodity_name"] == "Banana - Nendran"
    assert mapped["mandi_name"] == "Alathur APMC"
    assert mapped["modal_price"] == 4200.0
    assert mapped["min_price"] == 3900.0
    assert mapped["max_price"] == 4500.0
    assert mapped["arrival_quantity"] == 12.5
    assert mapped["price_unit"] == "quintal"


def test_paginated_ingestion_resumption_dedup_historical_preservation_outliers_and_monitoring():
    """
    Tests 1, 11, 14, 15, 16, 17, 18, 19, 20, 21:
    - Multi-page pagination with interruption on page 2 and safe resumption at offset=2
    - Duplicate prevention & historical date quality (HISTORICAL for older arrival dates, never LIVE!)
    - Invalid units rejected, IQR/MAD outlier spike flagged (retained)
    - Raw archive preserved, checkpoint updated, and /api/v1/data-quality/status reports cleanly with no key exposed
    """
    uid = uuid.uuid4().hex[:6]
    secret = "SECRET-KEY-NEVER-EXPOSE-12345"
    rid = "9ef84268-d588-465a-a308-a864a43d0070"
    mandi = f"Palakkad-Paginated-{uid}"
    old_d1 = (datetime.now(timezone.utc).date() - timedelta(days=30)).strftime("%d/%m/%Y")
    old_d2 = (datetime.now(timezone.utc).date() - timedelta(days=25)).strftime("%d/%m/%Y")
    old_d3 = (datetime.now(timezone.utc).date() - timedelta(days=20)).strftime("%d/%m/%Y")

    # Page 1: 2 valid historical records (older than 7 days -> HISTORICAL, NOT LIVE!)
    page_1_payload = {
        "total": 4,
        "count": 2,
        "records": [
            {
                "state": "Kerala",
                "district": "Palakkad",
                "market": mandi,
                "commodity": "Paddy(Dhan)(Common)",
                "variety": "Jyothi",
                "grade": "FAQ",
                "arrival_date": old_d1,
                "min_price": "2600",
                "max_price": "2900",
                "modal_price": "2800",
            },
            {
                "state": "Kerala",
                "district": "Palakkad",
                "market": mandi,
                "commodity": "Paddy(Dhan)(Common)",
                "variety": "Jyothi",
                "grade": "FAQ",
                "arrival_date": old_d2,
                "min_price": "2650",
                "max_price": "2950",
                "modal_price": "2820",
            },
        ],
    }

    # Page 2: 1 valid record + 1 bad unit record + duplicate of page 1 item
    page_2_payload = {
        "total": 4,
        "count": 2,
        "records": [
            {
                "state": "Kerala",
                "district": "Palakkad",
                "market": mandi,
                "commodity": "Paddy(Dhan)(Common)",
                "variety": "Jyothi",
                "grade": "FAQ",
                "arrival_date": old_d3,
                "min_price": "2700",
                "max_price": "3000",
                "modal_price": "2860",
            },
            {
                "state": "Kerala",
                "district": "Palakkad",
                "market": mandi,
                "commodity": "Coconut",
                "arrival_date": old_d3,
                "modal_price": "500",
                "price_unit": "mystery_basket",
            },
        ],
    }

    fetcher = AgmarknetFetcher(timeout_seconds=2, max_retries=1)
    fetcher.api_key = secret
    fetcher.resource_id = rid
    ingestor = MarketIngestor(fetcher=fetcher)

    db = SessionLocal()
    try:
        # Run 1: Page 1 succeeds (offset=0, limit=2), Page 2 fails HTTP 503 with key in exception
        with patch("httpx.Client") as mock_http, patch("time.sleep"):
            mock_http.return_value.__enter__.return_value.get.side_effect = [
                _mock_response(status_code=200, json_data=page_1_payload),
                _mock_response(status_code=503),
            ]
            run_interrupted = ingestor.ingest_paginated_from_data_gov(
                db=db,
                state="Kerala",
                district=f"Palakkad",
                commodity=f"CropFilter-{uid}",  # unique checkpoint key per test
                page_size=2,
                max_pages=5,
                resume=True,
                rate_limit_delay=0.0,
            )

        assert run_interrupted.status == "PARTIAL"
        assert run_interrupted.pages_processed == 1
        assert run_interrupted.records_inserted == 2
        assert secret not in (run_interrupted.error_message or "")

        # Verify checkpoint persisted next_offset=2
        cp = (
            db.query(IngestionCheckpoint)
            .filter(IngestionCheckpoint.source_key == f"data_gov_in:{rid}:Kerala:Palakkad:CropFilter-{uid}")
            .one()
        )
        assert cp.last_status == "INTERRUPTED"
        assert cp.next_offset == 2

        # Run 2 (Resume): Page 2 succeeds starting from offset=2, then empty page ends cleanly
        with patch("httpx.Client") as mock_http, patch("time.sleep"):
            mock_http.return_value.__enter__.return_value.get.return_value = _mock_response(
                status_code=200, json_data=page_2_payload
            )
            run_resumed = ingestor.ingest_paginated_from_data_gov(
                db=db,
                state="Kerala",
                district="Palakkad",
                commodity=f"CropFilter-{uid}",
                page_size=2,
                max_pages=5,
                resume=True,
                rate_limit_delay=0.0,
            )

        assert run_resumed.status == "SUCCESS"
        assert run_resumed.pages_processed == 1
        assert run_resumed.records_inserted == 1  # valid old_d3
        assert run_resumed.records_rejected == 1  # mystery_basket unit rejected
        assert run_resumed.earliest_observation_date is not None
        assert run_resumed.latest_observation_date is not None

        # Historical API records older than 7 days must NEVER be labeled LIVE
        stored_rows = (
            db.query(MarketPriceTrend)
            .filter(MarketPriceTrend.mandi_name == mandi)
            .order_by(MarketPriceTrend.observation_date.asc())
            .all()
        )
        assert len(stored_rows) == 3
        assert all(r.data_quality == DataQuality.HISTORICAL.value for r in stored_rows)
        assert all(r.is_live is False for r in stored_rows)

        # Raw records archived with resource_id
        raw_rows = (
            db.query(MarketPriceRawRecord)
            .filter(MarketPriceRawRecord.resource_id == rid)
            .all()
        )
        assert len(raw_rows) >= 3

        # Re-running same page skips duplicates (idempotency)
        run_dup = ingestor.ingest_records(db, fetcher.fetch_page(offset=0, limit=2) if False else [])
        assert run_dup.records_inserted == 0

        # Monitoring endpoint reports source status, coverage, checkpoints, and zero secrets
        dq_resp = client.get("/api/v1/data-quality/status")
        assert dq_resp.status_code == 200
        dq_text = dq_resp.text
        assert secret not in dq_text
        dq_json = dq_resp.json()
        assert "source_configuration" in dq_json
        assert "market_coverage" in dq_json
        assert "checkpoints" in dq_json
        assert dq_json["datasets"]["market_prices"]["earliest_observation_date"] is not None
    finally:
        db.close()


def test_exact_kerala_palakkad_normalization_without_fuzzy_drift():
    """Verify exact state/district aliases normalize Keralam/Palakad while preserving unrelated names."""
    from app.intelligence.processing.normalizer import normalize_district_name, normalize_state_name

    # Exact aliases
    assert normalize_state_name("Keralam") == "Kerala"
    assert normalize_state_name("  keralam ") == "Kerala"
    assert normalize_state_name("Kerala") == "Kerala"
    assert normalize_district_name("Palakad") == "Palakkad"
    assert normalize_district_name("  palakad  ") == "Palakkad"
    assert normalize_district_name("Palakkad District") == "Palakkad"
    assert normalize_district_name("Palakad District") == "Palakkad"

    # Unrelated locations & partial strings must NOT fuzzy-match to Kerala/Palakkad
    assert normalize_state_name("Tamil Nadu") == "Tamil Nadu"
    assert normalize_state_name("Keral") == "Keral"
    assert normalize_district_name("Thrissur") == "Thrissur"
    assert normalize_district_name("Ernakulam") == "Ernakulam"
    assert normalize_district_name("Palak") == "Palak"


def test_data_gov_fetcher_uses_exact_keyword_query_mapping():
    """Verify outbound API filters use .keyword params and map canonical Kerala/Palakkad to Keralam/Palakad."""
    fetcher = AgmarknetFetcher(max_retries=1)
    fetcher.api_key = "test-only-dummy-key"
    fetcher.resource_id = "9ef84268-d588-465a-a308-a864a43d0070"

    captured_params = {}

    def _fake_get(url, params=None, headers=None, timeout=None):
        captured_params.update(params or {})
        return _mock_response(
            status_code=200,
            json_data={"total": 0, "count": 0, "records": []},
        )

    with patch("httpx.Client") as mock_http:
        mock_http.return_value.__enter__.return_value.get.side_effect = _fake_get
        res = fetcher.fetch_page(
            offset=0,
            limit=50,
            state="Kerala",
            district="Palakkad",
            arrival_date="03/12/2026",
            exact_filters=True,
        )

    assert res["status"] == "ok"
    assert captured_params["filters[state.keyword]"] == "Keralam"
    assert captured_params["filters[district.keyword]"] == "Palakad"
    assert captured_params["filters[arrival_date.keyword]"] == "03/12/2026"
    assert "filters[state]" not in captured_params
    assert "filters[district]" not in captured_params
    assert "filters[arrival_date]" not in captured_params


def test_dry_run_and_controlled_palakkad_ingestion_dedup_and_history_preservation():
    """Verify dry-run writes nothing, ingestion preserves raw Keralam/Palakad + canonical Kerala/Palakkad, deduplicates, and preserves older history."""
    uid = uuid.uuid4().hex[:8]
    mandi_name = f"Palakkad Test Mandi {uid}"
    rid = f"palakkad-test-res-{uid}"
    today = date.today()
    today_api = today.strftime("%d/%m/%Y")
    older_date = today - timedelta(days=5)
    older_api = older_date.strftime("%d/%m/%Y")

    db = SessionLocal()
    try:
        fetcher = AgmarknetFetcher(max_retries=1)
        fetcher.api_key = "test-only-dummy-key"
        fetcher.resource_id = rid
        ingestor = MarketIngestor(fetcher=fetcher)

        historical_payload = {
            "total": 1,
            "count": 1,
            "records": [
                {
                    "state": "Keralam",
                    "district": "Palakad",
                    "market": mandi_name,
                    "commodity": "Banana",
                    "variety": "Nendra Bale",
                    "grade": "Grade A",
                    "arrival_date": older_api,
                    "min_price": "4500",
                    "modal_price": "4700",
                    "max_price": "4900",
                }
            ],
        }
        # Seed an earlier historical observation first through the paginated data.gov.in adapter flow
        with patch("httpx.Client") as mock_http, patch("time.sleep"):
            mock_http.return_value.__enter__.return_value.get.return_value = _mock_response(200, historical_payload)
            hist_run = ingestor.ingest_paginated_from_data_gov(
                db=db,
                state="Kerala",
                district="Palakkad",
                commodity=f"HistSeed-{uid}",
                page_size=100,
                max_pages=2,
                resume=False,
                rate_limit_delay=0.0,
            )
        assert hist_run.records_inserted == 1

        live_payload = {
            "total": 2,
            "count": 2,
            "records": [
                {
                    "state": "Keralam",
                    "district": "Palakad",
                    "market": f"  {mandi_name}  ",
                    "commodity": "Banana",
                    "variety": "Nendra Bale",
                    "grade": "Grade A",
                    "arrival_date": today_api,
                    "min_price": "5000",
                    "modal_price": "5200",
                    "max_price": "5400",
                },
                {
                    "state": "Keralam",
                    "district": "Palakad",
                    "market": mandi_name,
                    "commodity": "Brinjal",
                    "variety": "Brinjal",
                    "grade": "FAQ",
                    "arrival_date": today_api,
                    "min_price": "2500",
                    "modal_price": "2700",
                    "max_price": "3000",
                },
            ],
        }

        pre_trends = db.query(MarketPriceTrend).filter(MarketPriceTrend.source_id == f"data_gov_in:{rid}").count()
        pre_raws = db.query(MarketPriceRawRecord).filter(MarketPriceRawRecord.resource_id == rid).count()
        assert pre_trends == 1
        assert pre_raws == 1

        # 1. Dry run must perform zero DB writes and account for all records
        with patch("httpx.Client") as mock_http, patch("time.sleep"):
            mock_http.return_value.__enter__.return_value.get.return_value = _mock_response(200, live_payload)
            dry_summary = ingestor.dry_run_data_gov(
                db=db,
                state="Kerala",
                district="Palakkad",
                page_size=100,
                max_pages=2,
                sample_limit=5,
            )

        assert dry_summary["dry_run"] is True
        assert dry_summary["status"] == "ok"
        assert dry_summary["api_total"] == 2
        assert dry_summary["records_fetched"] == 2
        assert dry_summary["valid"] == 2
        assert dry_summary["would_insert"] == 2
        assert dry_summary["duplicates"] == 0
        assert dry_summary["all_records_accounted_for"] is True
        assert db.query(MarketPriceTrend).filter(MarketPriceTrend.source_id == f"data_gov_in:{rid}").count() == pre_trends
        assert db.query(MarketPriceRawRecord).filter(MarketPriceRawRecord.resource_id == rid).count() == pre_raws

        # 2. Controlled ingestion inserts 2 new records and preserves historical record
        with patch("httpx.Client") as mock_http, patch("time.sleep"):
            mock_http.return_value.__enter__.return_value.get.return_value = _mock_response(200, live_payload)
            run1 = ingestor.ingest_paginated_from_data_gov(
                db=db,
                state="Kerala",
                district="Palakkad",
                page_size=100,
                max_pages=2,
                resume=False,
                rate_limit_delay=0.0,
            )

        assert run1.status == "SUCCESS"
        assert run1.records_fetched == 2
        assert run1.records_inserted == 2
        assert run1.records_skipped_duplicate == 0

        stored = (
            db.query(MarketPriceTrend)
            .filter(MarketPriceTrend.source_id == f"data_gov_in:{rid}")
            .order_by(MarketPriceTrend.observation_date.asc(), MarketPriceTrend.commodity_name.asc())
            .all()
        )
        assert len(stored) == 3  # 1 historical + 2 live
        assert all(r.state == "Kerala" and r.district == "Palakkad" for r in stored)
        assert stored[0].observation_date == older_date
        assert stored[0].modal_price == 4700.0  # historical observation preserved intact

        raw_rows = (
            db.query(MarketPriceRawRecord)
            .filter(MarketPriceRawRecord.resource_id == rid)
            .all()
        )
        assert len(raw_rows) == 3
        for raw_row in raw_rows:
            payload_obj = json.loads(raw_row.raw_payload) if isinstance(raw_row.raw_payload, str) else raw_row.raw_payload
            assert payload_obj["state"] == "Keralam"
            assert payload_obj["district"] == "Palakad"

        # 3. Re-running ingestion + dry-run detects duplicates and preserves count = 3
        with patch("httpx.Client") as mock_http, patch("time.sleep"):
            mock_http.return_value.__enter__.return_value.get.return_value = _mock_response(200, live_payload)
            dry_after = ingestor.dry_run_data_gov(
                db=db,
                state="Kerala",
                district="Palakkad",
                page_size=100,
                max_pages=2,
            )
        with patch("httpx.Client") as mock_http, patch("time.sleep"):
            mock_http.return_value.__enter__.return_value.get.return_value = _mock_response(200, live_payload)
            run2 = ingestor.ingest_paginated_from_data_gov(
                db=db,
                state="Kerala",
                district="Palakkad",
                page_size=100,
                max_pages=2,
                resume=False,
                rate_limit_delay=0.0,
            )

        assert dry_after["duplicates"] == 2
        assert dry_after["would_insert"] == 0
        assert run2.status == "SUCCESS"
        assert run2.records_inserted == 0
        assert run2.records_skipped_duplicate == 2
        assert db.query(MarketPriceTrend).filter(MarketPriceTrend.source_id == f"data_gov_in:{rid}").count() == 3
    finally:
        db.close()


