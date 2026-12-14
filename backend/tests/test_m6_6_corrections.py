"""M6.6 Regression Tests: Transport Cost, Cost Matrix, SoilGrids Nitrogen, and Yield Pipeline."""

from datetime import datetime, timezone
import math
import pytest

from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.forecasting.yield_forecaster import yield_forecaster
from app.intelligence.ingestion.cost_ingestor import cost_ingestor
from app.intelligence.ingestion.fuel_ingestor import calculate_transport_cost, fuel_ingestor
from app.intelligence.ingestion.production_ingestor import production_ingestor
from app.intelligence.ingestion.soil_ingestor import SoilGridsAdapter, SoilIngestor, is_valid_coordinates
from app.models.economics import CultivationCostRecord, DistrictCropProduction, FuelPriceIndex
from app.models.ingestion import DataQualityReport, IngestionRun
from app.models.soil import FarmerSoilHealthCard, SoilSpatialEstimate
from app.models.user import FarmerProfile, User
from app.services.cultivation_cost_service import cultivation_cost_service
from app.services.yield_estimation_service import yield_estimation_service


@pytest.fixture()
def db():
    session = SessionLocal()
    existing = session.query(User).filter(User.phone_number == "+919900112233").first()
    if existing:
        p_ids = [p.id for p in session.query(FarmerProfile.id).filter(FarmerProfile.user_id == existing.id).all()]
        if p_ids:
            session.query(FarmerSoilHealthCard).filter(FarmerSoilHealthCard.farmer_profile_id.in_(p_ids)).delete(synchronize_session=False)
        session.query(FarmerProfile).filter(FarmerProfile.user_id == existing.id).delete(synchronize_session=False)
        session.delete(existing)
        session.commit()
    try:
        yield session
    finally:
        session.rollback()
        u = session.query(User).filter(User.phone_number == "+919900112233").first()
        if u:
            p_ids = [p.id for p in session.query(FarmerProfile.id).filter(FarmerProfile.user_id == u.id).all()]
            if p_ids:
                session.query(FarmerSoilHealthCard).filter(FarmerSoilHealthCard.farmer_profile_id.in_(p_ids)).delete(synchronize_session=False)
            session.query(FarmerProfile).filter(FarmerProfile.user_id == u.id).delete(synchronize_session=False)
            session.delete(u)
        session.query(SoilSpatialEstimate).delete()
        session.query(DistrictCropProduction).delete()
        session.query(CultivationCostRecord).delete()
        session.query(FuelPriceIndex).delete()
        session.query(DataQualityReport).delete()
        session.query(IngestionRun).delete()
        session.commit()
        session.close()


def test_transport_cost_scales_by_trips_and_handles_missing_and_zero():
    # 1. Zero production
    zero = calculate_transport_cost(
        one_way_distance_km=20.0,
        diesel_price_inr_per_litre=95.0,
        predicted_yield_t_per_ha=0.0,
        cultivated_area_ha=2.0,
        vehicle_efficiency_km_per_litre=10.0,
        vehicle_capacity_tonnes=2.0,
    )
    assert zero["status"] == "ZERO_PRODUCTION"
    assert zero["total_transport_cost_inr"] == 0.0
    assert zero["number_of_trips"] == 0

    # 2. Missing capacity/efficiency never uses fabricated defaults
    missing = calculate_transport_cost(
        one_way_distance_km=20.0,
        diesel_price_inr_per_litre=95.0,
        quantity_tonnes=5.0,
        vehicle_efficiency_km_per_litre=10.0,
        vehicle_capacity_tonnes=None,
    )
    assert missing["status"] == "UNAVAILABLE"
    assert "vehicle_capacity_tonnes" in missing["missing_inputs"]

    # 3. Multiple trips + fuel price change
    low_fuel = calculate_transport_cost(
        one_way_distance_km=25.0,
        diesel_price_inr_per_litre=90.0,
        predicted_yield_t_per_ha=3.0,
        cultivated_area_ha=2.0,  # 6.0 tonnes
        vehicle_efficiency_km_per_litre=10.0,  # 50 km RT / 10 = 5 L -> 450/trip
        vehicle_capacity_tonnes=2.5,  # ceil(6.0 / 2.5) = 3 trips (fractional 2.4)
        tolls_inr=50.0,
        driver_charges_inr=300.0,
    )
    assert low_fuel["status"] == "ESTIMATED"
    assert low_fuel["fractional_expected_trips"] == 2.4
    assert low_fuel["number_of_trips"] == 3
    assert low_fuel["cost_per_trip_inr"] == 800.0  # 450 + 50 + 300
    assert low_fuel["total_transport_cost_inr"] == 2400.0
    assert low_fuel["transport_cost_per_tonne_inr"] == 400.0
    assert low_fuel["transport_cost_per_ha_inr"] == 1200.0

    high_fuel = calculate_transport_cost(
        one_way_distance_km=25.0,
        diesel_price_inr_per_litre=100.0,
        predicted_yield_t_per_ha=3.0,
        cultivated_area_ha=2.0,
        vehicle_efficiency_km_per_litre=10.0,
        vehicle_capacity_tonnes=2.5,
        tolls_inr=50.0,
        driver_charges_inr=300.0,
    )
    assert high_fuel["total_transport_cost_inr"] > low_fuel["total_transport_cost_inr"]


