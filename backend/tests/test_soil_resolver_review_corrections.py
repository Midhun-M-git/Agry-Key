"""Regression tests for Soil Intelligence Resolver review corrections."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from app.core.database import SessionLocal, get_db
from app.core.security import create_access_token
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.ingestion.base_ingestor import build_stable_dedupe_key
from app.intelligence.ingestion.soil_ingestor import SoilGridsAdapter, SoilIngestor
from app.main import app
from app.models.farm import AgriculturalPlot
from app.models.soil import DistrictSoilSurvey, FarmerSoilHealthCard, SoilSpatialEstimate
from app.models.user import FarmerProfile, User, UserRole
from app.core.regions import district_registry
from app.intelligence.ingestion.soil_ingestor import _verified_geo_locality_terms
from app.models.geography import GeographicLocation
from app.services.agricultural_data_service import agricultural_data_service
from app.routers.crops import _resolve_authenticated_geography
from app.services.geographic_master_service import geographic_master_service
from app.services.geographic_master_service import ensure_pilot_geographies_seeded


_TEST_PHONES = (
    "+919870002001",
    "+919870002002",
    "+919870002003",
    "+919870002004",
    "+919870002005",
    "+919870002006",
    "+919870002007",
    "+919870002008",
    "+919870002009",
    "+919870002010",
    "+919870002011",
    "+919870002012",
    "+919870002013",
    "+919870002014",
    "+919870002015",
    "+919870002016",
    "+919870002017",
    "+919870002018",
    "+919870002019",
    "+919870002020",
    "+919870002021",
    "+919870002022",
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
        DistrictSoilSurvey.surveyor_name.like("TestCorr:%")
    ).delete(synchronize_session=False)
    db.query(SoilSpatialEstimate).filter(
        SoilSpatialEstimate.state.in_(["Kerala", "TestState"])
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


def _make_farmer(db, phone, *, state="Kerala", district="Palakkad", village="Pudussery",
                 latitude=None, longitude=None, sub_district=None):
    user = User(phone_number=phone, full_name=f"Corr {phone[-4:]}", role=UserRole.FARMER)
    db.add(user)
    db.flush()
    prof = FarmerProfile(
        user_id=user.id,
        state=state,
        district=district,
        village=village,
        sub_district=sub_district,
        latitude=latitude,
        longitude=longitude,
    )
    db.add(prof)
    db.flush()
    return user, prof


def _soilgrids_row(db, lat, lon, *, ph=6.0, oc=0.8, texture="LOAMY", state="Kerala", district="Palakkad",
                   validation_status=ValidationStatus.VALID.value):
    lat_r, lon_r = round(float(lat), 3), round(float(lon), 3)
    row = SoilSpatialEstimate(
        state=state,
        district=district,
        latitude=lat_r,
        longitude=lon_r,
        depth_cm="0-5cm",
        ph_level=ph,
        organic_carbon_percent=oc,
        total_nitrogen_cg_per_kg=150.0,
        total_nitrogen_unit="cg/kg",
        soil_texture=texture,
        official_source="SoilGrids v2.0",
        spatial_resolution="250m",
        data_quality=DataQuality.ESTIMATED.value,
        validation_status=validation_status,
        dedupe_key=build_stable_dedupe_key("soilgrids_v2", lat_r, lon_r, "0-5cm"),
        fetched_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.commit()
    return row


def test_unlocated_explicit_plot_never_inherits_profile_coordinates(db_session):
    """Explicit plot without coordinates must not inherit non-centroid profile coords as plot-specific."""
    prof_lat, prof_lon = 10.95, 76.80  # valid, non-centroid Palakkad-area coordinates
    _, prof = _make_farmer(
        db_session, "+919870002001",
        latitude=prof_lat, longitude=prof_lon,
    )
    plot = AgriculturalPlot(
        farmer_profile_id=prof.id,
        plot_name="Unlocated Plot",
        acreage=1.0,
        soil_type="LOAMY",
        water_source="RAINFED",
        latitude=None,
        longitude=None,
    )
    db_session.add(plot)
    db_session.commit()
    _soilgrids_row(db_session, prof_lat, prof_lon, ph=5.5)

    ingestor = SoilIngestor()

    # Resolver-level: even if a caller passes profile coordinates alongside an
    # explicit unlocated plot_id, the result must not be plot-specific.
    res = ingestor.resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=prof.id,
        plot_id=plot.id,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        latitude=prof_lat,
        longitude=prof_lon,
        allow_remote_soilgrids=False,
    )
    assert res["status"] == "AVAILABLE"
    assert res["source_classification"] == "SOILGRIDS_SPATIAL_ESTIMATE"
    assert res["is_plot_specific"] is False
    assert res["geographic_coverage"]["scope"] == "COORDINATE_250M"

    # Endpoint-level: /soil/resolve must not pass profile coordinates for an
    # unlocated explicit plot -> scoped estimate or INSUFFICIENT_DATA.
    user = db_session.query(User).filter(User.phone_number == "+919870002001").first()

    def _ov():
        yield db_session

    app.dependency_overrides[get_db] = _ov
    try:
        client = TestClient(app)
        tok = create_access_token(str(user.id))
        resp = client.get(
            "/api/v1/soil/resolve",
            headers={"Authorization": f"Bearer {tok}"},
            params={"plot_id": plot.id},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["status"] == "INSUFFICIENT_DATA"
        assert data["is_plot_specific"] is False
    finally:
        app.dependency_overrides.clear()


def test_multi_plot_shc_resolution_and_cross_plot_isolation(db_session):
    """SHC plot filtering is separate from coordinate plot selection."""
    coord_lat, coord_lon = 10.80, 76.75
    _, prof = _make_farmer(db_session, "+919870002002")
    plot_coords = AgriculturalPlot(
        farmer_profile_id=prof.id,
        plot_name="Coordinated Plot",
        acreage=1.0,
        soil_type="LOAMY",
        water_source="CANAL",
        latitude=coord_lat,
        longitude=coord_lon,
    )
    plot_shc = AgriculturalPlot(
        farmer_profile_id=prof.id,
        plot_name="SHC Plot",
        acreage=1.0,
        soil_type="CLAY_LOAM",
        water_source="WELL",
        latitude=None,
        longitude=None,
    )
    db_session.add_all([plot_coords, plot_shc])
    db_session.commit()
    _soilgrids_row(db_session, coord_lat, coord_lon, ph=6.4)
    shc = FarmerSoilHealthCard(
        farmer_profile_id=prof.id,
        plot_id=plot_shc.id,
        ph_level=6.1,
        organic_carbon_percent=0.9,
        nitrogen_status="LOW",
        phosphorus_status="MEDIUM",
        potassium_status="HIGH",
        testing_lab_name="KVK Test Lab",
        issue_date=datetime(2026, 5, 1, tzinfo=timezone.utc),
    )
    db_session.add(shc)
    db_session.commit()

    ingestor = SoilIngestor()

    # plot_id omitted: the SHC bound to a different plot must never be combined
    # with this plot's coordinates. Only legitimately scoped evidence returns.
    res_omitted = ingestor.resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=prof.id,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        allow_remote_soilgrids=False,
    )
    assert res_omitted["status"] == "AVAILABLE"
    assert res_omitted["source_classification"] == "SOILGRIDS_SPATIAL_ESTIMATE"
    assert res_omitted["geographic_coverage"]["plot_id"] == plot_coords.id
    assert res_omitted["is_plot_specific"] is True
    assert res_omitted["ph_level"] == pytest.approx(6.4)

    # Explicit plot with coordinates: the other plot's SHC must never leak.
    res_explicit = ingestor.resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=prof.id,
        plot_id=plot_coords.id,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        allow_remote_soilgrids=False,
    )
    assert res_explicit["status"] == "AVAILABLE"
    assert res_explicit["source_classification"] == "SOILGRIDS_SPATIAL_ESTIMATE"
    assert res_explicit["geographic_coverage"]["plot_id"] == plot_coords.id
    assert res_explicit["ph_level"] == pytest.approx(6.4)

    # Explicit SHC plot returns its own measured card.
    res_shc_plot = ingestor.resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=prof.id,
        plot_id=plot_shc.id,
        state="Kerala",
        district="Palakkad",
        allow_remote_soilgrids=False,
    )
    assert res_shc_plot["source_classification"] == "FARMER_LABORATORY"
    assert res_shc_plot["ph_level"] == pytest.approx(6.1)
    assert res_shc_plot["geographic_coverage"]["plot_id"] == plot_shc.id


def test_chittur_taluk_only_is_low_confidence_non_exact_and_ambiguous_village_never_matches(db_session):
    ingestor = SoilIngestor()

    # Taluk-only request against village-scoped survey entries: partial coverage,
    # LOW confidence, non-exact.
    res_taluk = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Palakkad",
        taluk="Chittur",
        allow_remote_soilgrids=False,
    )
    assert res_taluk["status"] == "AVAILABLE"
    assert res_taluk["source_classification"] == "DISTRICT_SURVEY_ESTIMATE"
    assert res_taluk["geographic_coverage"]["scope"] == "BLOCK_TALUK"
    assert res_taluk["geographic_coverage"]["is_exact_match"] is False
    assert res_taluk["confidence"] == "LOW"
    assert any("not whole-taluk" in lim for lim in res_taluk["limitations"])

    # "Chittur" is an ambiguous locality (Block Panchayat + Municipality); a
    # village-scoped request must never be satisfied by taluk-level survey data.
    for kwargs in (
        {"village": "Chittur"},
        {"village": "Chittur", "taluk": "Chittur"},
    ):
        res_village = ingestor.resolve_soil_with_provenance(
            db_session,
            state="Kerala",
            district="Palakkad",
            allow_remote_soilgrids=False,
            **kwargs,
        )
        assert res_village["status"] == "INSUFFICIENT_DATA", kwargs
        assert res_village["confidence"] == "INSUFFICIENT"


def test_long_survey_authority_source_does_not_break_decision_endpoint(db_session):
    """Survey authority + locality labels longer than 160 chars must not 500."""
    long_authority = (
        "Kerala State Soil Survey and Soil Testing Laboratory Directorate of "
        "Agriculture Development and Farmers Welfare Department Government of "
        "Kerala (long-running village soil health monitoring programme)"
    )
    assert len(long_authority) > 160
    injected = {
        "state": "Kerala",
        "district": "Longdist",
        "survey_authority": long_authority,
        "last_updated": "2026-06-01",
        "panchayaths_and_taluks": [
            {
                "taluk": "Testtaluk",
                "village_panchayath": "Testville",
                "predominant_soil_type": "LATERITE",
                "ph_level": 6.4,
                "organic_carbon_percent": 0.7,
                "nitrogen_kg_ha": 240.0,
                "phosphorus_kg_ha": 20.0,
                "potassium_kg_ha": 200.0,
                "water_table_depth_m": 8.0,
                "suitable_crops": ["Paddy"],
            }
        ],
    }
    district_registry._soil_surveys["longdist"] = injected
    try:
        ingestor = SoilIngestor()
        res = ingestor.resolve_soil_with_provenance(
            db_session,
            state="Kerala",
            district="Longdist",
            village="Testville",
            allow_remote_soilgrids=False,
        )
        assert res["status"] == "AVAILABLE"
        assert len(res["source"]) > 160
        assert long_authority in res["source"]

        _, prof = _make_farmer(
            db_session, "+919870002003",
            district="Longdist", village="Testville",
        )

        def _ov():
            yield db_session

        app.dependency_overrides[get_db] = _ov
        try:
            client = TestClient(app)
            user = db_session.query(User).filter(User.phone_number == "+919870002003").first()
            tok = create_access_token(str(user.id))
            resp = client.post(
                "/api/v1/decision/auto-recommend",
                headers={"Authorization": f"Bearer {tok}"},
                json={"season": "KHARIF"},
            )
            assert resp.status_code == 200, resp.text
            body = resp.json()
            soil_status = body["data_collection_status"]["soil"]
            assert soil_status["status"] == "AVAILABLE"
            # Full source label preserved in provenance (not truncated to 160).
            assert soil_status["source"] == res["source"]
            assert len(soil_status["source"]) > 160
        finally:
            app.dependency_overrides.clear()
    finally:
        district_registry._soil_surveys.pop("longdist", None)


def test_crop_endpoints_resolve_district_from_profile_and_reject_foreign_plots(db_session):
    """Authenticated farmer's profile supplies omitted state/district; foreign plots 404."""
    _, prof_co = _make_farmer(
        db_session, "+919870002004",
        state="Tamil Nadu", district="Coimbatore", village=None,
    )
    _, prof_a = _make_farmer(db_session, "+919870002005", district="Palakkad")
    _, prof_b = _make_farmer(db_session, "+919870002006", district="Palakkad")
    own_plot = AgriculturalPlot(
        farmer_profile_id=prof_a.id, plot_name="Own", acreage=1.0,
        soil_type="LOAMY", water_source="CANAL",
    )
    foreign_plot = AgriculturalPlot(
        farmer_profile_id=prof_b.id, plot_name="Foreign", acreage=1.0,
        soil_type="LOAMY", water_source="CANAL",
    )
    db_session.add_all([own_plot, foreign_plot])
    db_session.commit()

    def _ov():
        yield db_session

    app.dependency_overrides[get_db] = _ov
    try:
        client = TestClient(app)
        tok_co = create_access_token(str(db_session.query(User).filter(
            User.phone_number == "+919870002004").first().id))
        tok_a = create_access_token(str(db_session.query(User).filter(
            User.phone_number == "+919870002005").first().id))

        # Coimbatore farmer, no explicit state/district -> profile location wins.
        suit = client.get(
            "/api/v1/crops/suitability",
            headers={"Authorization": f"Bearer {tok_co}"},
            params={"crop": "Paddy"},
        )
        assert suit.status_code == 200, suit.text
        assert suit.json()["district"] == "Coimbatore"
        assert suit.json()["state"] == "Tamil Nadu"

        yld = client.post(
            "/api/v1/crops/estimate-yield",
            headers={"Authorization": f"Bearer {tok_co}"},
            json={"crop_name": "Paddy"},
        )
        assert yld.status_code == 200, yld.text
        assert yld.json()["district"] == "Coimbatore"

        # Anonymous/public regional defaults are preserved.
        anon = client.get("/api/v1/crops/suitability", params={"crop": "Paddy"})
        assert anon.status_code == 200, anon.text
        assert anon.json()["district"] == "Palakkad"
        assert anon.json()["state"] == "Kerala"

        # Foreign and nonexistent plot IDs return 404 on both crop endpoints.
        for params_plot in (foreign_plot.id, 999999):
            r1 = client.get(
                "/api/v1/crops/suitability",
                headers={"Authorization": f"Bearer {tok_a}"},
                params={"crop": "Paddy", "plot_id": params_plot},
            )
            assert r1.status_code == 404, (params_plot, r1.text)
            r2 = client.post(
                "/api/v1/crops/estimate-yield",
                headers={"Authorization": f"Bearer {tok_a}"},
                json={"crop_name": "Paddy", "plot_id": params_plot},
            )
            assert r2.status_code == 404, (params_plot, r2.text)

        # Anonymous callers cannot probe plot IDs either.
        r3 = client.get(
            "/api/v1/crops/suitability",
            params={"crop": "Paddy", "plot_id": own_plot.id},
        )
        assert r3.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_hybrid_shc_and_spatial_estimate_keep_field_level_provenance(db_session):
    """Partial SHC supplemented by SoilGrids retains per-field evidence labels."""
    lat, lon = 10.82, 76.70
    _, prof = _make_farmer(db_session, "+919870002001")
    db_session.add(
        FarmerSoilHealthCard(
            farmer_profile_id=prof.id,
            plot_id=None,
            ph_level=5.4,
            organic_carbon_percent=None,  # missing -> must be supplemented
            nitrogen_status="LOW",
            phosphorus_status="MEDIUM",
            potassium_status="HIGH",
            testing_lab_name="KVK Hybrid Lab",
            issue_date=datetime(2026, 5, 1, tzinfo=timezone.utc),
        )
    )
    db_session.commit()
    _soilgrids_row(db_session, lat, lon, ph=5.9, oc=0.95, texture="SANDY_CLAY_LOAM")

    ctx = agricultural_data_service.resolve_environmental_context(
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        latitude=lat,
        longitude=lon,
        farmer_profile_id=prof.id,
        use_regional_soil_estimate=True,
        db=db_session,
    )

    prov = ctx["provenance"]
    # Field-level labels: SHC fields keep lab provenance; supplemented fields
    # keep ESTIMATED spatial-estimate provenance.
    assert prov["soil_ph"].startswith("SHC_LAB:")
    assert prov["soil_type"].startswith("ESTIMATED:")
    assert prov["organic_carbon_pct"].startswith("ESTIMATED:")
    assert prov["nitrogen_kg_ha"].startswith("SHC_STATUS:")

    agg = ctx["soil_resolution"]
    assert agg is not None
    assert agg["evidence_type"] == "HYBRID"
    assert agg["hybrid"] is True
    assert set(agg["supplemented_fields"]) >= {"soil_type", "organic_carbon_pct"}
    assert agg["supplemented_by"]["source_classification"] == "SOILGRIDS_SPATIAL_ESTIMATE"
    assert agg["supplemented_by"]["evidence_type"] == "ESTIMATED"


