"""Comprehensive tests for M6.7 Agricultural Knowledge Base, Scheduler, and Auto Location Workflow."""

from datetime import date, datetime, timedelta, timezone
from fastapi.testclient import TestClient
import pytest

from app.core.database import SessionLocal, get_db
from app.core.security import create_access_token
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.ingestion.scheduler import DataIngestionScheduler
from app.main import app
from app.models.climate import WeatherObservation
from app.models.economics import CultivationCostRecord, FuelPriceIndex, MarketPriceTrend
from app.models.farm import AgriculturalPlot
from app.models.soil import FarmerSoilHealthCard
from app.models.user import FarmerProfile, User, UserRole
from app.services.location_intelligence_service import resolve_location_agricultural_context


@pytest.fixture()
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        for dedupe in ("wx_idk_1", "wx_ktm_1", "wx_auto_1"):
            db.query(WeatherObservation).filter(WeatherObservation.dedupe_key == dedupe).delete(synchronize_session=False)
        for dedupe in ("mkt_idk_1", "mkt_auto_paddy", "mkt_auto_banana"):
            db.query(MarketPriceTrend).filter(MarketPriceTrend.dedupe_key == dedupe).delete(synchronize_session=False)
        for dedupe in ("cost_auto_paddy", "cost_auto_banana"):
            db.query(CultivationCostRecord).filter(CultivationCostRecord.dedupe_key == dedupe).delete(synchronize_session=False)
        db.query(FuelPriceIndex).filter(FuelPriceIndex.dedupe_key == "fuel_auto_1").delete(synchronize_session=False)
        u = db.query(User).filter(User.phone_number == "+919876500123").first()
        if u is not None:
            prof = db.query(FarmerProfile).filter(FarmerProfile.user_id == u.id).first()
            if prof is not None:
                db.query(FarmerSoilHealthCard).filter(FarmerSoilHealthCard.farmer_profile_id == prof.id).delete(synchronize_session=False)
                db.query(AgriculturalPlot).filter(AgriculturalPlot.farmer_profile_id == prof.id).delete(synchronize_session=False)
                db.delete(prof)
            db.delete(u)
        db.commit()
        db.close()


def test_scheduler_source_isolation_and_ist_timezone(monkeypatch):
    sched = DataIngestionScheduler()
    monkeypatch.setattr(sched, "run_market_job", lambda: (_ for _ in ()).throw(RuntimeError("agmarknet timeout")))
    monkeypatch.setattr(sched, "run_weather_job", lambda: [{"district": "Palakkad", "status": "SUCCESS", "inserted": 2}])
    monkeypatch.setattr(sched, "run_forecast_weather_job", lambda: [{"district": "Palakkad", "status": "SUCCESS", "inserted": 7}])
    monkeypatch.setattr(sched, "run_soil_spatial_job", lambda: [{"district": "Palakkad", "cached": True}])
    monkeypatch.setattr(sched, "run_cost_job", lambda csv_path=None: {"status": "SUCCESS", "inserted": 1})
    monkeypatch.setattr(sched, "run_fuel_job", lambda csv_path=None: {"status": "SKIPPED", "reason": "stubbed"})
    monkeypatch.setattr(sched, "run_data_processing_job", lambda: {"status": "SUCCESS", "transitioned_to_stale": 0})
    monkeypatch.setattr(sched, "check_freshness_and_drift", lambda: {"stale_market_records": 0, "drift_alert": False})

    res = sched.run_full_cycle()
    assert res["status"] == "PARTIAL"
    assert res["failed_steps"] == ["market"]
    assert res["operational_timezone"] == "Asia/Kolkata"
    assert res["market"]["status"] == "FAILED"
    assert "agmarknet timeout" in res["market"]["error"]
    assert res["weather"][0]["status"] == "SUCCESS"
    assert res["fuel"]["status"] == "SKIPPED"
    assert res["production"]["status"] == "SKIPPED"