def test_cost_matrix_separates_cultivation_and_transport_without_double_counting(db):
    fuel_ingestor.ingest_records(
        db,
        [
            {
                "state": "Kerala",
                "district": "Palakkad",
                "diesel_rate_per_liter": 96.0,
                "petrol_rate_per_liter": 106.0,
                "effective_date": "2026-12-01",
                "official_source": "PPAC Portal",
            }
        ],
    )
    res = cultivation_cost_service.estimate_cost(
        crop_name="Paddy",
        db=db,
        state="Kerala",
        district="Palakkad",
        area_ha=2.0,
        season="VIRIPPU",
        farmer_costs=[
            {"category": "seeds", "amount": 3000.0, "unit": "INR/hectare"},
            {"category": "labour", "amount": 15000.0, "unit": "INR/hectare"},
        ],
        expected_yield_t_ha=3.0,
        mandi_distance_km=20.0,
        vehicle_efficiency_km_per_litre=10.0,
        vehicle_capacity_tonnes=4.0,  # 6t / 4t = 2 trips; 40km/10 * 96 = 384/trip * 2 = 768 total -> 384/ha
    )
    matrix = res["cost_matrix"]
    assert matrix["unit"] == "INR/ha"
    assert matrix["season"] == "VIRIPPU"
    assert matrix["total_cultivation_cost_per_ha"] == 18000.0
    assert matrix["transport_cost_per_ha"] == 384.0
    assert matrix["total_cost_per_ha"] == 18384.0
    # Missing categories must remain missing, not 0
    assert "organic_fertilizers" in res["missing_expense_categories"]


def test_soilgrids_nitrogen_unit_preserved_and_invalid_coords_rejected(db):
    assert is_valid_coordinates(0.0, 0.0) is False
    assert is_valid_coordinates(95.0, 76.0) is False
    assert is_valid_coordinates(10.7867, 76.6547) is True

    adapter = SoilGridsAdapter()
    parsed = adapter.parse_record(
        {
            "properties": {
                "layers": [
                    {"name": "phh2o", "depths": [{"values": {"mean": 58}}]},
                    {"name": "soc", "depths": [{"values": {"mean": 120}}]},
                    {"name": "nitrogen", "depths": [{"values": {"mean": 185}}]},
                    {"name": "clay", "depths": [{"values": {"mean": 250}}]},
                    {"name": "sand", "depths": [{"values": {"mean": 450}}]},
                ]
            }
        },
        datetime.now(timezone.utc),
    )
    assert parsed["ph_level"] == 5.8
    assert parsed["organic_carbon_percent"] == 1.2
    assert parsed["total_nitrogen_cg_per_kg"] == 185.0
    assert parsed["total_nitrogen_unit"] == "cg/kg"
    assert "nitrogen_kg_per_hectare" not in parsed

    ingestor = SoilIngestor(adapter=adapter)
    assert ingestor.get_or_fetch_soilgrids(db, latitude=0.0, longitude=0.0, allow_remote=False) is None

    # SHC laboratory measurement must take precedence over district/spatial estimates
    user = User(phone_number="+919900112233", full_name="SHC Farmer", role="FARMER")
    db.add(user)
    db.flush()
    profile = FarmerProfile(user_id=user.id, state="Kerala", district="Palakkad")
    db.add(profile)
    db.flush()
    shc = FarmerSoilHealthCard(
        farmer_profile_id=profile.id,
        ph_level=6.4,
        organic_carbon_percent=0.9,
        nitrogen_status="HIGH",
        phosphorus_status="MEDIUM",
        potassium_status="MEDIUM",
        testing_lab_name="Pattambi STL",
    )
    db.add(shc)
    db.commit()

    resolved = ingestor.resolve_soil_with_provenance(
        db, farmer_profile_id=profile.id, state="Kerala", district="Palakkad", allow_remote_soilgrids=False
    )
    assert resolved["source_classification"] == "FARMER_LABORATORY"
    assert resolved["data_quality"] == DataQuality.FARMER_PROVIDED.value
    assert resolved["ph_level"] == 6.4