def test_rejected_soilgrids_cache_rows_are_not_reused(db_session):
    """REJECTED SoilSpatialEstimate rows must not be served from cache."""
    lat, lon = 10.85, 76.72
    rejected = _soilgrids_row(
        db_session, lat, lon, ph=4.1,
        validation_status=ValidationStatus.REJECTED.value,
    )
    ingestor = SoilIngestor()

    cached = ingestor.get_or_fetch_soilgrids(
        db_session, latitude=lat, longitude=lon, allow_remote=False,
    )
    assert cached is None

    res = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        latitude=lat,
        longitude=lon,
        allow_remote_soilgrids=False,
    )
    assert res["status"] == "INSUFFICIENT_DATA"
    assert res["ph_level"] is None

    # Re-validated rows become eligible again.
    rejected.validation_status = ValidationStatus.VALID.value
    db_session.commit()
    cached2 = ingestor.get_or_fetch_soilgrids(
        db_session, latitude=lat, longitude=lon, allow_remote=False,
    )
    assert cached2 is not None
    assert cached2.id == rejected.id


def test_crop_endpoints_reject_geography_contradicting_farmer_profile(db_session):
    """Explicit state/district inconsistent with the profile is rejected (422), never merged."""
    _, prof = _make_farmer(
        db_session, "+919870002007",
        state="Tamil Nadu", district="Coimbatore", village=None,
    )

    def _ov():
        yield db_session

    app.dependency_overrides[get_db] = _ov
    try:
        client = TestClient(app)
        user = db_session.query(User).filter(User.phone_number == "+919870002007").first()
        tok = create_access_token(str(user.id))
        headers = {"Authorization": f"Bearer {tok}"}

        # Tamil Nadu/Coimbatore profile + explicit Kerala state, district omitted.
        r1 = client.get(
            "/api/v1/crops/suitability",
            headers=headers,
            params={"crop": "Paddy", "state": "Kerala"},
        )
        assert r1.status_code == 422, r1.text
        r2 = client.post(
            "/api/v1/crops/estimate-yield",
            headers=headers,
            json={"crop_name": "Paddy", "state": "Kerala"},
        )
        assert r2.status_code == 422, r2.text

        # Tamil Nadu/Coimbatore profile + omitted state, explicit Palakkad district.
        r3 = client.get(
            "/api/v1/crops/suitability",
            headers=headers,
            params={"crop": "Paddy", "district": "Palakkad"},
        )
        assert r3.status_code == 422, r3.text
        r4 = client.post(
            "/api/v1/crops/estimate-yield",
            headers=headers,
            json={"crop_name": "Paddy", "district": "Palakkad"},
        )
        assert r4.status_code == 422, r4.text

        # Consistent partial enrichment: explicit state matching the profile
        # inherits the profile district; explicit district inherits the state.
        r5 = client.get(
            "/api/v1/crops/suitability",
            headers=headers,
            params={"crop": "Paddy", "state": "tamil nadu"},
        )
        assert r5.status_code == 200, r5.text
        assert r5.json()["state"] == "Tamil Nadu"
        assert r5.json()["district"] == "Coimbatore"

        r6 = client.post(
            "/api/v1/crops/estimate-yield",
            headers=headers,
            json={"crop_name": "Paddy", "district": "Coimbatore"},
        )
        assert r6.status_code == 200, r6.text
        assert r6.json()["district"] == "Coimbatore"
        assert r6.json()["state"] == "Tamil Nadu"

        r7 = client.get(
            "/api/v1/crops/suitability",
            headers=headers,
            params={"crop": "Paddy", "state": "Tamil Nadu", "district": "Coimbatore"},
        )
        assert r7.status_code == 200, r7.text

        # Anonymous regional defaults are preserved.
        r8 = client.get("/api/v1/crops/suitability", params={"crop": "Paddy"})
        assert r8.status_code == 200, r8.text
        assert r8.json()["district"] == "Palakkad"
        assert r8.json()["state"] == "Kerala"
    finally:
        app.dependency_overrides.clear()