def test_location_hierarchy_district_isolation_and_stale_cache(db_session):
    now = datetime.now(timezone.utc)
    stale_time = now - timedelta(hours=72)

    db_session.add(
        WeatherObservation(
            state="Kerala",
            district="Idukki",
            latitude=9.85,
            longitude=76.97,
            observation_date=date(2026, 12, 5),
            observation_type="HISTORICAL_DAILY",
            temp_mean_c=23.5,
            rainfall_mm=4.2,
            relative_humidity_pct=78.0,
            source_name="open_meteo_archive",
            data_quality=DataQuality.HISTORICAL.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="wx_idk_1",
            fetched_at=now,
        )
    )
    db_session.add(
        WeatherObservation(
            state="Kerala",
            district="Kottayam",
            latitude=9.59,
            longitude=76.52,
            observation_date=date(2026, 12, 5),
            observation_type="HISTORICAL_DAILY",
            temp_mean_c=27.1,
            rainfall_mm=15.0,
            relative_humidity_pct=84.0,
            source_name="open_meteo_archive",
            data_quality=DataQuality.HISTORICAL.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="wx_ktm_1",
            fetched_at=stale_time,
        )
    )
    db_session.add(
        MarketPriceTrend(
            state="Kerala",
            district="Idukki",
            sector="CROP",
            mandi_name="Idukki APMC",
            commodity_name="Banana",
            observation_date=date(2026, 12, 5),
            modal_price=3200.0,
            min_price=3000.0,
            max_price=3400.0,
            arrival_quantity=12.5,
            price_unit="quintal",
            official_source="AGMARKNET",
            source_id="data_gov_in_agmarknet",
            data_quality=DataQuality.LIVE.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="mkt_idk_1",
            fetched_at=stale_time,
        )
    )
    db_session.commit()

    idk_ctx = resolve_location_agricultural_context(
        db_session,
        latitude=9.85,
        longitude=76.97,
        district="Idukki",
        state="Kerala",
        allow_remote_soil=False,
    )
    ktm_ctx = resolve_location_agricultural_context(
        db_session,
        latitude=9.59,
        longitude=76.52,
        district="Kottayam",
        state="Kerala",
        allow_remote_soil=False,
    )

    assert idk_ctx["weather"]["temperature_c"] == 23.5
    assert ktm_ctx["weather"]["temperature_c"] == 27.1
    assert ktm_ctx["weather"]["is_stale"] is True
    assert idk_ctx["market"]["is_stale"] is True
    assert any("stale" in w.lower() for w in idk_ctx["stale_warnings"])
    assert idk_ctx["market"]["geographic_resolution"] == "DISTRICT"
    assert ktm_ctx["market"]["geographic_resolution"] == "DISTRICT"
    assert ktm_ctx["market"]["status"] == "UNAVAILABLE"
    assert ktm_ctx["market"]["mandis"] == []
    assert idk_ctx["market"]["current_agmarknet"] == []

    from app.core.config import settings
    from app.intelligence.processing.evidence import today_ist
    from app.services.location_intelligence_service import resolve_market_for_location

    row = db_session.query(MarketPriceTrend).filter_by(dedupe_key="mkt_idk_1").one()
    row.source_id = f"data_gov_in:{settings.DATA_GOV_IN_RESOURCE_ID}"
    row.fetched_at = now
    row.observation_date = today_ist()
    row.is_live = True
    db_session.flush()
    local = resolve_market_for_location(db_session, state=row.state, district=row.district)
    assert local["current_agmarknet"] == [row.commodity_name.casefold()]
    row.official_source = "Synthetic Fixture Source"
    db_session.flush()
    assert resolve_market_for_location(db_session, state=row.state, district=row.district)["status"] == "UNAVAILABLE"


