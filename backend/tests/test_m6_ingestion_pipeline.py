"""M6.2 Tests: Unified Ingestion Framework, Soil Priority, Crop Production, Fuel & Transport."""

from datetime import date, datetime, timezone
import pytest
from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.ingestion.base_ingestor import build_stable_dedupe_key
from app.intelligence.ingestion.fuel_ingestor import calculate_transport_cost, fuel_ingestor
from app.intelligence.ingestion.production_ingestor import production_ingestor
from app.intelligence.ingestion.soil_ingestor import SoilIngestor
from app.models.economics import DistrictCropProduction, FuelPriceIndex
from app.models.ingestion import DataQualityReport, IngestionRun
from app.models.soil import FarmerSoilHealthCard, SoilSpatialEstimate
from app.models.user import FarmerProfile, User


@pytest.fixture()
def db_session():
    db = SessionLocal()
    existing = db.query(User).filter(User.phone_number == "+919999888877").first()
    if existing:
        db.query(FarmerSoilHealthCard).filter(FarmerSoilHealthCard.farmer_profile_id.in_(
            db.query(FarmerProfile.id).filter(FarmerProfile.user_id == existing.id)
        )).delete(synchronize_session=False)
        db.query(FarmerProfile).filter(FarmerProfile.user_id == existing.id).delete(synchronize_session=False)
        db.delete(existing)
        db.commit()
    try:
        yield db
    finally:
        db.rollback()
        db.query(SoilSpatialEstimate).delete()
        db.query(DistrictCropProduction).delete()
        db.query(FuelPriceIndex).delete()
        db.query(DataQualityReport).delete()
        db.query(IngestionRun).delete()
        u = db.query(User).filter(User.phone_number == "+919999888877").first()
        if u:
            db.query(FarmerProfile).filter(FarmerProfile.user_id == u.id).delete(synchronize_session=False)
            db.delete(u)
        db.commit()
        db.close()


def test_soil_priority_prefers_shc_then_survey_then_soilgrids(db_session):
    user = User(phone_number="+919999888877", full_name="Test Farmer", role="FARMER")
    db_session.add(user)
    db_session.flush()
    profile = FarmerProfile(user_id=user.id, state="Kerala", district="Palakkad")
    db_session.add(profile)
    db_session.commit()

    ingestor = SoilIngestor()

    # 1a. District-only query without locality or coordinates must NOT fall back to Alathur/Kavassery
    res_district_only = ingestor.resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=profile.id,
        state="Kerala",
        district="Palakkad",
        latitude=10.7867,
        longitude=76.6547,
        allow_remote_soilgrids=False,
    )
    assert res_district_only["status"] == "INSUFFICIENT_DATA"

    # 1b. Without SHC, matching Palakkad taluk/village resolves to official survey estimate
    res_survey = ingestor.resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=profile.id,
        state="Kerala",
        district="Palakkad",
        taluk="Alathur",
        village="Kavassery",
        allow_remote_soilgrids=False,
    )
    assert res_survey["status"] == "AVAILABLE"
    assert res_survey["data_quality"] == DataQuality.ESTIMATED.value
    assert res_survey["evidence_type"] == "SURVEYED"
    assert "SURVEY" in res_survey["measurement_type"]

    # 2. Unknown district with cached SoilSpatialEstimate falls back to SoilGrids
    sg = SoilSpatialEstimate(
        state="Karnataka",
        district="UnknownDistrict",
        latitude=12.972,
        longitude=77.595,
        depth_cm="0-5cm",
        ph_level=6.1,
        organic_carbon_percent=0.85,
        clay_percent=28.0,
        sand_percent=42.0,
        soil_texture="LOAMY",
        official_source="SoilGrids v2.0",
        spatial_resolution="250m",
        data_quality=DataQuality.ESTIMATED.value,
        validation_status=ValidationStatus.VALID.value,
        dedupe_key=build_stable_dedupe_key("soilgrids_v2", 12.972, 77.595, "0-5cm"),
    )
    db_session.add(sg)
    db_session.commit()

    res_sg = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Karnataka",
        district="UnknownDistrict",
        latitude=12.972,
        longitude=77.595,
        allow_remote_soilgrids=False,
    )
    assert res_sg["status"] == "AVAILABLE"
    assert res_sg["source_classification"] == "SOILGRIDS_SPATIAL_ESTIMATE"
    assert res_sg["source"] == "SoilGrids v2.0"
    assert res_sg["ph_level"] == 6.1
    assert res_sg["nitrogen_kg_per_hectare"] is None

    # 3. Unknown district without coords returns INSUFFICIENT_DATA
    res_none = ingestor.resolve_soil_with_provenance(
        db_session, state="Karnataka", district="UnknownDistrict", allow_remote_soilgrids=False
    )
    assert res_none["status"] == "INSUFFICIENT_DATA"
    assert res_none["data_quality"] == DataQuality.UNAVAILABLE.value