def test_survey_aliases_require_explicit_verified_status(db_session):
    """Only aliases on VERIFIED geographic master records may extend survey matching."""
    verified_node = GeographicLocation(
        geo_id="IN-KL-PKD-GP-TESTVER",
        official_name="Verifiedville Grama Panchayat",
        normalized_name="verifiedville grama panchayat",
        aliases=["Verifiedville"],
        geo_type="GRAMA_PANCHAYAT",
        parent_geo_id="IN-KL-PKD",
        state="Kerala",
        district=None,
        verification_status="VERIFIED",
        source_reference="TestCorr:verified node",
    )
    unverified_node = GeographicLocation(
        geo_id="IN-KL-PKD-GP-TESTUNVER",
        official_name="Unverifiedville Grama Panchayat",
        normalized_name="unverifiedville grama panchayat",
        aliases=["Unverifiedville"],
        geo_type="GRAMA_PANCHAYAT",
        parent_geo_id="IN-KL-PKD",
        state="Kerala",
        district=None,
        verification_status="UNVERIFIED",
        source_reference="TestCorr:unverified node",
    )
    db_session.add_all([verified_node, unverified_node])
    db_session.commit()

    injected = {
        "state": "Kerala",
        "district": "Aliasdist",
        "survey_authority": "TestCorr Alias Survey",
        "last_updated": "2026-06-01",
        "panchayaths_and_taluks": [
            {
                "taluk": "AliasTaluk",
                "village_panchayath": "Aliasville",
                "aliases": ["Verifiedville", "Unverifiedville"],
                "predominant_soil_type": "LATERITE",
                "ph_level": 6.4,
                "organic_carbon_percent": 0.7,
                "nitrogen_kg_ha": 240.0,
                "phosphorus_kg_ha": 20.0,
                "potassium_kg_ha": 200.0,
                "water_table_depth_m": 8.0,
                "suitable_crops": ["Paddy"],
            }
        ],
    }
    district_registry._soil_surveys["aliasdist"] = injected
    try:
        ingestor = SoilIngestor()

        # VERIFIED alias is accepted and produces an exact village match.
        res_ok = ingestor.resolve_soil_with_provenance(
            db_session,
            state="Kerala",
            district="Aliasdist",
            village="Verifiedville",
            allow_remote_soilgrids=False,
        )
        assert res_ok["status"] == "AVAILABLE"
        assert res_ok["geographic_coverage"]["is_exact_match"] is True

        # UNVERIFIED alias must not broaden survey matching.
        res_bad = ingestor.resolve_soil_with_provenance(
            db_session,
            state="Kerala",
            district="Aliasdist",
            village="Unverifiedville",
            allow_remote_soilgrids=False,
        )
        assert res_bad["status"] == "INSUFFICIENT_DATA"

        # The verified official-name locality itself still matches.
        res_name = ingestor.resolve_soil_with_provenance(
            db_session,
            state="Kerala",
            district="Aliasdist",
            village="Aliasville",
            allow_remote_soilgrids=False,
        )
        assert res_name["status"] == "AVAILABLE"
        assert res_name["geographic_coverage"]["is_exact_match"] is True
    finally:
        district_registry._soil_surveys.pop("aliasdist", None)
        db_session.query(GeographicLocation).filter(
            GeographicLocation.geo_id.in_(
                ["IN-KL-PKD-GP-TESTVER", "IN-KL-PKD-GP-TESTUNVER"]
            )
        ).delete(synchronize_session=False)
        db_session.commit()


def test_verified_geo_locality_terms_rejects_missing_and_unverified_status(monkeypatch):
    """Missing/UNVERIFIED verification_status never contributes locality terms."""
    fake_nodes = [
        {
            "geo_id": "N1",
            "official_name": "Alpha Village",
            "aliases": ["Alpha"],
            "verification_status": "VERIFIED",
        },
        {
            "geo_id": "N2",
            "official_name": "Beta Village",
            "aliases": ["Beta"],
            "verification_status": "UNVERIFIED",
        },
        {
            "geo_id": "N3",
            "official_name": "Gamma Village",
            "aliases": ["Gamma"],
            "verification_status": None,
        },
        {
            "geo_id": "N4",
            "official_name": "Delta Village",
            "aliases": ["Delta"],
            "verification_status": "",
        },
    ]
    monkeypatch.setattr(geographic_master_service, "_load_nodes", lambda db: fake_nodes)
    terms = _verified_geo_locality_terms(None)

    assert "alpha" in terms
    assert "alpha village" in terms
    for rejected in ("beta", "beta village", "gamma", "gamma village", "delta", "delta village"):
        assert rejected not in terms