def test_data_quality_status_endpoint_and_auto_recommend_workflow(db_session):
    now = datetime.now(timezone.utc)
    user = User(phone_number="+919876500123", full_name="Auto Test Farmer", role=UserRole.FARMER, is_active=True)
    db_session.add(user)
    db_session.flush()

    profile = FarmerProfile(
        user_id=user.id,
        state="Kerala",
        district="Palakkad",
        sub_district="Alathur",
        village="Vadakkanchery",
        latitude=10.60,
        longitude=76.48,
    )
    db_session.add(profile)
    db_session.flush()

    db_session.add(
        AgriculturalPlot(
            farmer_profile_id=profile.id,
            plot_name="Plot A",
            acreage=2.0,
            soil_type="ALLUVIAL",
            water_source="CANAL",
        )
    )
    db_session.add(
        FarmerSoilHealthCard(
            farmer_profile_id=profile.id,
            ph_level=6.4,
            organic_carbon_percent=0.85,
            nitrogen_status="MEDIUM",
            testing_lab_name="KVK Palakkad",
            issue_date=datetime(2026, 11, 1, tzinfo=timezone.utc),
        )
    )
    db_session.add(
        WeatherObservation(
            state="Kerala",
            district="Palakkad",
            latitude=10.60,
            longitude=76.48,
            observation_date=date(2026, 12, 5),
            observation_type="HISTORICAL_DAILY",
            temp_mean_c=28.0,
            rainfall_mm=850.0,
            relative_humidity_pct=76.0,
            source_name="open_meteo_archive",
            data_quality=DataQuality.HISTORICAL.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="wx_auto_1",
            fetched_at=now,
        )
    )
    db_session.add(
        MarketPriceTrend(
            state="Kerala",
            district="Palakkad",
            sector="CROP",
            mandi_name="Palakkad Mandi",
            commodity_name="Paddy (Dhan) Common",
            observation_date=date(2026, 12, 5),
            modal_price=2400.0,
            min_price=2300.0,
            max_price=2500.0,
            arrival_quantity=20.0,
            price_unit="quintal",
            official_source="AGMARKNET",
            source_id="data_gov_in_agmarknet",
            data_quality=DataQuality.LIVE.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="mkt_auto_paddy",
            fetched_at=now,
        )
    )
    db_session.add(
        MarketPriceTrend(
            state="Kerala",
            district="Palakkad",
            sector="CROP",
            mandi_name="Palakkad Mandi",
            commodity_name="Banana",
            observation_date=date(2026, 12, 5),
            modal_price=4200.0,
            min_price=4000.0,
            max_price=4400.0,
            arrival_quantity=15.0,
            price_unit="quintal",
            official_source="AGMARKNET",
            source_id="data_gov_in_agmarknet",
            data_quality=DataQuality.LIVE.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="mkt_auto_banana",
            fetched_at=now,
        )
    )
    for crop_nm, amt, dkey in [
        ("Paddy (Dhan) Common", 55000.0, "cost_auto_paddy"),
        ("Banana", 110000.0, "cost_auto_banana"),
    ]:
        db_session.add(
            CultivationCostRecord(
                crop=crop_nm,
                cost_category="human_labour",
                amount=amt,
                unit="INR/hectare",
                state="Kerala",
                district="Palakkad",
                season="KHARIF",
                effective_date=date(2026, 11, 15),
                source="KAU Package of Practices",
                data_quality=DataQuality.HISTORICAL.value,
                validation_status=ValidationStatus.VALID.value,
                dedupe_key=dkey,
                fetched_at=now,
            )
        )
    db_session.add(
        FuelPriceIndex(
            state="Kerala",
            district="Palakkad",
            diesel_rate_per_liter=95.5,
            petrol_rate_per_liter=105.0,
            effective_date=date(2026, 12, 5),
            official_source="PPAC",
            dedupe_key="fuel_auto_1",
            updated_at=now,
        )
    )
    db_session.commit()

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        dq_res = client.get("/api/v1/data-quality/status")
        assert dq_res.status_code == 200
        dq_json = dq_res.json()
        assert dq_json["datasets"]["weather_observations"]["provenance_classification"] == "HISTORICAL_OBSERVATION"
        assert dq_json["datasets"]["farmer_soil_health_cards"]["provenance_classification"] == "FARMER_LABORATORY"
        weather_quality = dq_json["datasets"]["weather_observations"]
        assert weather_quality["record_counts_by_quality"][DataQuality.HISTORICAL.value] >= 1
        assert weather_quality["live_records"] == weather_quality["record_counts_by_quality"].get(
            DataQuality.LIVE.value, 0
        )
        assert "failed_ingestion_count" in dq_json["source_configuration"]

        token = create_access_token(subject=str(user.id))
        auto_res = client.post(
            "/api/v1/decision/auto-recommend",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "latitude": 10.60,
                "longitude": 76.48,
                "village": "Vadakkanchery",
                "sub_district": "Alathur",
                "district": "Palakkad",
                "state": "Kerala",
                "location_source": "GPS_PRECISE",
                "original_crop": "paddy",
                "season": "KHARIF",
                "farm_area": 2.0,
                "area_unit": "acres",
                "irrigation_available": True,
            },
        )
        assert auto_res.status_code == 200, auto_res.text
        body = auto_res.json()
        from app.intelligence.ingestion.fuel_ingestor import fuel_ingestor
        assert fuel_ingestor.get_latest_diesel_rate(db_session, "Kerala", "Kottayam") is None
        assert body["location_context"]["district"] == "Palakkad"
        assert body["data_collection_status"]["soil"]["geographic_resolution"] == "FARM_LEVEL"
        assert body["decision_plan"] is None
        assert body["recommended_alternatives"] == []
        assert isinstance(body["seasonal_crop_ideas"], list)
        assert isinstance(body["crop_financial_gate_results"], list)
        assert all(
            result["status"] == "NOT_EVALUATED"
            and "expected_net_profit_inr" not in result
            for result in body["crop_financial_gate_results"]
        )
        assert body["recommendation_status"] in {
            "CROP_IDEAS_ONLY", "NO_SEASONAL_CANDIDATE", "INSUFFICIENT_AGRONOMIC_EVIDENCE"
        }
        assert all(
            idea["profit_estimate_status"] == "NOT_ESTIMATED"
            and "expected_net_profit_inr" not in idea
            for idea in body["seasonal_crop_ideas"]
        )
        assert "agmarknet" in body["data_collection_status"]["missing_evidence"]
        assert "agmarknet" in body["data_collection_status"]["non_blocking_evidence"]
        blocking = set(body["data_collection_status"]["blocking_missing_evidence"])
        non_blocking = set(body["data_collection_status"]["non_blocking_evidence"])
        assert blocking.isdisjoint(non_blocking)
        withholding_warnings = [
            warning for warning in body["stale_warnings"]
            if warning.startswith("Income prediction withheld.")
        ]
        assert len(withholding_warnings) == 1
        assert "Blocking evidence missing:" in withholding_warnings[0]
        assert "agmarknet" not in withholding_warnings[0].lower()
        assert "diesel" not in withholding_warnings[0].lower()
    finally:
        app.dependency_overrides.clear()