def test_yield_estimation_service_fallback_and_fold_pipeline(db):
    # Insufficient production history -> falls back cleanly to deterministic estimator
    fallback_res = yield_estimation_service.estimate_crop_yield("Paddy", db=db, state="Kerala", district="Palakkad")
    assert fallback_res["yield_model_status"] == "DETERMINISTIC_BASELINE_FALLBACK"
    assert fallback_res["ml_yield_prediction"]["status"] == "INSUFFICIENT_DATA"

    # Populate 20 rows across 10 years so chronological fold pipeline runs
    rows = []
    for yr in range(2015, 2025):
        for season, base_y in [("VIRIPPU", 3.0), ("MUNDAKAN", 3.3)]:
            rows.append({
                "state": "Kerala",
                "district": "Palakkad",
                "crop_name": "Paddy",
                "season": season,
                "agricultural_year": f"{yr}-{str(yr + 1)[-2:]}",
                "cultivated_area_ha": 35000.0 + (yr - 2015) * 150.0,
                "production_tonnes": (35000.0 + (yr - 2015) * 150.0) * (base_y + (yr - 2015) * 0.08),
                "official_source": "DES Kerala",
                "publication_date": f"{yr + 1}-12-01",
            })
    production_ingestor.ingest_records(db, rows)
    eval_res = yield_forecaster.evaluate_yield_models(db, "Paddy", "Palakkad")
    assert eval_res["status"] == "EVALUATED"
    assert "ridge" in eval_res["results"]


def test_seasonal_cultivation_cost_retrieval_and_isolation(db, monkeypatch):
    from datetime import date
    monkeypatch.setattr("app.services.cultivation_cost_service.today_ist", lambda: date(2026, 10, 1))
    run = cost_ingestor.ingest_records(
        db,
        [
            {
                "crop": "Paddy",
                "cost_category": "seeds",
                "amount": 3200.0,
                "unit": "INR/hectare",
                "state": "Kerala",
                "district": "Palakkad",
                "season": "VIRIPPU",
                "effective_date": "2026-06-01",
                "source": "DES Kerala",
                "fetched_at": datetime.now(timezone.utc),
            },
            {
                "crop": "Paddy",
                "cost_category": "seeds",
                "amount": 4100.0,
                "unit": "INR/hectare",
                "state": "Kerala",
                "district": "Palakkad",
                "season": "MUNDAKAN",
                "effective_from": "2026-10-01",
                "effective_to": "2027-03-31",
                "source": "DES Kerala",
                "fetched_at": datetime.now(timezone.utc),
            },
        ],
    )
    assert run.records_inserted == 2

    res_v = cultivation_cost_service.estimate_cost(
        crop_name="Paddy", db=db, state="Kerala", district="Palakkad", area_ha=1.0, season="VIRIPPU"
    )
    res_m = cultivation_cost_service.estimate_cost(
        crop_name="Paddy", db=db, state="Kerala", district="Palakkad", area_ha=1.0, season="MUNDAKAN"
    )
    assert res_v["cost_matrix"]["total_cultivation_cost_per_ha"] == 3200.0
    assert res_m["cost_matrix"]["total_cultivation_cost_per_ha"] == 4100.0

    from app.models.economics import CultivationCostRecord
    scoped = db.query(CultivationCostRecord).filter_by(season="MUNDAKAN", district="Palakkad", source="DES Kerala")
    row = scoped.one()
    assert row.effective_date == row.effective_from == date(2026, 10, 1)
    assert scoped.filter(CultivationCostRecord.active_on(date(2026, 9, 30))).count() == 0
    assert scoped.filter(CultivationCostRecord.active_on(date(2027, 3, 31))).count() == 1
    assert scoped.filter(CultivationCostRecord.active_on(date(2027, 4, 1))).count() == 0