def _geo_call(db, prof, **overrides):
    kwargs = dict(
        authorized_profile_id=prof.id,
        db=db,
        state="Kerala",
        district="Palakkad",
        taluk=None,
        village=None,
        latitude=None,
        longitude=None,
        plot_id=None,
    )
    kwargs.update(overrides)
    return _resolve_authenticated_geography(**kwargs)


def test_explicit_taluk_does_not_inherit_contradictory_profile_locality(db_session):
    """Kerala/Palakkad/Alathur/Kavassery profile + Chittur request must not inherit
    Alathur, Kavassery, or the profile coordinates."""
    prof_lat, prof_lon = 10.92, 76.65
    _, prof = _make_farmer(
        db_session, "+919870002009",
        sub_district="Alathur", village="Kavassery",
        latitude=prof_lat, longitude=prof_lon,
    )

    eff_state, eff_district, eff_taluk, eff_village, eff_lat, eff_lon, *_ = _geo_call(
        db_session, prof, taluk="Chittur",
    )
    assert (eff_state, eff_district) == ("Kerala", "Palakkad")
    assert eff_taluk == "Chittur"
    assert eff_village is None
    assert eff_lat is None and eff_lon is None

    def _ov():
        yield db_session

    app.dependency_overrides[get_db] = _ov
    try:
        client = TestClient(app)
        user = db_session.query(User).filter(User.phone_number == "+919870002009").first()
        tok = create_access_token(str(user.id))
        headers = {"Authorization": f"Bearer {tok}"}

        suit = client.get(
            "/api/v1/crops/suitability",
            headers=headers,
            params={"crop": "Paddy", "taluk": "Chittur"},
        )
        assert suit.status_code == 200, suit.text
        body = suit.json()
        assert body["taluk"] == "Chittur"
        assert body["resolved_context"]["village"] is None
        assert "Kavassery" not in str(body["resolved_context"])

        yld = client.post(
            "/api/v1/crops/estimate-yield",
            headers=headers,
            json={"crop_name": "Paddy", "taluk": "Chittur"},
        )
        assert yld.status_code == 200, yld.text
        ybody = yld.json()
        coverage = (ybody.get("soil_provenance") or {}).get("geographic_coverage") or {}
        assert "Kavassery" not in str(coverage)
    finally:
        app.dependency_overrides.clear()


def test_explicit_village_does_not_inherit_contradictory_profile_taluk_or_coords(db_session):
    """Malampuzha/Puthussery profile + Nallepilly request (geo-master places it
    under Chittur Block) must not inherit Malampuzha or profile coordinates."""
    prof_lat, prof_lon = 10.83, 76.71
    _, prof = _make_farmer(
        db_session, "+919870002010",
        sub_district="Malampuzha", village="Puthussery",
        latitude=prof_lat, longitude=prof_lon,
    )

    eff_state, eff_district, eff_taluk, eff_village, eff_lat, eff_lon, *_ = _geo_call(
        db_session, prof, village="Nallepilly",
    )
    assert (eff_state, eff_district) == ("Kerala", "Palakkad")
    assert eff_taluk is None
    assert eff_village == "Nallepilly"
    assert eff_lat is None and eff_lon is None

    def _ov():
        yield db_session

    app.dependency_overrides[get_db] = _ov
    try:
        client = TestClient(app)
        user = db_session.query(User).filter(User.phone_number == "+919870002010").first()
        tok = create_access_token(str(user.id))
        headers = {"Authorization": f"Bearer {tok}"}

        for method in ("get", "post"):
            if method == "get":
                resp = client.get(
                    "/api/v1/crops/suitability",
                    headers=headers,
                    params={"crop": "Paddy", "village": "Nallepilly"},
                )
            else:
                resp = client.post(
                    "/api/v1/crops/estimate-yield",
                    headers=headers,
                    json={"crop_name": "Paddy", "village": "Nallepilly"},
                )
            assert resp.status_code == 200, resp.text
        suit = client.get(
            "/api/v1/crops/suitability",
            headers=headers,
            params={"crop": "Paddy", "village": "Nallepilly"},
        ).json()
        assert suit["resolved_context"]["village"] == "Nallepilly"
        assert suit["resolved_context"]["taluk"] is None
    finally:
        app.dependency_overrides.clear()


def test_consistent_partial_locality_keeps_profile_enrichment(db_session):
    """Requests consistent with the profile locality still receive taluk/village
    and coordinate enrichment; geo-master-verified aliases count as consistent."""
    prof_lat, prof_lon = 10.84, 76.72
    _, prof = _make_farmer(
        db_session, "+919870002011",
        sub_district="Malampuzha", village="Puthussery",
        latitude=prof_lat, longitude=prof_lon,
    )

    # Explicit taluk equal to the profile taluk -> village + coords inherited.
    r = _geo_call(db_session, prof, taluk="Malampuzha")
    assert r[3] == "Puthussery"
    assert r[4] == prof_lat and r[5] == prof_lon

    # Explicit village matching the profile village -> taluk + coords inherited.
    r = _geo_call(db_session, prof, village="Puthussery")
    assert r[2] == "Malampuzha"
    assert r[4] == prof_lat and r[5] == prof_lon

    # Geo-master-verified alias (Pudussery == Puthussery GP) -> consistent,
    # taluk inherited and coordinates retained.
    r = _geo_call(db_session, prof, village="Pudussery")
    assert r[2] == "Malampuzha"
    assert r[3] == "Pudussery"
    assert r[4] == prof_lat and r[5] == prof_lon

    # Endpoint: explicit consistent taluk still resolves the profile village.
    def _ov():
        yield db_session

    app.dependency_overrides[get_db] = _ov
    try:
        client = TestClient(app)
        user = db_session.query(User).filter(User.phone_number == "+919870002011").first()
        tok = create_access_token(str(user.id))
        suit = client.get(
            "/api/v1/crops/suitability",
            headers={"Authorization": f"Bearer {tok}"},
            params={"crop": "Paddy", "taluk": "Malampuzha"},
        )
        assert suit.status_code == 200, suit.text
        body = suit.json()
        assert body["resolved_context"]["taluk"] == "Malampuzha"
        assert body["resolved_context"]["village"] == "Puthussery"
    finally:
        app.dependency_overrides.clear()


def test_plot_and_explicit_coordinates_stay_scoped_under_locality_override(db_session):
    """plot_id and caller-supplied coordinates are never replaced by profile
    coordinates, even when the locality is consistent."""
    prof_lat, prof_lon = 10.85, 76.73
    _, prof = _make_farmer(
        db_session, "+919870002012",
        sub_district="Malampuzha", village="Puthussery",
        latitude=prof_lat, longitude=prof_lon,
    )
    plot = AgriculturalPlot(
        farmer_profile_id=prof.id,
        plot_name="Located Plot",
        acreage=1.0,
        soil_type="LOAMY",
        water_source="CANAL",
        latitude=10.50,
        longitude=76.40,
    )
    db_session.add(plot)
    db_session.commit()

    # Explicit plot: helper never substitutes profile coordinates.
    r = _geo_call(db_session, prof, plot_id=plot.id, taluk="Malampuzha")
    assert r[4] is None and r[5] is None

    # Caller-supplied coordinates win over profile coordinates.
    r = _geo_call(
        db_session, prof, taluk="Malampuzha", latitude=11.0, longitude=77.0,
    )
    assert r[4] == 11.0 and r[5] == 77.0