def test_missing_forecasts_block_recommendations_with_and_without_budget(db_session):
    now = datetime.now(timezone.utc)
    user = User(phone_number="+919876500123", full_name="Profit Audit Farmer", role=UserRole.FARMER, is_active=True)
    db_session.add(user)
    db_session.flush()

    profile = FarmerProfile(
        user_id=user.id,
        state="Kerala",
        district="Idukki",
        latitude=9.85,
        longitude=76.97,
    )
    db_session.add(profile)
    db_session.flush()

    db_session.add(
        AgriculturalPlot(
            farmer_profile_id=profile.id,
            plot_name="Audit Plot",
            acreage=2.47105,  # ~1.0 ha
            soil_type="ALLUVIAL",
            water_source="CANAL",
        )
    )
    # Seed Paddy (lower revenue, lower cost -> higher net profit) vs Banana (higher revenue, much higher cost -> lower net profit)
    db_session.add(
        MarketPriceTrend(
            state="Kerala",
            district="Idukki",
            sector="CROP",
            mandi_name="Idukki Mandi",
            commodity_name="Paddy (Dhan) Common",
            observation_date=date(2026, 12, 5),
            modal_price=3000.0,
            min_price=2900.0,
            max_price=3100.0,
            arrival_quantity=25.0,
            price_unit="quintal",
            official_source="AGMARKNET",
            source_id="data_gov_in_agmarknet",
            data_quality=DataQuality.LIVE.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="mkt_auto_paddy",
            fetched_at=now,
        )
    )
    db_session.add(
        MarketPriceTrend(
            state="Kerala",
            district="Idukki",
            sector="CROP",
            mandi_name="Idukki Mandi",
            commodity_name="Banana",
            observation_date=date(2026, 12, 5),
            modal_price=3500.0,
            min_price=2500.0,
            max_price=4500.0,
            arrival_quantity=10.0,
            price_unit="quintal",
            official_source="AGMARKNET",
            source_id="data_gov_in_agmarknet",
            data_quality=DataQuality.LIVE.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="mkt_auto_banana",
            fetched_at=now,
        )
    )
    for crop_nm, amt, dkey in [
        ("Paddy (Dhan) Common", 45000.0, "cost_auto_paddy"),
        ("Banana", 180000.0, "cost_auto_banana"),
    ]:
        db_session.add(
            CultivationCostRecord(
                crop=crop_nm,
                cost_category="human_labour",
                amount=amt,
                unit="INR/hectare",
                state="Kerala",
                district="Idukki",
                season="KHARIF",
                effective_date=date(2026, 11, 15),
                source="KAU Package of Practices",
                data_quality=DataQuality.HISTORICAL.value,
                validation_status=ValidationStatus.VALID.value,
                dedupe_key=dkey,
                fetched_at=now,
            )
        )
    db_session.commit()

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        token = create_access_token(subject=str(user.id))

        res = client.post(
            "/api/v1/decision/auto-recommend",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "latitude": 9.85,
                "longitude": 76.97,
                "district": "Idukki",
                "state": "Kerala",
                "original_crop": "paddy",
                "season": "KHARIF",
                "farm_area": 2.47105,
                "area_unit": "acres",
                "irrigation_available": True,
                "budget_inr": 80000.0,
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["recommended_alternatives"] == []
        assert body["data_collection_status"]["missing_evidence"]
        assert body["decision_plan"] is None

        res_unbounded = client.post(
            "/api/v1/decision/auto-recommend",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "latitude": 9.85,
                "longitude": 76.97,
                "district": "Idukki",
                "state": "Kerala",
                "original_crop": "paddy",
                "season": "KHARIF",
                "farm_area": 2.47105,
                "area_unit": "acres",
                "irrigation_available": True,
            },
        )
        assert res_unbounded.status_code == 200, res_unbounded.text
        unbounded_body = res_unbounded.json()
        assert unbounded_body["recommended_alternatives"] == []
        assert unbounded_body["decision_plan"] is None
        assert unbounded_body["data_collection_status"]["missing_evidence"] == body["data_collection_status"]["missing_evidence"]
    finally:
        app.dependency_overrides.clear()


