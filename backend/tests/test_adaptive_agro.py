"""No example harvest is loaded into the app. Integration data lives in pytest's disposable DB."""
import asyncio
import csv
from datetime import date, timedelta
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.database import SessionLocal
from app.models.learning import OnlineModel
from app.models.user import User, UserRole, FarmerProfile
from app.models.farm import AgriculturalPlot
from app.routers.onboarding import get_authorized_farmer_profile
from app.services.adaptive_agro_engine import AdaptiveAgroEngine
from app.services.farm_telemetry import build_energy_coupled_knowledge_base, cached
from app.services.market_routes import _routed_markets
from app.routers.decision import _seasonal_crop_ideas


def test_soil_screening_respects_plot_and_source():
    from app.services.farm_telemetry import screening_soil
    from app.intelligence.processing.evidence import today_ist
    grid = {"ph_level": 7, "clay_percent": 20}
    sample = dict(status="AVAILABLE", is_plot_specific=True, source_classification="FARMER_LABORATORY",
                  observation_date=today_ist().isoformat(), ph_level=5.8, organic_carbon_percent=1.4)
    values, sources = screening_soil(grid, sample)
    assert values == dict(ph_level=5.8, clay_percent=20, organic_carbon_percent=1.4)
    assert sources["ph_level"] == "FARMER_LABORATORY" and grid["ph_level"] == 7
    sample.update(source_classification="SOILGRIDS_SPATIAL_ESTIMATE")
    values, sources = screening_soil(grid, sample)
    assert values["ph_level"] == 7 and list(sources) == ["organic_carbon_percent"]
    assert screening_soil(grid, dict(sample, is_plot_specific=False)) == (grid, {})


def test_personal_planning_requires_consistent_distinct_plot_harvests():
    from app.services.adaptive_agro_engine import observe, plot_yield_evidence, harvest_scope

    with SessionLocal() as db:
        scope = harvest_scope(101, 7, "banana")
        for i in range(3):
            assert not plot_yield_evidence(db, 101, 7, ["banana"])
            observe(db, scope, str(uuid4()), 4046.8564224, {
                "confirmed": True, "harvestDate": str(date.today() - timedelta(days=365 * (2 - i))),
            })
        assert not plot_yield_evidence(db, 102, 7, ["banana"])
        assert not plot_yield_evidence(db, 101, 8, ["banana"])
        assert plot_yield_evidence(db, 101, 7, ["banana"])["banana"]["yield_t_ha"] == 10
        observe(db, scope, str(uuid4()), 4046.8564224,
                {"confirmed": True, "harvestDate": str(date.today())})
        assert not plot_yield_evidence(db, 101, 7, ["banana"])
        db.rollback()


def test_replay_is_chronological_and_uses_acres_at_harvest():
    from app.services.adaptive_agro_engine import chronological_yields
    today = date(2026, 12, 30)
    events, records = [], {}
    for i, (age, acres, kg) in enumerate([(500, 1, 1000), (280, 2, 2400), (60, 1, 1200)]):
        day = (today - timedelta(days=age)).isoformat()
        events.append(dict(observationId=str(i), harvestDate=day, confirmed=True, yieldKg=kg))
        records[str(i)] = dict(acreage=acres, yield_kg=kg, harvest_date=day)
    for upload in [events, events[::-1], [events[1], events[0], events[2]]]:
        state, latest = chronological_yields(upload, records, today)
        assert state["errors"] == 2
        assert state["weight"] == pytest.approx(3400/3)
        # Errors of 200 and 100. The last harvest cannot train its own forecast.
        assert state["mae"] == pytest.approx(150)
        assert latest == today - timedelta(days=60)
    assert chronological_yields(events + [events[-1]], records, today) is None
    assert chronological_yields(events, records, today + timedelta(days=900)) is None
    assert chronological_yields(events, {**records, "1": None}, today) is None
    records["0"]["acreage"] = 0
    assert chronological_yields(events, records, today) is None


def test_prequential_errors_are_before_update_not_training_errors():
    engine = AdaptiveAgroEngine()
    assert engine.state["n"] == 0 and engine.state["status"] == "prior_only"
    # Mathematical observations for the scalar estimator, not a field accuracy claim.
    assert engine.update(1) is None and engine.state["mae"] is None
    assert engine.update(3) == 1 and engine.state["mae"] == 2
    assert engine.update(2) == 2 and engine.state["mae"] == 1
    assert engine.state["covariance"][0][0] == pytest.approx(1/3)
    engine.update(100)
    assert engine.state["mae"] > 1  # Never force a falling error curve.


