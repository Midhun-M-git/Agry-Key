"""Unit and API tests for official NDMA SACHET (IMD/SDMA) CAP 1.2 alerts."""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.data_fetcher import DataFetcherService
from app.services.official_weather_alerts import (
    _feed_cache,
    classify_alert_level,
    extract_alert_identifiers,
    fetch_official_weather_alerts,
    filter_active_alerts,
    highest_alert_level,
    parse_cap_alert_xml,
)

IST = timezone(timedelta(hours=5, minutes=30))


def _sample_cap_xml(
    *,
    identifier: str = "IN-1797277604525006_6",
    severity: str = "Severe",
    event: str = "Heavy Rain",
    headline_en: str = "Orange alert for very heavy rainfall over Palakkad district.",
    headline_ml: str = "പാലക്കാട് ജില്ലയിൽ ഓറഞ്ച് അലർട്ട് പ്രഖ്യാപിച്ചു.",
    area_desc: str = "Palakkad,Thrissur districts of Kerala",
    expires: str = "2026-12-16T04:15:00+05:30",
) -> str:
    return f"""<cap:alert xmlns:cap="urn:oasis:names:tc:emergency:cap:1.2">
<cap:identifier>{identifier}</cap:identifier>
<cap:sender>Kerala-SDMA</cap:sender>
<cap:sent>2026-12-15T12:00:00+05:30</cap:sent>
<cap:status>Actual</cap:status>
<cap:info>
  <cap:language>en-IN</cap:language>
  <cap:event>{event}</cap:event>
  <cap:urgency>Expected</cap:urgency>
  <cap:severity>{severity}</cap:severity>
  <cap:certainty>Likely</cap:certainty>
  <cap:effective>2026-12-15T12:00:00+05:30</cap:effective>
  <cap:expires>{expires}</cap:expires>
  <cap:headline>{headline_en}</cap:headline>
  <cap:instruction>Follow KSDMA safety instructions.</cap:instruction>
  <cap:area><cap:areaDesc>{area_desc}</cap:areaDesc></cap:area>
</cap:info>
<cap:info>
  <cap:language>ML</cap:language>
  <cap:event>{event}</cap:event>
  <cap:severity>{severity}</cap:severity>
  <cap:expires>{expires}</cap:expires>
  <cap:headline>{headline_ml}</cap:headline>
  <cap:area><cap:areaDesc>{area_desc}</cap:areaDesc></cap:area>
</cap:info>
</cap:alert>"""


def test_extract_alert_identifiers_filters_invalid_and_dedupes():
    html = (
        '<a href="https://sachet.ndma.gov.in/cap_public_website/FetchXMLFile?identifier=1797277604525006">A</a>'
        '<a href="https://sachet.ndma.gov.in/cap_public_website/FetchXMLFile?identifier=1797277604525006">Dup</a>'
        '<a href="https://sachet.ndma.gov.in/cap_public_website/FetchXMLFile?identifier=../../etc/passwd">Bad</a>'
        '<a href="https://sachet.ndma.gov.in/cap_public_website/FetchXMLFile?identifier=1796220030911006">B</a>'
    )
    assert extract_alert_identifiers(html, limit=5) == ["1797277604525006", "1796220030911006"]


def test_parse_cap_alert_rejects_doctype_and_parses_bilingual_fields():
    assert parse_cap_alert_xml("<!DOCTYPE foo [<!ENTITY xxe SYSTEM 'file:///etc/passwd'>]><cap:alert/>") is None

    parsed = parse_cap_alert_xml(_sample_cap_xml())
    assert parsed is not None
    assert parsed["alert_level"] == "ORANGE"
    assert "Palakkad" in parsed["headline_en"]
    assert "പാലക്കാട്" in parsed["headline_ml"]
    assert parsed["is_official"] is True