def test_partial_profile_locality_suppresses_coordinates_under_override(db_session):
    """Profiles missing taluk or village cannot validate an explicit locality
    override, so contradictory profile locality and coordinates are never merged."""
    # Profile A: village but NO sub_district, with coordinates.
    prof_lat, prof_lon = 10.95, 76.80
    _, prof_a = _make_farmer(
        db_session, "+919870002008",
        sub_district=None, village="Puthussery",
        latitude=prof_lat, longitude=prof_lon,
    )
    # Profile B: sub_district but NO village, with coordinates.
    _, prof_b = _make_farmer(
        db_session, "+919870002013",
        sub_district="Malampuzha", village=None,
        latitude=prof_lat, longitude=prof_lon,
    )
    _soilgrids_row(db_session, prof_lat, prof_lon, ph=5.5)

    # Explicit taluk override: profile village is not merged and coordinates
    # are suppressed because the profile has no taluk to validate against.
    r = _geo_call(db_session, prof_a, taluk="Chittur")
    assert (r[0], r[1], r[2], r[3]) == ("Kerala", "Palakkad", "Chittur", None)
    assert r[4] is None and r[5] is None

    # Explicit divergent village override on the village-only profile.
    r = _geo_call(db_session, prof_a, village="Nallepilly")
    assert r[3] == "Nallepilly"
    assert r[4] is None and r[5] is None

    # Explicit village override on the taluk-only profile: the profile taluk
    # is not merged (Nallepilly is geo-verified under Chittur, not Malampuzha)
    # and coordinates are suppressed.
    r = _geo_call(db_session, prof_b, village="Nallepilly")
    assert (r[2], r[3]) == (None, "Nallepilly")
    assert r[4] is None and r[5] is None

    # Consistent enrichment is preserved: a geo-master-verified alias of the
    # profile village keeps coordinate inheritance.
    r = _geo_call(db_session, prof_a, village="Pudussery")
    assert r[4] == prof_lat and r[5] == prof_lon

    # No locality override: full profile enrichment including coordinates.
    r = _geo_call(db_session, prof_a)
    assert r[3] == "Puthussery"
    assert r[4] == prof_lat and r[5] == prof_lon

    def _ov():
        yield db_session

    app.dependency_overrides[get_db] = _ov
    try:
        client = TestClient(app)
        user_a = db_session.query(User).filter(User.phone_number == "+919870002008").first()
        tok_a = create_access_token(str(user_a.id))
        headers_a = {"Authorization": f"Bearer {tok_a}"}

        # Conflicting explicit village on both endpoints: the unresolvable
        # override must not inherit profile coordinates (no COORDINATE_250M).
        suit_bad = client.get(
            "/api/v1/crops/suitability",
            headers=headers_a,
            params={
                "crop": "Paddy",
                "village": "Nowhereville",
                "use_regional_soil_estimate": "true",
            },
        )
        assert suit_bad.status_code == 200, suit_bad.text
        bad_soil = suit_bad.json()["resolved_context"].get("soil_resolution") or {}
        bad_scope = (bad_soil.get("geographic_coverage") or {}).get("scope")
        assert bad_soil.get("status") == "INSUFFICIENT_DATA"
        assert bad_scope != "COORDINATE_250M"

        yld_bad = client.post(
            "/api/v1/crops/estimate-yield",
            headers=headers_a,
            json={
                "crop_name": "Paddy",
                "village": "Nowhereville",
                "use_regional_soil_estimate": True,
            },
        )
        assert yld_bad.status_code == 200, yld_bad.text
        ybad_soil = yld_bad.json().get("soil_provenance") or {}
        ybad_scope = (ybad_soil.get("geographic_coverage") or {}).get("scope")
        assert ybad_soil.get("status") == "INSUFFICIENT_DATA"
        assert ybad_scope != "COORDINATE_250M"

        # Consistent enrichment on both endpoints: no override keeps the
        # profile village and coordinates -> coordinate-scoped SoilGrids estimate.
        suit_ok = client.get(
            "/api/v1/crops/suitability",
            headers=headers_a,
            params={"crop": "Paddy", "use_regional_soil_estimate": "true"},
        )
        assert suit_ok.status_code == 200, suit_ok.text
        ok_soil = suit_ok.json()["resolved_context"].get("soil_resolution") or {}
        ok_scope = (ok_soil.get("geographic_coverage") or {}).get("scope")
        assert ok_soil.get("status") == "AVAILABLE"
        assert ok_scope == "COORDINATE_250M"

        yld_ok = client.post(
            "/api/v1/crops/estimate-yield",
            headers=headers_a,
            json={"crop_name": "Paddy", "use_regional_soil_estimate": True},
        )
        assert yld_ok.status_code == 200, yld_ok.text
        yok_soil = yld_ok.json().get("soil_provenance") or {}
        yok_scope = (yok_soil.get("geographic_coverage") or {}).get("scope")
        assert yok_soil.get("status") == "AVAILABLE"
        assert yok_scope == "COORDINATE_250M"
    finally:
        app.dependency_overrides.clear()


def test_block_panchayat_geo_id_validated_against_profile_geography(db_session):
    """Explicit block/panchayat/geo_id are verified against effective geography:
    contradictions suppress inherited profile locality/coords (or 422 against
    explicit values); unverifiable geo_id is dropped."""
    prof_lat, prof_lon = 10.96, 76.81
    _, prof = _make_farmer(
        db_session, "+919870002014",
        sub_district="Malampuzha", village="Puthussery",
        latitude=prof_lat, longitude=prof_lon,
    )
    _soilgrids_row(db_session, prof_lat, prof_lon, ph=5.5)
    tn_node = GeographicLocation(
        geo_id="IN-TN-CBE-GP-TESTEXT",
        official_name="Foreignville Grama Panchayat",
        normalized_name="foreignville grama panchayat",
        aliases=["Foreignville"],
        geo_type="GRAMA_PANCHAYAT",
        parent_geo_id=None,
        state="Tamil Nadu",
        district="Coimbatore",
        verification_status="VERIFIED",
        source_reference="TestCorr:foreign node",
    )
    db_session.add(tn_node)
    db_session.commit()

    # Consistent extras preserve full enrichment.
    r = _geo_call(db_session, prof, block="Malampuzha Block Panchayat")
    assert r[2] == "Malampuzha" and r[3] == "Puthussery"
    assert r[4] == prof_lat and r[5] == prof_lon
    assert r[6] == "Malampuzha Block Panchayat"

    r = _geo_call(db_session, prof, panchayat="Pudussery Grama Panchayat")
    assert r[3] == "Puthussery"
    assert r[4] == prof_lat and r[5] == prof_lon

    r = _geo_call(db_session, prof, geo_id="IN-KL-PKD-GP-221643")
    assert r[3] == "Puthussery"
    assert r[4] == prof_lat and r[5] == prof_lon
    assert r[8] == "IN-KL-PKD-GP-221643"

    # Verified extras contradicting INHERITED profile locality suppress the
    # inherited taluk/village and coordinates; explicit extras are preserved.
    for kwargs, idx in (
        ({"block": "Chittur Block Panchayat"}, 6),
        ({"panchayat": "Nallepilly Grama Panchayat"}, 7),
        ({"geo_id": "IN-KL-PKD-GP-221620"}, 8),
        ({"geo_id": "IN-KL-PKD-VIL-627658"}, 8),
    ):
        r = _geo_call(db_session, prof, **kwargs)
        assert r[2] is None and r[3] is None, kwargs
        assert r[4] is None and r[5] is None, kwargs
        assert r[idx] == list(kwargs.values())[0]

    # Unverifiable geo_id is dropped and inherited locality/coords suppressed.
    r = _geo_call(db_session, prof, geo_id="IN-KL-PKD-GP-DOESNOTEXIST")
    assert r[2] is None and r[3] is None
    assert r[4] is None and r[5] is None
    assert r[8] is None

    # Ambiguous/unresolvable extras cannot be verified -> suppression, not merge.
    r = _geo_call(db_session, prof, block="Chittur")
    assert r[2] is None and r[3] is None
    assert r[4] is None and r[5] is None

    # Provable contradictions against EXPLICIT request locality are rejected.
    with pytest.raises(HTTPException) as exc:
        _geo_call(
            db_session, prof,
            taluk="Malampuzha Block Panchayat",
            block="Chittur Block Panchayat",
        )
    assert exc.value.status_code == 422

    # A verified geo_id outside the effective district is rejected.
    with pytest.raises(HTTPException) as exc:
        _geo_call(db_session, prof, geo_id="IN-TN-CBE-GP-TESTEXT")
    assert exc.value.status_code == 422

    def _ov():
        yield db_session

    app.dependency_overrides[get_db] = _ov
    try:
        client = TestClient(app)
        user = db_session.query(User).filter(User.phone_number == "+919870002014").first()
        tok = create_access_token(str(user.id))
        headers = {"Authorization": f"Bearer {tok}"}

        # Contradictory verified block on both endpoints: inherited profile
        # locality and coordinates are suppressed (no profile merge).
        for call in (
            lambda: client.get(
                "/api/v1/crops/suitability",
                headers=headers,
                params={
                    "crop": "Paddy",
                    "block": "Chittur Block Panchayat",
                    "use_regional_soil_estimate": "true",
                },
            ),
            lambda: client.post(
                "/api/v1/crops/estimate-yield",
                headers=headers,
                json={
                    "crop_name": "Paddy",
                    "block": "Chittur Block Panchayat",
                    "use_regional_soil_estimate": True,
                },
            ),
        ):
            resp = call()
            assert resp.status_code == 200, resp.text
            body = resp.json()
            if "resolved_context" in body:
                ctx = body["resolved_context"]
                assert ctx["taluk"] is None and ctx["village"] is None
                soil = ctx.get("soil_resolution") or {}
            else:
                soil = body.get("soil_provenance") or {}
            assert (soil.get("status") or "") != "AVAILABLE" or (
                (soil.get("geographic_coverage") or {}).get("scope")
                not in ("COORDINATE_250M", "PLOT_COORDINATE_250M")
            )

        # Consistent panchayat keeps profile enrichment on both endpoints.
        suit_ok = client.get(
            "/api/v1/crops/suitability",
            headers=headers,
            params={
                "crop": "Paddy",
                "panchayat": "Pudussery Grama Panchayat",
                "use_regional_soil_estimate": "true",
            },
        )
        assert suit_ok.status_code == 200, suit_ok.text
        ok_ctx = suit_ok.json()["resolved_context"]
        assert ok_ctx["village"] == "Puthussery"
        ok_soil = ok_ctx.get("soil_resolution") or {}
        assert (ok_soil.get("geographic_coverage") or {}).get("scope") == "COORDINATE_250M"

        yld_ok = client.post(
            "/api/v1/crops/estimate-yield",
            headers=headers,
            json={
                "crop_name": "Paddy",
                "panchayat": "Pudussery Grama Panchayat",
                "use_regional_soil_estimate": True,
            },
        )
        assert yld_ok.status_code == 200, yld_ok.text
        yok_soil = yld_ok.json().get("soil_provenance") or {}
        assert (yok_soil.get("geographic_coverage") or {}).get("scope") == "COORDINATE_250M"
    finally:
        app.dependency_overrides.clear()
    db_session.query(GeographicLocation).filter(
        GeographicLocation.geo_id == "IN-TN-CBE-GP-TESTEXT"
    ).delete(synchronize_session=False)
    db_session.commit()


