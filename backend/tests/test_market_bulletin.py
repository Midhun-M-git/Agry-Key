import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.intelligence.processing.evidence import today_ist
from app.models.economics import DistrictMarketReport, MarketPriceTrend
from app.routers import market
from app.services import market_bulletin as bulletin
from app.services.agmarknet_fetcher import agmarknet_fetcher


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    DistrictMarketReport.__table__.create(engine)
    MarketPriceTrend.__table__.create(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def price(district="Palakad", state="Keralam", grade="A", age=0, amount=3400):
    row = dict(state=state, district=district, market="Central", commodity="Banana",
               variety="Nendran", grade=grade, modal_price=amount,
               arrival_date=(today_ist() - timedelta(days=age)).strftime("%d/%m/%Y"))
    return agmarknet_fetcher.adapter.map_record(row, datetime.now(timezone.utc), "fixture")


class Feed:
    def __init__(self, *pages):
        self.pages = list(pages)
        self.offset = 0

    def fetch_page(self, offset, limit):
        assert offset == self.offset and limit > 0
        rows = self.pages.pop(0)
        if rows is None:
            return {"status": "error"}
        self.offset += len(rows)
        return {"status": "ok", "records": rows, "has_more": bool(self.pages)}


def test_national_pages_and_district_read(db, monkeypatch):
    rows = [price(), price(grade="B"), price(age=1, amount=1000), price("Pune", "Maharashtra")]
    result = bulletin.refresh_reports(db, Feed(rows, [
        price("Bhopal", "Madhya Pradesh", age=1), price(age=-1), price(age=8), price(amount=0),
        dict(price(), official_source="demo"), dict(price(), state=""),
    ]), delay=0)
    assert result == {"pages": 2, "fetched": 10, "excluded": 5, "districts_updated": 3, "states_and_uts_updated": 3}
    summary = bulletin.coverage(db)
    assert summary["quotes_today"] == 3 and summary["reporting_today"] == 2
    assert "raw_record" not in db.query(DistrictMarketReport).first().rows_json
    monkeypatch.setattr(market, "_latest_market_entries", lambda *args, **kwargs: [])
    monkeypatch.setattr(market, "district_records", lambda *args: [])
    matches = market.get_mandi_prices("Palakkad", "banana", "Kerala", db)
    assert {item["grade"] for item in matches} == {"A", "B"}
    assert all(item["is_live"] and item["price"] == 3400 for item in matches)
    assert not market.get_mandi_prices("Palakkad", "paddy", "Kerala", db)
    assert not market.get_mandi_prices("Palakkad", "banana", "Maharashtra", db)
    assert not market.get_mandi_prices("Bhopal", "banana", "Madhya Pradesh", db)[0]["is_live"]


def test_missing_later_pages_cannot_overwrite_or_duplicate_a_report(db):
    bulletin.refresh_reports(db, Feed([price()]), delay=0)
    for bad in [None, [], [price(amount=1090)]]:
        with pytest.raises(RuntimeError):
            bulletin.refresh_reports(db, Feed([price(amount=1090)], bad), delay=0)
        assert json.loads(db.query(DistrictMarketReport).one().rows_json)[0]["modal_price"] == 3400
    bulletin.refresh_reports(db, Feed([price(age=1, amount=1000), price(grade="C")]), delay=0)
    report = db.query(DistrictMarketReport).one()
    assert report.quotes == 2 and report.commodities == 1 and report.markets == 1


def test_directory_fills_gaps_without_turning_yesterdays_quote_into_today(db):
    bulletin.refresh_reports(db, Feed([price()]), delay=0)
    for place, age, status in [
        ("Thrissur", 1, "VALID"), ("Thrissur", 1, "VALID"), ("Palakkad", 0, "VALID"),
        ("Kollam", 8, "VALID"), ("Wayanad", 0, "REJECTED")
    ]:
        db.add(MarketPriceTrend(
            state="Kerala", district=place, sector="CROP", mandi_name="APMC", commodity_name="Tomato",
            official_source="Agmarknet Live API (data.gov.in)", validation_status=status,
            observation_date=today_ist()-timedelta(days=age), fetched_at=datetime.now(timezone.utc),
            modal_price=3500, min_price=3000, max_price=4100, price_unit="quintal",
        ))
    db.commit()
    report = bulletin.coverage(db)
    assert report["quotes_today"] == report["reporting_today"] == 1
    assert [(r["district"], r["quotes"]) for r in report["districts"]] == [("Palakkad", 1), ("Thrissur", 1)]


def test_recent_publication_avoids_duplicate_network_lookup_only_for_matching_crop(db, monkeypatch):
    bulletin.refresh_reports(db, Feed([price()]), delay=0)
    monkeypatch.setattr(market, "_latest_market_entries", lambda *args, **kwargs: [])
    calls = []
    monkeypatch.setattr(market, "district_records", lambda *args: calls.append(args) or [])
    assert market.get_mandi_prices("Palakkad", "banana", "Kerala", db)
    assert not calls
    assert not market.get_mandi_prices("Palakkad", "tomato", "Kerala", db)
    assert len(calls) == 1
    stamp = datetime.now(timezone.utc)
    for fetched in (stamp-timedelta(minutes=11), stamp+timedelta(minutes=1), stamp.replace(tzinfo=None)):
        assert not bulletin.has_recent_report([dict(observation_date=today_ist().isoformat(),
                                                   fetched_at=fetched.isoformat())], today_ist())


def test_stale_district_rechecks_feed_while_preserving_last_known_quotes(db, monkeypatch):
    bulletin.refresh_reports(db, Feed([price(age=1)]), delay=0)
    monkeypatch.setattr(market, "_latest_market_entries", lambda *args, **kwargs: [])
    calls = []
    fresh = dict(price(grade="B", amount=4100), commodity_name="Paddy(Fine/Superfine/Grade A)")

    def today_only(*args):
        calls.append(args)
        return [fresh]

    monkeypatch.setattr(market, "district_records", today_only)
    quotes = market.get_mandi_prices("Palakkad", "", "Kerala", db)
    assert len(calls) == 1
    assert [(r["crop"], r["is_live"]) for r in quotes] == [
        ("Paddy(Fine/Superfine/Grade A)", True), ("Banana", False)
    ]


def test_daily_prices_return_before_gap_lookup_and_merge_cached_grades(db, monkeypatch):
    bulletin.refresh_reports(db, Feed([price()]), delay=0)
    monkeypatch.setattr(market, "has_recent_report", lambda *_: False)
    monkeypatch.setattr(market, "cached_records", lambda *_: [
        price(grade="B"), price(grade="C", age=8), price("Thrissur"),
    ])
    calls = []
    monkeypatch.setattr(market, "district_records", lambda *args: calls.append(args) or [])
    tasks = BackgroundTasks()
    rows = market.get_mandi_prices("Palakkad", "", "Kerala", db, background_tasks=tasks, recent_only=True)
    assert not calls
    assert {row["grade"] for row in rows} == {"A", "B"}
    assert len(tasks.tasks) == 1
    assert tasks.tasks[0].args == ("Palakkad", "Kerala", today_ist())
    assert not market.get_mandi_prices("Palakkad", "tomato", "Kerala", db, background_tasks=tasks)
    assert calls == [("Palakkad", "Kerala", today_ist())]


def test_rollover_and_expiry(db, monkeypatch):
    bulletin.refresh_reports(db, Feed([price()]), delay=0)
    monkeypatch.setattr(bulletin, "today_ist", lambda: today_ist() + timedelta(days=1))
    assert bulletin.coverage(db)["reporting_today"] == 0
    monkeypatch.setattr(bulletin, "today_ist", lambda: today_ist() + timedelta(days=8))
    assert bulletin.coverage(db)["districts"] == []
    assert not bulletin.report_records(db, "Palakkad", "Kerala", "", bulletin.today_ist())
