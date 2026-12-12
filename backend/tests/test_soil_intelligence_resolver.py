"""Comprehensive regression suite for Automatic Soil Intelligence Resolver (PR 1)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from fastapi.testclient import TestClient
import pytest

from app.core.database import SessionLocal, get_db
from app.core.security import create_access_token
from app.intelligence.constants import DISTRICT_CENTROIDS, DataQuality, ValidationStatus
from app.intelligence.ingestion.base_ingestor import build_stable_dedupe_key
from app.intelligence.ingestion.soil_ingestor import SoilGridsAdapter, SoilIngestor
from app.main import app
from app.models.climate import WeatherObservation
from app.models.economics import CultivationCostRecord, MarketPriceTrend
from app.models.farm import AgriculturalPlot
from app.models.soil import DistrictSoilSurvey, FarmerSoilHealthCard, SoilSpatialEstimate
from app.models.user import FarmerProfile, User, UserRole
from app.services.geographic_master_service import ensure_pilot_geographies_seeded
from app.services.location_intelligence_service import resolve_location_agricultural_context


_TEST_PHONES = (
    "+919870001001",
    "+919870001002",
    "+919870001003",
    "+919870001004",
    "+919870001005",
)


def _cleanup(db) -> None:
    for phone in _TEST_PHONES:
        user = db.query(User).filter(User.phone_number == phone).first()
        if user is not None:
            prof = db.query(FarmerProfile).filter(FarmerProfile.user_id == user.id).first()
            if prof is not None:
                db.query(FarmerSoilHealthCard).filter(
                    FarmerSoilHealthCard.farmer_profile_id == prof.id
                ).delete(synchronize_session=False)
                db.query(AgriculturalPlot).filter(
                    AgriculturalPlot.farmer_profile_id == prof.id
                ).delete(synchronize_session=False)
                db.delete(prof)
            db.delete(user)

    db.query(DistrictSoilSurvey).filter(
        DistrictSoilSurvey.surveyor_name.like("TestSoilSuite:%")
    ).delete(synchronize_session=False)
    db.query(SoilSpatialEstimate).filter(
        SoilSpatialEstimate.state.in_(["Kerala", "TestState"])
    ).delete(synchronize_session=False)
    db.query(WeatherObservation).filter(
        WeatherObservation.dedupe_key.like("wx_soil_suite_%")
    ).delete(synchronize_session=False)
    db.query(MarketPriceTrend).filter(
        MarketPriceTrend.dedupe_key.like("mkt_soil_suite_%")
    ).delete(synchronize_session=False)
    db.query(CultivationCostRecord).filter(
        CultivationCostRecord.dedupe_key.like("cost_soil_suite_%")
    ).delete(synchronize_session=False)
    db.commit()


@pytest.fixture()
def db_session():
    db = SessionLocal()
    ensure_pilot_geographies_seeded(db)
    db.commit()
    _cleanup(db)
    try:
        yield db
    finally:
        db.rollback()
        _cleanup(db)
        db.close()


def test_kavassery_gets_matching_survey_while_pudussery_and_nallepilly_never_get_kavassery(db_session):
    # Seed Kavassery in DistrictSoilSurvey DB too to ensure DB `.first()` never leaks to other villages
    db_session.add(
        DistrictSoilSurvey(
            state="Kerala",
            district="Palakkad",
            taluk_block="Alathur",
            village_panchayath="Kavassery",
            soil_type="LATERITE",
            ph_level=5.75,
            organic_carbon_percent=0.66,
            nitrogen_kg_per_hectare=242.0,
            phosphorus_kg_per_hectare=21.0,
            potassium_kg_per_hectare=208.0,
            surveyor_name="TestSoilSuite:KAU Field Unit",
            tested_at=datetime(2026, 3, 25, tzinfo=timezone.utc),
        )
    )
    db_session.commit()

    ingestor = SoilIngestor()

    # 1. Kavassery farmer gets matching Kavassery survey (DB match with full provenance)
    kav = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Palakkad",
        taluk="Alathur",
        village="Kavassery",
        allow_remote_soilgrids=False,
    )
    assert kav["status"] == "AVAILABLE"
    assert kav["evidence_type"] == "SURVEYED"
    assert kav["data_quality"] == DataQuality.ESTIMATED.value
    assert kav["ph_level"] == pytest.approx(5.75)
    assert "Kavassery" in (kav["source"] or "")
    assert kav["geographic_coverage"]["is_exact_match"] is True
    assert kav["measurement_or_publication_date"] == "2026-03-25"
    assert kav["retrieved_at"] is not None
    assert kav["confidence"] == "MEDIUM"
    assert kav["limitations"]

    # 2. Pudussery / Puthussery farmer must NOT receive Kavassery/Alathur or Pirayiri survey
    for variant in ("Pudussery", "Puthussery"):
        pud = ingestor.resolve_soil_with_provenance(
            db_session,
            state="Kerala",
            district="Palakkad",
            village=variant,
            allow_remote_soilgrids=False,
        )
        assert pud["status"] == "INSUFFICIENT_DATA"
        assert pud["evidence_type"] == "UNAVAILABLE"
        assert pud["ph_level"] is None
        assert "Kavassery" not in str(pud)
        assert "Alathur" not in str(pud)

    # Even if taluk="Palakkad" is present, Pudussery must not get Pirayiri/Parli or Kavassery
    pud_with_taluk = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Palakkad",
        taluk="Palakkad",
        village="Pudussery",
        allow_remote_soilgrids=False,
    )
    assert pud_with_taluk["status"] == "INSUFFICIENT_DATA"
    assert "Kavassery" not in str(pud_with_taluk)
    assert "Pirayiri" not in str(pud_with_taluk)

    # 3. Nallepilly / Nalleppilly farmer must NOT receive Kavassery or Kozhinjampara/Muthalamada survey
    for variant in ("Nallepilly", "Nalleppilly"):
        nal = ingestor.resolve_soil_with_provenance(
            db_session,
            state="Kerala",
            district="Palakkad",
            block="Chittur Block Panchayat",
            panchayat="Nallepilly Grama Panchayat",
            village=variant,
            allow_remote_soilgrids=False,
        )
        assert nal["status"] == "INSUFFICIENT_DATA"
        assert nal["evidence_type"] == "UNAVAILABLE"
        assert nal["recommended_action"] == "AGRICULTURAL_OFFICE_SOIL_TEST"
        assert "Kavassery" not in str(nal)
        assert "Kozhinjampara" not in str(nal)


def test_exact_geographic_aliases_resolve_local_surveys_correctly(db_session):
    db_session.add(
        DistrictSoilSurvey(
            state="Kerala",
            district="Palakkad",
            taluk_block="Malampuzha Block Panchayat",
            village_panchayath="Pudussery Grama Panchayat",
            soil_type="RED_LOAMY",
            ph_level=6.15,
            organic_carbon_percent=0.71,
            nitrogen_kg_per_hectare=255.0,
            phosphorus_kg_per_hectare=19.0,
            potassium_kg_per_hectare=215.0,
            surveyor_name="TestSoilSuite:Soil Survey Palakkad",
            tested_at=datetime(2026, 4, 10, tzinfo=timezone.utc),
        )
    )
    db_session.add(
        DistrictSoilSurvey(
            state="Kerala",
            district="Palakkad",
            taluk_block="Chittur Block Panchayat",
            village_panchayath="Nallepilly Grama Panchayat",
            soil_type="CLAY_LOAM",
            ph_level=6.95,
            organic_carbon_percent=0.59,
            surveyor_name="TestSoilSuite:Chittur Field Unit",
            tested_at=datetime(2026, 4, 12, tzinfo=timezone.utc),
        )
    )
    db_session.commit()

    ingestor = SoilIngestor()

    # Spelling alias "Puthussery" resolves via M8.1 to "Pudussery Grama Panchayat" survey
    res_pud = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Palakkad",
        village="Puthussery",
        allow_remote_soilgrids=False,
    )
    assert res_pud["status"] == "AVAILABLE"
    assert res_pud["evidence_type"] == "SURVEYED"
    assert res_pud["ph_level"] == pytest.approx(6.15)
    assert res_pud["geographic_coverage"]["geo_id"] == "IN-KL-PKD-GP-221643"
    assert res_pud["geographic_coverage"]["is_exact_match"] is True

    # Spelling alias "Nalleppilly" resolves via M8.1 to "Nallepilly Grama Panchayat" survey
    res_nal = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Palakkad",
        village="Nalleppilly",
        allow_remote_soilgrids=False,
    )
    assert res_nal["status"] == "AVAILABLE"
    assert res_nal["evidence_type"] == "SURVEYED"
    assert res_nal["ph_level"] == pytest.approx(6.95)
    assert res_nal["geographic_coverage"]["geo_id"] == "IN-KL-PKD-GP-221620"


def test_matching_survey_takes_precedence_over_soilgrids_and_missing_survey_falls_through(db_session):
    # Cache SoilGrids estimates for BOTH Kavassery plot coords and Pudussery plot coords
    kav_lat, kav_lon = 10.638, 76.495
    pud_lat, pud_lon = 10.795, 76.748
    db_session.add_all([
        SoilSpatialEstimate(
            state="Kerala",
            district="Palakkad",
            latitude=kav_lat,
            longitude=kav_lon,
            depth_cm="0-5cm",
            ph_level=4.9,
            organic_carbon_percent=1.1,
            total_nitrogen_cg_per_kg=190.0,
            total_nitrogen_unit="cg/kg",
            soil_texture="SANDY_LOAM",
            official_source="SoilGrids v2.0",
            spatial_resolution="250m",
            data_quality=DataQuality.ESTIMATED.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key=build_stable_dedupe_key("soilgrids_v2", kav_lat, kav_lon, "0-5cm"),
        ),
        SoilSpatialEstimate(
            state="Kerala",
            district="Palakkad",
            latitude=pud_lat,
            longitude=pud_lon,
            depth_cm="0-5cm",
            ph_level=5.7,
            organic_carbon_percent=0.95,
            total_nitrogen_cg_per_kg=160.0,
            total_nitrogen_unit="cg/kg",
            clay_percent=24.0,
            sand_percent=46.0,
            soil_texture="LOAMY",
            official_source="SoilGrids v2.0",
            spatial_resolution="250m",
            data_quality=DataQuality.ESTIMATED.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key=build_stable_dedupe_key("soilgrids_v2", pud_lat, pud_lon, "0-5cm"),
        ),
    ])
    u = User(phone_number="+919870001001", full_name="Pudussery Farmer", role=UserRole.FARMER)
    db_session.add(u)
    db_session.flush()
    prof = FarmerProfile(
        user_id=u.id,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
    )
    db_session.add(prof)
    db_session.flush()
    plot = AgriculturalPlot(
        farmer_profile_id=prof.id,
        plot_name="Pudussery Plot 1",
        acreage=1.5,
        soil_type="LOAMY",
        water_source="CANAL",
        latitude=pud_lat,
        longitude=pud_lon,
    )
    db_session.add(plot)
    db_session.commit()

    ingestor = SoilIngestor()

    # 1. Kavassery has official soil_survey.json match -> takes precedence over cached SoilGrids
    res_kav = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Palakkad",
        taluk="Alathur",
        village="Kavassery",
        latitude=kav_lat,
        longitude=kav_lon,
        allow_remote_soilgrids=False,
    )
    assert res_kav["source_classification"] == "DISTRICT_SURVEY_ESTIMATE"
    assert res_kav["evidence_type"] == "SURVEYED"
    assert res_kav["ph_level"] == pytest.approx(5.8)

    # 2. Pudussery lacks local survey -> falls through using ACTUAL plot coordinates to SoilGrids
    res_pud = ingestor.resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=prof.id,
        plot_id=plot.id,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        allow_remote_soilgrids=False,
    )
    assert res_pud["status"] == "AVAILABLE"
    assert res_pud["source_classification"] == "SOILGRIDS_SPATIAL_ESTIMATE"
    assert res_pud["evidence_type"] == "ESTIMATED"
    assert res_pud["data_quality"] == DataQuality.ESTIMATED.value
    assert res_pud["ph_level"] == pytest.approx(5.7)
    assert res_pud["total_nitrogen_cg_per_kg"] == pytest.approx(160.0)
    assert res_pud["total_nitrogen_unit"] == "cg/kg"
    assert res_pud["nitrogen_kg_per_hectare"] is None
    assert res_pud["is_plot_specific"] is True
    assert res_pud["geographic_coverage"]["scope"] == "PLOT_COORDINATE_250M"
    assert res_pud["retrieved_at"] is not None
    assert res_pud["measurement_or_publication_date"] is None
    assert res_pud["confidence"] == "LOW"


def test_district_centroid_never_presented_as_plot_specific_and_shc_provenance_preserved(db_session):
    _, c_lat, c_lon = DISTRICT_CENTROIDS["Palakkad"]
    db_session.add(
        SoilSpatialEstimate(
            state="Kerala",
            district="Palakkad",
            latitude=round(c_lat, 3),
            longitude=round(c_lon, 3),
            depth_cm="0-5cm",
            ph_level=6.0,
            organic_carbon_percent=0.5,
            total_nitrogen_cg_per_kg=120.0,
            total_nitrogen_unit="cg/kg",
            official_source="SoilGrids v2.0",
            spatial_resolution="250m",
            data_quality=DataQuality.ESTIMATED.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key=build_stable_dedupe_key("soilgrids_v2", round(c_lat, 3), round(c_lon, 3), "0-5cm"),
        )
    )
    u = User(phone_number="+919870001002", full_name="Centroid Check", role=UserRole.FARMER)
    db_session.add(u)
    db_session.flush()
    prof = FarmerProfile(
        user_id=u.id,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        latitude=c_lat,
        longitude=c_lon,
    )
    db_session.add(prof)
    db_session.flush()
    plot_no_coords = AgriculturalPlot(
        farmer_profile_id=prof.id,
        plot_name="Unlocated Plot",
        acreage=1.0,
        soil_type="LOAMY",
        water_source="RAINFED",
        latitude=None,
        longitude=None,
    )
    db_session.add(plot_no_coords)
    db_session.commit()

    ingestor = SoilIngestor()

    # 1. Plot without coords must NOT present Palakkad district centroid as plot-specific data
    res_plot = ingestor.resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=prof.id,
        plot_id=plot_no_coords.id,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        latitude=prof.latitude,
        longitude=prof.longitude,
        allow_remote_soilgrids=False,
    )
    assert res_plot["status"] == "INSUFFICIENT_DATA"
    assert res_plot["is_plot_specific"] is False

    # 2. Direct district-centroid context is explicitly tagged DISTRICT_CENTROID, never plot-specific
    res_ctx = resolve_location_agricultural_context(
        db_session,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        latitude=c_lat,
        longitude=c_lon,
        location_source="DISTRICT_CENTROID",
        allow_remote_soil=False,
    )
    assert res_ctx["soil"]["status"] == "INSUFFICIENT_DATA"
    assert res_ctx["soil"]["geographic_resolution"] == "UNAVAILABLE"

    res_coord_only = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        latitude=c_lat,
        longitude=c_lon,
        allow_remote_soilgrids=False,
    )
    assert res_coord_only["is_plot_specific"] is False
    assert res_coord_only["geographic_coverage"]["scope"] == "DISTRICT_CENTROID"

    # 3. Partial SHC retains measurement provenance and NEVER fabricates missing organic_carbon_percent
    shc = FarmerSoilHealthCard(
        farmer_profile_id=prof.id,
        plot_id=plot_no_coords.id,
        ph_level=5.4,
        organic_carbon_percent=None,
        nitrogen_status="LOW",
        phosphorus_status="MEDIUM",
        potassium_status="HIGH",
        testing_lab_name="KVK Palakkad Lab",
        issue_date=datetime(2026, 4, 1, tzinfo=timezone.utc),
    )
    db_session.add(shc)
    db_session.commit()

    res_shc = ingestor.resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=prof.id,
        plot_id=plot_no_coords.id,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        allow_remote_soilgrids=False,
    )
    assert res_shc["status"] == "AVAILABLE"
    assert res_shc["source_classification"] == "FARMER_LABORATORY"
    assert res_shc["evidence_type"] == "MEASURED"
    assert res_shc["data_quality"] == DataQuality.FARMER_PROVIDED.value
    assert res_shc["ph_level"] == pytest.approx(5.4)
    assert res_shc["organic_carbon_percent"] is None
    assert res_shc["measurement_or_publication_date"] == "2026-04-01"
    assert res_shc["confidence"] == "HIGH"


def test_placeholder_json_does_not_fabricate_defaults_or_hide_missing_values(db_session):
    ingestor = SoilIngestor()
    # Ernakulam JSON is a skeleton placeholder ("Primary Agricultural Block", ph_range instead of ph_level)
    res_ekm = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Ernakulam",
        taluk="Aluva",
        allow_remote_soilgrids=False,
    )
    assert res_ekm["status"] == "INSUFFICIENT_DATA"
    assert res_ekm["ph_level"] is None
    assert res_ekm["organic_carbon_percent"] is None

    # SoilGrids adapter never defaults missing nitrogen/ph
    parsed = SoilGridsAdapter().parse_record({"properties": {"layers": []}}, datetime.now(timezone.utc))
    assert parsed["ph_level"] is None
    assert parsed["organic_carbon_percent"] is None
    assert parsed["total_nitrogen_cg_per_kg"] is None


def test_downstream_suitability_yield_and_decision_preserve_soil_provenance(db_session):
    now = datetime.now(timezone.utc)
    pud_lat, pud_lon = 10.799, 76.752
    db_session.add(
        SoilSpatialEstimate(
            state="Kerala",
            district="Palakkad",
            latitude=pud_lat,
            longitude=pud_lon,
            depth_cm="0-5cm",
            ph_level=5.6,
            organic_carbon_percent=0.88,
            total_nitrogen_cg_per_kg=175.0,
            total_nitrogen_unit="cg/kg",
            clay_percent=25.0,
            sand_percent=44.0,
            soil_texture="LOAMY",
            official_source="SoilGrids v2.0",
            spatial_resolution="250m",
            data_quality=DataQuality.ESTIMATED.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key=build_stable_dedupe_key("soilgrids_v2", pud_lat, pud_lon, "0-5cm"),
        )
    )
    db_session.add(
        WeatherObservation(
            state="Kerala",
            district="Palakkad",
            latitude=pud_lat,
            longitude=pud_lon,
            observation_date=date(2026, 12, 5),
            observation_type="HISTORICAL_DAILY",
            temp_mean_c=28.0,
            rainfall_mm=850.0,
            relative_humidity_pct=76.0,
            source_name="open_meteo_archive",
            data_quality=DataQuality.HISTORICAL.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="wx_soil_suite_1",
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
            dedupe_key="mkt_soil_suite_paddy",
            fetched_at=now,
        )
    )
    db_session.add(
        CultivationCostRecord(
            crop="Paddy (Dhan) Common",
            cost_category="human_labour",
            amount=55000.0,
            unit="INR/hectare",
            state="Kerala",
            district="Palakkad",
            season="KHARIF",
            effective_date=date(2026, 11, 15),
            source="KAU Package of Practices",
            data_quality=DataQuality.HISTORICAL.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="cost_soil_suite_paddy",
            fetched_at=now,
        )
    )

    u_pud = User(phone_number="+919870001003", full_name="Pudussery API Farmer", role=UserRole.FARMER)
    db_session.add(u_pud)
    db_session.flush()
    prof_pud = FarmerProfile(
        user_id=u_pud.id,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        latitude=pud_lat,
        longitude=pud_lon,
    )
    db_session.add(prof_pud)
    db_session.commit()

    def _ov():
        yield db_session

    app.dependency_overrides[get_db] = _ov
    try:
        client = TestClient(app)

        # 1. Suitability for Pudussery with use_regional_soil_estimate=true & NO coords -> missing soil (NOT Kavassery)
        suit_no_coords = client.get(
            "/api/v1/crops/suitability",
            params={
                "state": "Kerala",
                "district": "Palakkad",
                "village": "Pudussery",
                "use_regional_soil_estimate": "true",
                "crop": "Paddy",
            },
        )
        assert suit_no_coords.status_code == 200
        nc_data = suit_no_coords.json()
        assert nc_data["resolved_context"]["soil_ph"] is None
        assert nc_data["resolved_context"]["soil_resolution"]["status"] == "INSUFFICIENT_DATA"

        # 2. Suitability & Yield for Pudussery with plot coords -> SoilGrids labelled ESTIMATED
        suit_sg = client.get(
            "/api/v1/crops/suitability",
            params={
                "state": "Kerala",
                "district": "Palakkad",
                "village": "Pudussery",
                "latitude": pud_lat,
                "longitude": pud_lon,
                "use_regional_soil_estimate": "true",
                "crop": "Paddy",
            },
        )
        assert suit_sg.status_code == 200
        sg_data = suit_sg.json()
        assert sg_data["resolved_context"]["soil_ph"] == pytest.approx(5.6)
        assert sg_data["resolved_context"]["nitrogen_kg_ha"] is None
        assert sg_data["input_provenance"]["soil_ph"].startswith("ESTIMATED:")
        assert sg_data["resolved_context"]["soil_resolution"]["evidence_type"] == "ESTIMATED"
        assert sg_data["resolved_context"]["soil_resolution"]["total_nitrogen_unit"] == "cg/kg"

        yield_sg = client.post(
            "/api/v1/crops/estimate-yield",
            json={
                "crop_name": "Paddy",
                "state": "Kerala",
                "district": "Palakkad",
                "village": "Pudussery",
                "latitude": pud_lat,
                "longitude": pud_lon,
                "use_regional_soil_estimate": True,
                "area_ha": 1.0,
            },
        )
        assert yield_sg.status_code == 200
        ysg_data = yield_sg.json()
        assert ysg_data["soil_provenance"]["evidence_type"] == "ESTIMATED"
        assert ysg_data["soil_provenance"]["source"] == "SoilGrids v2.0"

        # 3. /api/v1/decision/auto-recommend must NOT relabel SoilGrids pH as FARMER_PROVIDED
        tok = create_access_token(str(u_pud.id))
        auto_res = client.post(
            "/api/v1/decision/auto-recommend",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "state": "Kerala",
                "district": "Palakkad",
                "village": "Pudussery",
                "latitude": pud_lat,
                "longitude": pud_lon,
                "season": "KHARIF",
                "farm_area": 1.0,
                "area_unit": "acres",
                "irrigation_available": True,
            },
        )
        assert auto_res.status_code == 200, auto_res.text
        auto_body = auto_res.json()
        assert auto_body["data_collection_status"]["soil"]["evidence_type"] == "ESTIMATED"
        assert auto_body["data_collection_status"]["soil"]["data_quality"] == DataQuality.ESTIMATED.value
        assert auto_body["decision_plan"]["input_provenance"]["soil_ph"]["data_quality"] == DataQuality.ESTIMATED.value
        assert auto_body["decision_plan"]["input_provenance"]["soil_ph"]["source"] == "SoilGrids v2.0"
        assert auto_body["decision_plan"]["input_provenance"]["soil_ph"]["value"] == pytest.approx(5.6)
    finally:
        app.dependency_overrides.clear()


def test_soil_resolve_endpoint_uses_plot_coordinates_and_enforces_plot_ownership(db_session):
    _, c_lat, c_lon = DISTRICT_CENTROIDS["Palakkad"]
    plot_lat, plot_lon = 10.802, 76.755
    db_session.add(
        SoilSpatialEstimate(
            state="Kerala",
            district="Palakkad",
            latitude=plot_lat,
            longitude=plot_lon,
            depth_cm="0-5cm",
            ph_level=5.9,
            organic_carbon_percent=0.92,
            total_nitrogen_cg_per_kg=168.0,
            total_nitrogen_unit="cg/kg",
            soil_texture="LOAMY",
            official_source="SoilGrids v2.0",
            spatial_resolution="250m",
            data_quality=DataQuality.ESTIMATED.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key=build_stable_dedupe_key("soilgrids_v2", plot_lat, plot_lon, "0-5cm"),
        )
    )
    u_owner = User(phone_number="+919870001004", full_name="Plot Owner", role=UserRole.FARMER)
    u_other = User(phone_number="+919870001005", full_name="Other Farmer", role=UserRole.FARMER)
    db_session.add_all([u_owner, u_other])
    db_session.flush()

    prof_owner = FarmerProfile(
        user_id=u_owner.id,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        latitude=c_lat,
        longitude=c_lon,
    )
    prof_other = FarmerProfile(user_id=u_other.id, state="Kerala", district="Palakkad", village="Kavassery")
    db_session.add_all([prof_owner, prof_other])
    db_session.flush()

    owner_plot = AgriculturalPlot(
        farmer_profile_id=prof_owner.id,
        plot_name="Mapped Pudussery Plot",
        acreage=2.0,
        soil_type="LOAMY",
        water_source="CANAL",
        latitude=plot_lat,
        longitude=plot_lon,
    )
    other_plot = AgriculturalPlot(
        farmer_profile_id=prof_other.id,
        plot_name="Other Plot",
        acreage=1.0,
        soil_type="LATERITE",
        water_source="WELL",
    )
    db_session.add_all([owner_plot, other_plot])
    db_session.commit()

    def _ov():
        yield db_session

    app.dependency_overrides[get_db] = _ov
    try:
        client = TestClient(app)
        tok_owner = create_access_token(str(u_owner.id))

        res = client.get(
            "/api/v1/soil/resolve",
            headers={"Authorization": f"Bearer {tok_owner}"},
            params={"plot_id": owner_plot.id},
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["source_classification"] == "SOILGRIDS_SPATIAL_ESTIMATE"
        assert data["evidence_type"] == "ESTIMATED"
        assert data["is_plot_specific"] is True
        assert data["geographic_coverage"]["scope"] == "PLOT_COORDINATE_250M"
        assert data["ph_level"] == pytest.approx(5.9)

        # Cross-farmer plot_id rejected cleanly with 404
        idor = client.get(
            "/api/v1/soil/resolve",
            headers={"Authorization": f"Bearer {tok_owner}"},
            params={"plot_id": other_plot.id},
        )
        assert idor.status_code == 404
    finally:
        app.dependency_overrides.clear()