def test_geo_id_alone_cannot_authorize_exact_survey_match(db_session):
    """A supplied geo_id must corroborate, never independently authorize, an
    exact soil-survey match."""
    injected = {
        "state": "Kerala",
        "district": "Geoiddist",
        "survey_authority": "TestCorr GeoId Survey",
        "last_updated": "2026-06-01",
        "panchayaths_and_taluks": [
            {
                "taluk": "GeotTaluk",
                "village_panchayath": "GeoOnlyville",
                "geo_id": "IN-KL-PKD-GP-TESTGEOID",
                "predominant_soil_type": "LATERITE",
                "ph_level": 6.4,
                "organic_carbon_percent": 0.7,
                "nitrogen_kg_ha": 240.0,
                "phosphorus_kg_ha": 20.0,
                "potassium_kg_ha": 200.0,
                "water_table_depth_m": 8.0,
                "suitable_crops": ["Paddy"],
            }
        ],
    }
    district_registry._soil_surveys["geoiddist"] = injected
    try:
        ingestor = SoilIngestor()
        base = dict(
            state="Kerala",
            district="Geoiddist",
            allow_remote_soilgrids=False,
        )

        # geo_id alone: no exact survey match.
        res = ingestor.resolve_soil_with_provenance(
            db_session, geo_id="IN-KL-PKD-GP-TESTGEOID", **base
        )
        assert res["status"] == "INSUFFICIENT_DATA"

        # Locality match without geo_id still authorizes the exact match.
        res = ingestor.resolve_soil_with_provenance(
            db_session, village="GeoOnlyville", **base
        )
        assert res["status"] == "AVAILABLE"
        assert res["geographic_coverage"]["is_exact_match"] is True

        # geo_id corroborating the same locality still authorizes exact match.
        res = ingestor.resolve_soil_with_provenance(
            db_session,
            village="GeoOnlyville",
            geo_id="IN-KL-PKD-GP-TESTGEOID",
            **base,
        )
        assert res["status"] == "AVAILABLE"
        assert res["geographic_coverage"]["is_exact_match"] is True

        # geo_id pointing at a different entry cannot override a contradictory
        # explicit locality.
        res = ingestor.resolve_soil_with_provenance(
            db_session,
            village="Otherville",
            geo_id="IN-KL-PKD-GP-TESTGEOID",
            **base,
        )
        assert res["status"] == "INSUFFICIENT_DATA"
    finally:
        district_registry._soil_surveys.pop("geoiddist", None)


def test_soilgrids_cache_reuses_only_valid_rows(db_session):
    """FLAGGED/REJECTED SoilSpatialEstimate cache rows are never reused."""
    lat, lon = 10.87, 76.74
    flagged = _soilgrids_row(
        db_session, lat, lon, ph=4.2,
        validation_status=ValidationStatus.FLAGGED.value,
    )
    ingestor = SoilIngestor()
    cached = ingestor.get_or_fetch_soilgrids(
        db_session, latitude=lat, longitude=lon, allow_remote=False,
    )
    assert cached is None

    res = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        latitude=lat,
        longitude=lon,
        allow_remote_soilgrids=False,
    )
    assert res["status"] == "INSUFFICIENT_DATA"
    assert res["ph_level"] is None

    flagged.validation_status = ValidationStatus.VALID.value
    db_session.commit()
    cached2 = ingestor.get_or_fetch_soilgrids(
        db_session, latitude=lat, longitude=lon, allow_remote=False,
    )
    assert cached2 is not None
    assert cached2.id == flagged.id


_SOILGRIDS_RAW = {
    "properties": {
        "layers": [
            {"name": "phh2o", "depths": [{"values": {"mean": 62.0}}]},
            {"name": "soc", "depths": [{"values": {"mean": 90.0}}]},
            {"name": "nitrogen", "depths": [{"values": {"mean": 150.0}}]},
            {"name": "clay", "depths": [{"values": {"mean": 250.0}}]},
            {"name": "sand", "depths": [{"values": {"mean": 400.0}}]},
        ]
    }
}


class _FakeSoilGridsAdapter(SoilGridsAdapter):
    def __init__(self, raw=None, exc=None):
        self._raw = raw
        self._exc = exc

    def fetch_point(self, latitude, longitude, depth="0-5cm"):
        if self._exc is not None:
            raise self._exc
        return self._raw


def test_soilgrids_invalid_cache_row_is_refreshed_not_duplicated(db_session):
    """REJECTED/FLAGGED rows refresh in place under the same dedupe key.

    Unrelated caller changes that are still pending on the session survive
    both a failed SoilGrids fetch and a successful cache refresh.
    """
    lat, lon = 10.88, 76.75

    def _track_pending(phone: str, marker: str):
        user, prof = _make_farmer(db_session, phone)
        user.full_name = marker
        prof.village = marker
        db_session.flush()
        return user.id, prof.id

    def _assert_pending(user_id: int, profile_id: int, marker: str) -> None:
        user = db_session.query(User).filter(User.id == user_id).one()
        assert user.full_name == marker
        profile = (
            db_session.query(FarmerProfile)
            .filter(FarmerProfile.id == profile_id)
            .one()
        )
        assert profile.user_id == user_id
        assert profile.village == marker

    fail_user_id, fail_profile_id = _track_pending(
        "+919870002015", "pending-failed-fetch",
    )
    failing = SoilIngestor(adapter=_FakeSoilGridsAdapter(exc=RuntimeError("remote down")))
    assert failing.get_or_fetch_soilgrids(
        db_session, latitude=lat, longitude=lon, allow_remote=True,
    ) is None
    _assert_pending(fail_user_id, fail_profile_id, "pending-failed-fetch")
    db_session.commit()

    refresh_cases = (
        (ValidationStatus.REJECTED.value, "+919870002017", "pending-rejected-refresh"),
        (ValidationStatus.FLAGGED.value, "+919870002018", "pending-flagged-refresh"),
    )
    for status, phone, marker in refresh_cases:
        row = _soilgrids_row(db_session, lat, lon, ph=4.0, validation_status=status)
        user_id, profile_id = _track_pending(phone, marker)
        ingestor = SoilIngestor(adapter=_FakeSoilGridsAdapter(raw=_SOILGRIDS_RAW))
        refreshed = ingestor.get_or_fetch_soilgrids(
            db_session, latitude=lat, longitude=lon, allow_remote=True,
        )
        assert refreshed is not None
        assert refreshed.id == row.id
        assert refreshed.validation_status == ValidationStatus.VALID.value
        assert refreshed.ph_level == pytest.approx(6.2)
        assert refreshed.dedupe_key == row.dedupe_key
        assert (
            db_session.query(SoilSpatialEstimate)
            .filter(SoilSpatialEstimate.dedupe_key == row.dedupe_key)
            .count()
            == 1
        )
        _assert_pending(user_id, profile_id, marker)
        db_session.delete(refreshed)
        db_session.commit()