def test_run_soil_spatial_job_commits_cached_estimate(monkeypatch):
    """Scheduler job must commit the SAVEPOINT-flushed SoilGrids row before closing its session."""
    from unittest.mock import patch
    from app.core.database import SessionLocal
    from app.intelligence.ingestion.scheduler import DataIngestionScheduler
    from app.intelligence.ingestion.soil_ingestor import soil_ingestor
    from app.models.soil import SoilSpatialEstimate

    sched = DataIngestionScheduler()
    monkeypatch.setattr(sched, "_priority_districts", lambda: ["palakkad"])

    sample_payload = {
        "properties": {
            "layers": [
                {"name": "phh2o", "depths": [{"values": {"mean": 57}}]},
                {"name": "soc", "depths": [{"values": {"mean": 355}}]},
                {"name": "nitrogen", "depths": [{"values": {"mean": 360}}]},
                {"name": "clay", "depths": [{"values": {"mean": 257}}]},
                {"name": "sand", "depths": [{"values": {"mean": 481}}]},
            ]
        }
    }
    check_db = SessionLocal()
    try:
        check_db.query(SoilSpatialEstimate).filter(SoilSpatialEstimate.district == "Palakkad").delete()
        check_db.commit()

        with patch.object(soil_ingestor.adapter, "fetch_point", return_value=sample_payload):
            results = sched.run_soil_spatial_job()

        assert results == [{"district": "Palakkad", "cached": True}]

        # Verify from a brand-new session that the row survived db.close()
        fresh_db = SessionLocal()
        try:
            saved = (
                fresh_db.query(SoilSpatialEstimate)
                .filter(SoilSpatialEstimate.district == "Palakkad")
                .first()
            )
            assert saved is not None
            assert saved.ph_level == 5.7
            assert saved.total_nitrogen_cg_per_kg == 360.0
            assert saved.total_nitrogen_unit == "cg/kg"
            assert saved.data_quality == "ESTIMATED"
            fresh_db.delete(saved)
            fresh_db.commit()
        finally:
            fresh_db.close()
    finally:
        check_db.close()