def test_classify_alert_level_covers_red_heat_stroke_orange_yellow():
    assert classify_alert_level(severity="Extreme", event="Rain", headline_en="Red alert issued", headline_ml="") == "RED"
    assert classify_alert_level(severity="Severe", event="Heat Wave", headline_en="Heat stroke warning", headline_ml="") == "HEAT_STROKE"
    assert classify_alert_level(severity="Moderate", event="Heat", headline_en="", headline_ml="സൂര്യാഘാത ജാഗ്രത") == "HEAT_STROKE"
    assert classify_alert_level(severity="Severe", event="Rain", headline_en="Very heavy rain", headline_ml="") == "ORANGE"
    assert classify_alert_level(severity="Moderate", event="Thunderstorm", headline_en="Yellow alert", headline_ml="") == "YELLOW"


def test_filter_active_alerts_drops_expired_and_other_districts():
    now = datetime(2026, 12, 15, 15, 0, tzinfo=IST)
    active_palakkad = parse_cap_alert_xml(
        _sample_cap_xml(area_desc="Palghat district of Kerala", expires="2026-12-15T18:00:00+05:30")
    )
    expired = parse_cap_alert_xml(
        _sample_cap_xml(area_desc="Palakkad district of Kerala", expires="2026-12-15T10:00:00+05:30")
    )
    other_district = parse_cap_alert_xml(
        _sample_cap_xml(area_desc="Alappuzha,Kottayam districts of Kerala", expires="2026-12-15T18:00:00+05:30")
    )
    matched = filter_active_alerts([expired, other_district, active_palakkad], state="Kerala", district="Palakkad", now=now)
    assert len(matched) == 1
    assert matched[0]["alert_level"] == "ORANGE"
    assert highest_alert_level(matched) == "ORANGE"


def test_fetch_official_weather_alerts_fails_closed_on_network_error():
    _feed_cache.clear()
    with patch("app.services.official_weather_alerts.httpx.AsyncClient") as mock_client:
        mock_instance = MagicMock()
        mock_instance.__aenter__.side_effect = RuntimeError("network down")
        mock_client.return_value = mock_instance

        res = asyncio.run(fetch_official_weather_alerts(state="Kerala", district="Palakkad"))
    assert res["status"] == "unavailable"
    assert res["alerts"] == []
    assert res["highest_level"] == "NONE"


def test_imd_forecast_alert_thresholds():
    alerts = DataFetcherService._build_weather_alerts([
        {"date": "2026-12-15", "temperature_min_c": 24, "temperature_max_c": 41, "precipitation_mm": 210.0},
        {"date": "2026-12-16", "temperature_min_c": 24, "temperature_max_c": 36, "precipitation_mm": 130.0},
        {"date": "2026-12-17", "temperature_min_c": 24, "temperature_max_c": 30, "precipitation_mm": 60.0},
    ])
    levels_by_type = {(a["type"], a["level"]) for a in alerts}
    assert ("extremely_heavy_rain", "RED") in levels_by_type
    assert ("heat_stroke", "HEAT_STROKE") in levels_by_type
    assert ("very_heavy_rain", "ORANGE") in levels_by_type
    assert ("heat_stress", "YELLOW") in levels_by_type
    assert ("heavy_rain", "YELLOW") in levels_by_type


def test_weather_alerts_endpoint_contract():
    client = TestClient(app)
    stub = {
        "status": "available",
        "source": "NDMA SACHET / IMD-SDMA CAP 1.2",
        "state": "Kerala",
        "district": "Palakkad",
        "highest_level": "RED",
        "alerts": [parse_cap_alert_xml(_sample_cap_xml(severity="Extreme", headline_en="Red alert"))],
    }
    with patch("app.routers.weather.fetch_official_weather_alerts", return_value=stub):
        resp = client.get("/api/v1/weather/alerts", params={"state": "Kerala", "district": "Palakkad"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["highest_level"] == "RED"
    assert len(body["alerts"]) == 1