def test_unverified_geo_ancestor_cannot_establish_consistency(db_session):
    """A VERIFIED geo_id whose only link to the profile locality runs through
    an UNVERIFIED ancestor must not establish geographic consistency."""
    prof_lat, prof_lon = 10.97, 76.82
    _, prof = _make_farmer(
        db_session, "+919870002016",
        sub_district="Malampuzha", village="Puthussery",
        latitude=prof_lat, longitude=prof_lon,
    )
    unver_bridge = GeographicLocation(
        geo_id="IN-TEST-UNVER-BRIDGE",
        official_name="Unverified Bridge Block",
        normalized_name="unverified bridge block",
        geo_type="BLOCK",
        parent_geo_id="IN-KL-PKD-BLK-6360",  # Malampuzha Block (VERIFIED)
        state="Kerala",
        district="Palakkad",
        verification_status="UNVERIFIED",
        source_reference="TestCorr:unverified bridge",
    )
    ver_child = GeographicLocation(
        geo_id="IN-TEST-VER-CHILD",
        official_name="Verified Child Locality",
        normalized_name="verified child locality",
        geo_type="GRAMA_PANCHAYAT",
        parent_geo_id="IN-TEST-UNVER-BRIDGE",
        state="Kerala",
        district="Palakkad",
        verification_status="VERIFIED",
        source_reference="TestCorr:verified child",
    )
    db_session.add_all([unver_bridge, ver_child])
    db_session.commit()
    try:
        r = _geo_call(db_session, prof, geo_id="IN-TEST-VER-CHILD")
        # The unverified bridge must not relate the child to Malampuzha /
        # Puthussery: inherited profile locality and coordinates are suppressed.
        assert r[2] is None and r[3] is None
        assert r[4] is None and r[5] is None
        assert r[8] == "IN-TEST-VER-CHILD"
    finally:
        db_session.query(GeographicLocation).filter(
            GeographicLocation.geo_id.in_(
                ["IN-TEST-UNVER-BRIDGE", "IN-TEST-VER-CHILD"]
            )
        ).delete(synchronize_session=False)
        db_session.commit()


def _mk_geo_node(geo_id, name, geo_type, status, *, parent=None, aliases=None,
                 state="Kerala", district="Palakkad"):
    return GeographicLocation(
        geo_id=geo_id,
        official_name=name,
        normalized_name=name.strip().lower(),
        aliases=aliases or [],
        geo_type=geo_type,
        parent_geo_id=parent,
        state=state,
        district=district,
        verification_status=status,
        source_reference="TestCorr:geo-fixture",
    )


def test_unverified_and_blank_geo_records_cannot_match_soil_end_to_end(db_session):
    """UNVERIFIED and blank-status geographic records must not resolve names,
    aliases, or authorise soil evidence anywhere in the resolution path."""
    nodes = [
        _mk_geo_node(
            "IN-TEST-UNVER-PHANTOM", "Phantomville Grama Panchayat",
            "GRAMA_PANCHAYAT", "UNVERIFIED", aliases=["Phantomville"],
        ),
        _mk_geo_node(
            "IN-TEST-BLANK-BLANK", "Blankville Grama Panchayat",
            "GRAMA_PANCHAYAT", "", aliases=["Blankville"],
        ),
    ]
    db_session.add_all(nodes)
    db_session.commit()
    ingestor = SoilIngestor()
    try:
        for name in ("Phantomville", "Blankville"):
            res = geographic_master_service.resolve_location(
                db_session, locality_name=name, state="Kerala", district="Palakkad"
            )
            assert res.status == "UNRESOLVED", name
            assert res.location is None

            soil = ingestor.resolve_soil_with_provenance(
                db_session,
                state="Kerala",
                district="Palakkad",
                village=name,
                allow_remote_soilgrids=False,
            )
            assert soil["status"] == "INSUFFICIENT_DATA", name
            assert soil["ph_level"] is None
            assert soil["geographic_coverage"]["geo_id"] is None
    finally:
        db_session.query(GeographicLocation).filter(
            GeographicLocation.geo_id.in_([n.geo_id for n in nodes])
        ).delete(synchronize_session=False)
        db_session.commit()


def test_mismatched_geo_id_village_and_district(db_session):
    """A verified geo_id contradicting the requested village is replaced by the
    verified resolution; one contradicting the requested district is dropped."""
    ingestor = SoilIngestor()

    # Village mismatch: caller geo_id is Nallepilly Village while the request
    # asks for Pudussery — the verified locality resolution must win.
    res = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Palakkad",
        village="Pudussery",
        geo_id="IN-KL-PKD-VIL-627658",
        allow_remote_soilgrids=False,
    )
    assert res["geographic_coverage"]["geo_id"] == "IN-KL-PKD-GP-221643"

    # District mismatch with no corroborating locality: the Palakkad geo_id must
    # be dropped rather than anchor an Erode-scoped result.
    res_dist = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Erode",
        geo_id="IN-KL-PKD-VIL-627658",
        allow_remote_soilgrids=False,
    )
    assert res_dist["geographic_coverage"]["geo_id"] is None


def test_conflicting_block_and_panchayat_overrides_rejected(db_session):
    """Block and panchayat on unrelated verified geo branches must 422."""
    _, prof = _make_farmer(db_session, "+919870002017")
    with pytest.raises(HTTPException) as exc:
        _geo_call(
            db_session, prof,
            block="Malampuzha Block",      # IN-KL-PKD-BLK-6360
            panchayat="Nallepilly",        # under Chittur Block
        )
    assert exc.value.status_code == 422


def test_unknown_explicit_locality_keeps_profile_coordinates_suppressed(db_session):
    """An explicit locality that cannot be verified must not inherit profile
    coordinates or produce coordinate-scoped soil evidence."""
    prof_lat, prof_lon = 10.95, 76.80
    _, prof = _make_farmer(
        db_session, "+919870002018",
        sub_district="Malampuzha", village="Puthussery",
        latitude=prof_lat, longitude=prof_lon,
    )
    r = _geo_call(db_session, prof, village="Nowhereville")
    assert r[3] == "Nowhereville"
    assert r[4] is None and r[5] is None
    assert r[9] is None  # no FARMER_PROFILE coordinate source either

    # Resolver-level: no coordinates -> no SoilGrids fallback for the unknown locality.
    res = SoilIngestor().resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=prof.id,
        state="Kerala",
        district="Palakkad",
        village="Nowhereville",
        allow_remote_soilgrids=False,
    )
    assert res["status"] == "INSUFFICIENT_DATA"
    assert res["ph_level"] is None


def test_partial_coordinate_inputs_never_reach_soilgrids(db_session):
    """Latitude-only or longitude-only input is not a coordinate pair."""
    ingestor = SoilIngestor()
    for kwargs in ({"latitude": 10.8}, {"longitude": 76.7}):
        res = ingestor.resolve_soil_with_provenance(
            db_session,
            state="Kerala",
            district="Palakkad",
            allow_remote_soilgrids=False,
            **kwargs,
        )
        assert res["status"] == "INSUFFICIENT_DATA", kwargs
        assert res["source_classification"] == "UNAVAILABLE"


def test_coordinates_are_independent_coordinate_scoped_evidence(db_session):
    """Explicit coordinates resolve a coordinate-scoped estimate even when they
    do not coincide with any verified locality; the source is labelled."""
    lat, lon = 9.9312, 76.2673  # far outside Palakkad pilot geography
    _soilgrids_row(db_session, lat, lon, ph=5.8, oc=0.6, state="Kerala", district="Palakkad")
    res = SoilIngestor().resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Palakkad",
        latitude=lat,
        longitude=lon,
        coordinate_source="REQUEST",
        allow_remote_soilgrids=False,
    )
    assert res["status"] == "AVAILABLE"
    assert res["source_classification"] == "SOILGRIDS_SPATIAL_ESTIMATE"
    assert res["geographic_coverage"]["scope"] == "COORDINATE_250M"
    assert res["is_plot_specific"] is False
    assert res["geographic_coverage"]["coordinate_source"] == "REQUEST"