def test_production_ingestor_validates_yield_and_deduplicates(db_session):
    records = [
        {
            "state": "Kerala",
            "district": "Palakkad",
            "crop_name": "Paddy",
            "season": "VIRIPPU",
            "agricultural_year": "2023-24",
            "cultivated_area_ha": 35000.0,
            "production_tonnes": 105000.0,
            "reported_yield_t_ha": 3.0,
            "official_source": "DES Kerala",
            "publication_date": "2024-06-15",
        },
        # Duplicate should be skipped
        {
            "state": "Kerala",
            "district": "Palakkad",
            "crop_name": "Paddy",
            "season": "VIRIPPU",
            "agricultural_year": "2023-24",
            "cultivated_area_ha": 35000.0,
            "production_tonnes": 105000.0,
            "reported_yield_t_ha": 3.0,
            "official_source": "DES Kerala",
            "publication_date": "2024-06-15",
        },
        # Impossible yield (>150 t/ha) should be rejected
        {
            "state": "Kerala",
            "district": "Palakkad",
            "crop_name": "Paddy",
            "season": "MUNDAKAN",
            "agricultural_year": "2023-24",
            "cultivated_area_ha": 10.0,
            "production_tonnes": 5000.0,
            "official_source": "DES Kerala",
        },
    ]

    run = production_ingestor.ingest_records(db_session, records)
    assert run.status == "SUCCESS"
    assert run.records_inserted == 1
    assert run.records_skipped_duplicate == 1
    assert run.records_rejected == 1

    saved = db_session.query(DistrictCropProduction).one()
    assert saved.calculated_yield_t_ha == 3.0
    assert saved.validation_status == ValidationStatus.VALID.value


def test_fuel_ingestor_and_transparent_transport_cost(db_session):
    run = fuel_ingestor.ingest_records(
        db_session,
        [
            {
                "state": "Kerala",
                "district": "Palakkad",
                "diesel_rate_per_liter": 96.45,
                "petrol_rate_per_liter": 107.20,
                "effective_date": "2026-12-01",
                "official_source": "PPAC Portal",
            },
            # Invalid negative rate
            {
                "state": "Kerala",
                "district": "Palakkad",
                "diesel_rate_per_liter": -5.0,
                "petrol_rate_per_liter": 107.20,
                "effective_date": "2026-12-02",
            },
        ],
    )
    assert run.records_inserted == 1
    assert run.records_rejected == 1

    latest = fuel_ingestor.get_latest_diesel_rate(db_session, "Kerala", "Palakkad")
    assert latest is not None
    assert latest.diesel_rate_per_liter == 96.45

    cost = calculate_transport_cost(
        one_way_distance_km=30.0,
        diesel_price_inr_per_litre=latest.diesel_rate_per_liter,
        quantity_tonnes=2.0,
        cultivated_area_ha=1.0,
        vehicle_efficiency_km_per_litre=12.0,
        vehicle_capacity_tonnes=1.5,
        loading_unloading_inr=200.0,
    )
    # round_trip=60 km / 12 km/L = 5.0 L; fuel=482.25; trip=682.25; ceil(2.0/1.5)=2 trips -> 1364.50
    assert cost["status"] == "ESTIMATED"
    assert cost["fuel_litres_per_trip"] == 5.0
    assert cost["fuel_cost_per_trip_inr"] == 482.25
    assert cost["number_of_trips"] == 2
    assert cost["total_transport_cost_inr"] == 1364.50
    assert cost["transport_cost_per_tonne_inr"] == 682.25
    assert cost["transport_cost_per_ha_inr"] == 1364.50

    unavail = calculate_transport_cost(
        one_way_distance_km=30.0,
        diesel_price_inr_per_litre=96.45,
        quantity_tonnes=2.0,
        vehicle_efficiency_km_per_litre=None,
        vehicle_capacity_tonnes=1.5,
    )
    assert unavail["status"] == "UNAVAILABLE"
    assert "vehicle_efficiency_km_per_litre" in unavail["missing_inputs"]
