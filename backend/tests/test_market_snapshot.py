"""Isolated price snapshots for the guest market and crop search."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import event

from app.core.database import SessionLocal
from app.intelligence.processing.evidence import today_ist
from app.models.economics import MarketPriceTrend
from app.routers.market import get_mandi_prices, search_crops


def test_price_snapshots_keep_distinct_markets_and_load_only_winners():
    crop = "Fixture snapshot banana"
    fetched = datetime.now(timezone.utc)

    def quote(district, price, days=0, status="VALID", variety=None, grade=None):
        return MarketPriceTrend(
            state="Kerala", district=district, commodity_name=crop, sector="CROP",
            mandi_name="Fixture central", variety=variety, grade=grade, price_unit="kg",
            observation_date=today_ist() - timedelta(days=days), fetched_at=fetched,
            official_source="Fixture market ledger", validation_status=status,
            modal_price=price, min_price=price, max_price=price,
        )

    with SessionLocal() as db:
        future = quote("Palakkad", 999)
        future.fetched_at = fetched + timedelta(hours=2)
        db.add(future)
        db.add_all([quote("Palakkad", 20, days=i) for i in range(1, 101)])
        db.add_all([
            quote("Palakkad", 30), quote("Palakkad", 31, variety=""),
            quote("Palakkad", 32, variety="Nendran"),
            quote("Palakkad", 33, variety="Nendran", grade="A"),
            quote("Palakkad", 34, variety="Nendran", grade="B"),
            quote("Thrissur", 40), quote("Palakkad", 99, status="REJECTED"),
            quote("Palakkad", 98, days=-1),
        ])
        db.flush()
        db.expunge_all()
        loaded = []

        @event.listens_for(db, "loaded_as_persistent")
        def count_market_rows(session, row):
            if isinstance(row, MarketPriceTrend):
                loaded.append(row.id)

        for lookup in [
            lambda: get_mandi_prices(None, crop, "Kerala", db),
            lambda: search_crops(crop, db),
        ]:
            db.expunge_all()
            loaded.clear()
            rows = lookup()
            assert {(r["district"], r["price"]) for r in rows} == {
                ("Palakkad", 31), ("Palakkad", 32), ("Thrissur", 40),
                ("Palakkad", 33), ("Palakkad", 34),
            }
            assert {r["grade"] for r in rows if r["variety"] == "Nendran"} == {None, "A", "B"}
            assert len(loaded) == len(rows) == 5
        assert {r["district"] for r in get_mandi_prices("Thrissur", crop, "Kerala", db)} == {"Thrissur"}



def test_clock_skew_and_stale_quotes_cannot_be_fresh():
    from app.intelligence.constants import DataQuality
    from app.intelligence.processing.normalizer import compute_market_data_quality
    from app.routers.market import _format_price_entry
    from app.services.agmarknet_fetcher import agmarknet_fetcher

    future = datetime.now(timezone.utc) + timedelta(hours=1)
    for timestamp in [future, future.replace(tzinfo=None)]:
        assert not agmarknet_fetcher.is_data_fresh(timestamp)
        assert compute_market_data_quality(True, today_ist(), timestamp) == DataQuality.STALE
    record = _format_price_entry({
        "commodity_name": "Banana", "modal_price": 40, "price_unit": "kg",
        "data_quality": "STALE", "is_live": True, "is_fresh": True,
        "observation_date": today_ist(),
    })
    assert not record["is_live"] and not record["is_fresh"]


def test_market_coverage_distinguishes_missing_old_and_today():
    from app.services.crop_advice_availability import kerala_market_coverage

    district = "Fixture coverage"
    with SessionLocal() as db:
        def report():
            return kerala_market_coverage(db, district)

        assert report()["crops"]["banana"]["age_days"] is None
        for name, place, age, status in [
            ("Banana", district, 4, "VALID"),
            ("Banana", district, 0, "REJECTED"),
            ("Banana", "Another district", 0, "VALID"),
            ("Groundnut", district, 0, "VALID"),
        ]:
            db.add(MarketPriceTrend(
                state="Kerala", district=place, commodity_name=name, sector="CROP",
                mandi_name="Fixture central", price_unit="kg", modal_price=30,
                min_price=30, max_price=30, validation_status=status,
                official_source="Fixture market ledger", observation_date=today_ist() - timedelta(days=age),
            ))
        db.flush()
        data = report()
        assert data["observed_today"] == 1
        assert data["crops"]["banana"]["status"] == "OLDER_ONLY"
        assert data["crops"]["banana"]["age_days"] == 4
        assert data["crops"]["groundnut"]["status"] == "OBSERVED_TODAY"
        assert data["crops"]["paddy"]["status"] == "NO_MATCH"


def test_coverage_cli_outputs_only_aggregate_evidence(monkeypatch, capsys):
    import json
    import sys
    from app.cli import main

    monkeypatch.setattr(sys, "argv", ["app.cli", "market-coverage", "--district", "Fixture empty area"])
    main()
    report = json.loads(capsys.readouterr().out)
    assert report["catalog_crops"] > 0
    assert report["observed_today"] == 0
    assert all(item["status"] == "NO_MATCH" for item in report["crops"].values())


def test_daily_coverage_counts_crops_not_markets_or_yesterdays_imports(monkeypatch):
    from app.intelligence.ingestion.scheduler import ingestion_scheduler as worker

    monkeypatch.setattr(worker, "_priority_districts", lambda: ["Fixture A", "Fixture B"])
    with SessionLocal() as db:
        for index, (name, age, valid, live) in enumerate([
            ("Banana", 0, "VALID", True), ("BANANA", 0, "VALID", True),
            ("Rice", 1, "VALID", True), ("Onion", 0, "REJECTED", True),
            ("Tomato", 0, "VALID", False), ("Ginger", -1, "VALID", True),
        ]):
            db.add(MarketPriceTrend(
                state="Kerala", district="Fixture A", commodity_name=name, sector="CROP",
                mandi_name=f"Fixture {index}", price_unit="kg", data_quality="LIVE",
                observation_date=today_ist() - timedelta(days=age), fetched_at=datetime.now(timezone.utc),
                official_source="Fixture market ledger", validation_status=valid, is_live=live,
                modal_price=30, min_price=30, max_price=30,
            ))
        db.flush()
        assert worker.daily_crop_coverage(db) == {
            "date_ist": today_ist().isoformat(),
            "live_commodities_by_district": {"Fixture A": 1, "Fixture B": 0},
        }