def test_profile_coordinates_yield_to_single_plot_geometry(db_session):
    """Prefilled profile coordinates must not block the farmer's single
    coordinate-bearing plot from supplying verified plot geometry."""
    prof_lat, prof_lon = 10.9500, 76.6000  # non-centroid profile coordinates
    plot_lat, plot_lon = 10.8100, 76.7300
    _, prof = _make_farmer(
        db_session, "+919870002019",
        latitude=prof_lat, longitude=prof_lon,
    )
    plot = AgriculturalPlot(
        farmer_profile_id=prof.id,
        plot_name="Only Coord Plot",
        acreage=1.0,
        soil_type="LOAMY",
        water_source="CANAL",
        latitude=plot_lat,
        longitude=plot_lon,
    )
    db_session.add(plot)
    db_session.commit()
    _soilgrids_row(db_session, plot_lat, plot_lon, ph=6.6)
    _soilgrids_row(db_session, prof_lat, prof_lon, ph=5.1)

    ingestor = SoilIngestor()

    # Profile-scoped coordinates -> verified plot geometry wins.
    res_plot = ingestor.resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=prof.id,
        state="Kerala",
        district="Palakkad",
        latitude=prof_lat,
        longitude=prof_lon,
        coordinate_source="FARMER_PROFILE",
        allow_remote_soilgrids=False,
    )
    assert res_plot["status"] == "AVAILABLE"
    assert res_plot["is_plot_specific"] is True
    assert res_plot["geographic_coverage"]["plot_id"] == plot.id
    assert res_plot["geographic_coverage"]["coordinate_source"] == "PLOT_COORDINATES"
    assert res_plot["ph_level"] == pytest.approx(6.6)

    # Explicit caller coordinates still win over plot geometry.
    res_explicit = ingestor.resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=prof.id,
        state="Kerala",
        district="Palakkad",
        latitude=prof_lat,
        longitude=prof_lon,
        allow_remote_soilgrids=False,
    )
    assert res_explicit["is_plot_specific"] is False
    assert res_explicit["geographic_coverage"]["scope"] == "COORDINATE_250M"
    assert res_explicit["ph_level"] == pytest.approx(5.1)


def test_multi_plot_shc_cards_without_plot_id_are_ambiguous(db_session):
    """SHCs bound to two different plots with no coordinate tie-breaker must
    never be arbitrarily selected; the result is explicit insufficient data."""
    _, prof = _make_farmer(db_session, "+919870002020")
    plot_a = AgriculturalPlot(
        farmer_profile_id=prof.id, plot_name="A", acreage=1.0,
        soil_type="LOAMY", water_source="CANAL",
    )
    plot_b = AgriculturalPlot(
        farmer_profile_id=prof.id, plot_name="B", acreage=1.0,
        soil_type="CLAY", water_source="WELL",
    )
    db_session.add_all([plot_a, plot_b])
    db_session.flush()
    for pid, ph in ((plot_a.id, 5.5), (plot_b.id, 7.7)):
        db_session.add(
            FarmerSoilHealthCard(
                farmer_profile_id=prof.id,
                plot_id=pid,
                ph_level=ph,
                organic_carbon_percent=0.5,
                nitrogen_status="LOW",
                phosphorus_status="MEDIUM",
                potassium_status="HIGH",
                testing_lab_name=f"Lab-{pid}",
                issue_date=datetime(2026, 5, 1, tzinfo=timezone.utc),
            )
        )
    db_session.commit()

    res = SoilIngestor().resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=prof.id,
        state="Kerala",
        district="Palakkad",
        allow_remote_soilgrids=False,
    )
    assert res["status"] == "INSUFFICIENT_DATA"
    assert res["source_classification"] == "UNAVAILABLE"
    assert any("plot_id" in lim for lim in res["limitations"])


def test_shc_bound_to_coordinate_plot_is_eligible_without_plot_id(db_session):
    """With multiple plot-bound SHCs, the card belonging to the
    coordinate-selected plot is legitimate evidence, not an arbitrary pick."""
    coord_lat, coord_lon = 10.815, 76.735
    _, prof = _make_farmer(db_session, "+919870002021")
    plot_coords = AgriculturalPlot(
        farmer_profile_id=prof.id, plot_name="Coord", acreage=1.0,
        soil_type="LOAMY", water_source="CANAL",
        latitude=coord_lat, longitude=coord_lon,
    )
    plot_other = AgriculturalPlot(
        farmer_profile_id=prof.id, plot_name="Other", acreage=1.0,
        soil_type="CLAY", water_source="WELL",
    )
    db_session.add_all([plot_coords, plot_other])
    db_session.flush()
    # The OTHER plot's card is newer; without plot scoping it would win.
    db_session.add(
        FarmerSoilHealthCard(
            farmer_profile_id=prof.id, plot_id=plot_coords.id,
            ph_level=6.0, organic_carbon_percent=0.8,
            nitrogen_status="LOW", phosphorus_status="MEDIUM", potassium_status="HIGH",
            testing_lab_name="Coord Lab",
            issue_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
    )
    db_session.add(
        FarmerSoilHealthCard(
            farmer_profile_id=prof.id, plot_id=plot_other.id,
            ph_level=8.8, organic_carbon_percent=1.5,
            nitrogen_status="HIGH", phosphorus_status="HIGH", potassium_status="HIGH",
            testing_lab_name="Other Lab",
            issue_date=datetime(2026, 6, 1, tzinfo=timezone.utc),
        )
    )
    db_session.commit()

    res = SoilIngestor().resolve_soil_with_provenance(
        db_session,
        farmer_profile_id=prof.id,
        state="Kerala",
        district="Palakkad",
        allow_remote_soilgrids=False,
    )
    assert res["status"] == "AVAILABLE"
    assert res["source_classification"] == "FARMER_LABORATORY"
    assert res["source"] == "Coord Lab"
    assert res["geographic_coverage"]["plot_id"] == plot_coords.id
    assert res["ph_level"] == pytest.approx(6.0)


def test_soilgrids_blank_validation_status_cache_row_is_not_reused(db_session):
    """Blank/legacy validation_status rows are treated as unvalidated and are
    never served from cache."""
    lat, lon = 10.84, 76.71
    row = _soilgrids_row(db_session, lat, lon, ph=4.4, validation_status="")
    ingestor = SoilIngestor()
    assert ingestor.get_or_fetch_soilgrids(
        db_session, latitude=lat, longitude=lon, allow_remote=False
    ) is None
    res = ingestor.resolve_soil_with_provenance(
        db_session,
        state="Kerala",
        district="Palakkad",
        latitude=lat,
        longitude=lon,
        allow_remote_soilgrids=False,
    )
    assert res["status"] == "INSUFFICIENT_DATA"
    assert res["ph_level"] is None
    db_session.delete(row)
    db_session.commit()


def test_crop_endpoints_isolate_other_plots_shc_without_plot_id(db_session):
    """Both crop endpoints must not combine Plot A coordinates with Plot B's
    Soil Health Card when no plot_id is supplied."""
    coord_lat, coord_lon = 10.805, 76.725
    user, prof = _make_farmer(
        db_session, "+919870002022",
        latitude=None, longitude=None,
    )
    plot_coords = AgriculturalPlot(
        farmer_profile_id=prof.id, plot_name="Coord Plot", acreage=1.0,
        soil_type="LOAMY", water_source="CANAL",
        latitude=coord_lat, longitude=coord_lon,
    )
    plot_shc = AgriculturalPlot(
        farmer_profile_id=prof.id, plot_name="SHC Plot", acreage=1.0,
        soil_type="CLAY_LOAM", water_source="WELL",
    )
    db_session.add_all([plot_coords, plot_shc])
    db_session.flush()
    db_session.add(
        FarmerSoilHealthCard(
            farmer_profile_id=prof.id, plot_id=plot_shc.id,
            ph_level=4.9, organic_carbon_percent=0.4,
            nitrogen_status="LOW", phosphorus_status="LOW", potassium_status="LOW",
            testing_lab_name="CrossPlot Secret Lab",
            issue_date=datetime(2026, 5, 1, tzinfo=timezone.utc),
        )
    )
    db_session.commit()
    _soilgrids_row(db_session, coord_lat, coord_lon, ph=6.3)

    def _ov():
        yield db_session

    app.dependency_overrides[get_db] = _ov
    try:
        client = TestClient(app)
        tok = create_access_token(str(user.id))
        headers = {"Authorization": f"Bearer {tok}"}

        suit = client.get(
            "/api/v1/crops/suitability",
            headers=headers,
            params={"crop": "Paddy", "use_regional_soil_estimate": "true"},
        )
        assert suit.status_code == 200, suit.text
        sbody = suit.json()
        assert "CrossPlot Secret Lab" not in str(sbody)
        assert sbody["resolved_context"]["soil_ph"] == pytest.approx(6.3)

        yld = client.post(
            "/api/v1/crops/estimate-yield",
            headers=headers,
            json={"crop_name": "Paddy", "use_regional_soil_estimate": True, "area_ha": 1.0},
        )
        assert yld.status_code == 200, yld.text
        ybody = yld.json()
        assert "CrossPlot Secret Lab" not in yld.text
        prov = ybody.get("soil_provenance") or {}
        assert prov.get("source_classification") != "FARMER_LABORATORY"
    finally:
        app.dependency_overrides.clear()