def test_prequential_error_on_verified_harvest_export():
    path = os.environ.get("VERIFIED_HARVEST_HOLDOUT_CSV")
    if not path:
        pytest.skip("No verified chronological field holdout supplied")
    with open(path, encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) >= 3
    assert len({r["scope"] for r in rows}) == 1
    assert len({r["observationId"] for r in rows}) == len(rows)
    assert all(r["validation_status"] == "VALIDATED" for r in rows)
    assert [r["harvestDate"] for r in rows] == sorted(r["harvestDate"] for r in rows)
    engine = AdaptiveAgroEngine()
    for i, row in enumerate(rows):
        engine.update(float(row["yieldKg"]) / float(row["acres"]))
        if i == 1:
            first_error = engine.state["mae"]
    assert engine.state["mae"] < first_error


def test_replayed_offline_event_does_not_train_twice():
    with SessionLocal() as db:
        user = User(phone_number="+919000008991", full_name="Test", role=UserRole.FARMER, is_active=True)
        db.add(user)
        db.flush()
        profile = FarmerProfile(user_id=user.id, district="Thrissur", state="Kerala")
        db.add(profile)
        db.flush()
        plot = AgriculturalPlot(farmer_profile_id=profile.id, plot_name="Test", acreage=1.0,
                                farmer_confirmed=True, soil_type="UNKNOWN", water_source="UNKNOWN")
        db.add(plot)
        db.commit()
        pid, fid = plot.id, profile.id
    def current():
        with SessionLocal() as db:
            yield db.get(FarmerProfile, fid)
    app.dependency_overrides[get_authorized_farmer_profile] = current
    try:
        client = TestClient(app)
        path = "/api/v1/learning/"
        # Exercise zero production and dedupe in the isolated database only.
        event = {"observationId": str(uuid4()), "plotId": pid, "cropId": "paddy",
                 "yieldKg": 0, "harvestDate": date.today().isoformat(), "confirmed": True}
        assert client.post(path+"record-outcome", json=event).json()["accepted"] == [event["observationId"]]
        with SessionLocal() as db:
            before = db.get(OnlineModel, f"harvest:{fid}:{pid}:paddy").state
        result = client.post(path+"sync-outcomes", json={"outcomes":[event,event]})
        assert result.json()["duplicates"] == [event["observationId"]]*2
        assert client.post(path+"record-outcome", json=dict(event,yieldKg=1)).status_code == 409
        assert client.post(path+"record-outcome", json=dict(event,plotId=pid+1000)).status_code == 404
        assert client.post(path+"record-outcome", json=dict(event,harvestDate=str(date.today()+timedelta(days=2)))).status_code == 422
        with SessionLocal() as db:
            after = db.get(OnlineModel, f"harvest:{fid}:{pid}:paddy").state
        assert before == after and after["n"] == 1 and after["covariance"] == [[1.0]]
        from app.services.adaptive_agro_engine import plot_yield_evidence
        offline = [dict(event, observationId=str(uuid4()), cropId="banana", yieldKg=kg,
                        harvestDate=(date.today()-timedelta(days=age)).isoformat())
                   for age, kg in [(15, 1200), (480, 1000), (225, 1200)]]
        result = client.post(path+"sync-outcomes", json={"outcomes": offline})
        assert result.status_code == 200 and len(result.json()["accepted"]) == 3
        with SessionLocal() as db:
            proof = plot_yield_evidence(db, fid, pid, ["banana"])["banana"]
            assert proof["walk_forward_checks"] == 2
            assert proof["walk_forward_mae_kg_acre"] == 150
            assert plot_yield_evidence(db, fid+1, pid, ["banana"]) == {}

    finally:
        app.dependency_overrides.pop(get_authorized_farmer_profile, None)


