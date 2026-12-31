from collections import OrderedDict
from datetime import datetime, timedelta, timezone

import pytest

from app.intelligence.processing.evidence import today_ist
from app.routers import market
from app.services import daily_mandi


@pytest.mark.parametrize("scenario", ["today", "missing", "outage"])
def test_district_gap_refresh(monkeypatch, scenario):
    today = today_ist()
    base = dict(commodity_name="Paddy (Dhan) Common", mandi_name="Town", district="Palakkad",
                observation_date=today, state="Kerala", price_unit="quintal", modal_price=2910,
                is_live=True, official_source="AGMARKNET", fetched_at=datetime.now(timezone.utc))
    old = market._format_price_entry(dict(base, observation_date=today - timedelta(days=1), modal_price=2500))
    other = dict(old, mandi="Village", mandi_name="Village")
    monkeypatch.setattr(market, "_latest_market_entries", lambda *args, **kwargs: [old, other][:kwargs['limit']])
    monkeypatch.setattr(market, "report_records", lambda *args: [])
    calls = []

    def fetch(self, **kwargs):
        calls.append(kwargs["offset"])
        if scenario == "outage":
            return {"status": "error"}
        if kwargs["offset"] == 0:
            return {"status": "ok", "has_more": True, "records": [
                dict(base, district="Thrissur"), dict(base, state="Tamil Nadu"),
                dict(base, commodity_name="Banana"), dict(base, validation_status="REJECTED"),
                dict(base, observation_date=today + timedelta(days=1)), dict(base, modal_price=-1),
            ]}
        return {"status": "ok", "has_more": False, "records": [base, base] if scenario == "today" else []}

    monkeypatch.setattr(daily_mandi, "_cache", OrderedDict())
    monkeypatch.setattr(daily_mandi.agmarknet_fetcher, "is_configured", lambda: True)
    monkeypatch.setattr(type(daily_mandi.agmarknet_fetcher), "fetch_page", fetch)
    for limit in [None, 1]:
        rows = market.get_mandi_prices("Palakkad", "Paddy", "Kerala", None, limit)
        assert len(rows) == (limit or 2)
        assert rows[0]["price"] == (2910 if scenario == "today" else 2500)
        assert rows[0]["is_live"] is (scenario == "today")
        if not limit:
            assert rows[-1] == other
    assert calls == ([0] if scenario == "outage" else [0, 6])