def test_sowing_and_extremes_are_hard_gates():
    day = date(2026, 6, 10)
    args = dict(day=day, state="Kerala", soil={"ph_level":6, "clay_percent":20, "organic_carbon_percent":1},
                weather={"temperature_c":26,"topsoil_m3_m3":0.2,"et0_mm":4},
                nasa={"annual_rainfall_mm":2000}, market=["paddy", "paddy (dhan) common"],
                fuel={"diesel_rate_per_liter":100,"effective_date":str(day),"official":True})
    result = build_energy_coupled_knowledge_base(**args)
    assert result["season"] == "KHARIF" and "paddy" in result["eligible"]
    args["soil"]["ph_level"] = 12
    assert build_energy_coupled_knowledge_base(**args)["excluded"]["paddy"] == "soil_ph"
    args["soil"]["ph_level"] = 6
    args["weather"]["temperature_c"] = 56
    assert build_energy_coupled_knowledge_base(**args)["excluded"]["paddy"] == "temperature"
    args["day"] = date(2026,3,10)
    assert build_energy_coupled_knowledge_base(**args)["season"] == "ZAID"
    args["day"] = date(2026,12,10)
    args["soil"] = None
    result = build_energy_coupled_knowledge_base(**args)
    assert result["season"] == "RABI" and "soil_ph" in result["missing"] and not result["eligible"]

    # December Puncha (Dec-Jan irrigated crop in KAU PoP) must match paddy, banana, and groundnut
    args["soil"] = {"ph_level": 5.7, "clay_percent": 25.7, "organic_carbon_percent": 3.55}
    args["weather"]["temperature_c"] = 28
    args["fuel"]["effective_date"] = str(args["day"])
    dec_res = build_energy_coupled_knowledge_base(**args)
    from app.services.agricultural_data_service import agricultural_data_service
    catalog = {crop.crop_id for crop in agricultural_data_service.list_supported_crops()}
    candidates = set(dec_res["seasonal_candidates"])
    excluded = dec_res["excluded"]
    assert candidates.isdisjoint(excluded)
    assert candidates | set(excluded) == catalog
    assert set(excluded.values()) <= {"region", "sowing_window", "soil_ph", "temperature"}
    for state, reason in [("", "location"), ("Unknown", "region")]:
        assert build_energy_coupled_knowledge_base(**{**args, "state": state})["excluded"]["paddy"] == reason
    assert dec_res["season"] == "RABI"
    assert "paddy" in dec_res["seasonal_candidates"]
    assert "banana" in dec_res["seasonal_candidates"]
    assert "groundnut" in dec_res["seasonal_candidates"]
    assert "paddy" in dec_res["eligible"]
    detail = dec_res["seasonal_details"]["paddy"]
    assert detail["source"] and detail["region"] and detail["window"]
    assert detail["ph_range"][0] <= 5.7 <= detail["ph_range"][1]
    assert detail["temperature_range_c"][0] <= 28 <= detail["temperature_range_c"][1]
    no_soil = build_energy_coupled_knowledge_base(**{**args, "soil": None})
    assert no_soil["seasonal_details"]["paddy"]["ph_range"] is None
    assert "paddy" not in build_energy_coupled_knowledge_base(**{**args, "state": ""})["seasonal_candidates"]


def test_market_and_fuel_freshness_do_not_block_crop_candidates_or_create_profit():
    day = date(2026, 6, 10)
    args = dict(
        day=day,
        state="Kerala",
        soil={"ph_level": 6, "clay_percent": 20, "organic_carbon_percent": 1},
        weather={"temperature_c": 26, "topsoil_m3_m3": 0.2, "et0_mm": 4},
        nasa={"annual_rainfall_mm": 2000},
        market=[],
        fuel=None,
    )
    result = build_energy_coupled_knowledge_base(**args)

    assert result["agronomic_missing"] == []
    assert {"diesel", "omc_source", "agmarknet"}.issubset(result["non_blocking_missing"])
    assert {"diesel", "omc_source", "agmarknet"}.issubset(result["missing"])
    assert "paddy" in result["seasonal_candidates"]
    assert "paddy" in result["eligible"]

    # Unknown agronomic values can yield a conditional seasonal possibility,
    # but never an authorized crop or an estimated return.
    args["soil"] = None
    conditional = build_energy_coupled_knowledge_base(**args)
    assert "paddy" in conditional["seasonal_candidates"]
    assert "paddy" not in conditional["eligible"]
    paddy = next(idea for idea in _seasonal_crop_ideas(conditional) if idea.crop_id == "paddy")
    assert paddy.suitability_status == "CONDITIONAL"
    assert paddy.profit_estimate_status == "NOT_ESTIMATED"
    assert not hasattr(paddy, "expected_net_profit_inr")


def test_cache_deduplicates_concurrent_fetches():
    async def check():
        calls = []
        async def provider():
            calls.append(1)
            return {"a":1}
        await asyncio.gather(*(cached(("test",),900,provider) for _ in range(5)))
        assert len(calls) == 1
    asyncio.run(check())


def test_return_route_is_measured_separately():
    data = {"code":"Ok","sources":[{"distance":10},{"distance":8}],"distances":[[0,3200],[4100,0]]}
    route = _routed_markets([{"name":"market"}],data)[0]
    assert route["outbound_km"] == 3.2 and route["return_km"] == 4.1
    data["distances"][1][0] = None
    assert not _routed_markets([{"name":"market"}],data)
