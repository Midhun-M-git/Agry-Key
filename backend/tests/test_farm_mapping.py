"""Comprehensive unit, geodesic, API ownership, M8.1 geo, and migration tests for Farm Mapping."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Tuple

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from geographiclib.geodesic import Geodesic
import pytest
from sqlalchemy import create_engine, text

from app.core.database import get_db
from app.main import app
from app.models.activity import CropRecord
from app.models.farm import AgriculturalPlot
from app.models.geography import GeographicLocation
from app.models.soil import FarmerSoilHealthCard
from app.models.user import FarmerProfile, User, UserRole
from app.routers.auth import get_current_user
from app.services.geographic_master_service import ensure_pilot_geographies_seeded
from app.services.geospatial_service import (
    CALCULATION_VERSION,
    PolygonValidationError,
    measure_geojson_polygon,
    measure_polygon_vertices,
)


def _offset_lat_lon(lat: float, lon: float, north_m: float, east_m: float) -> Tuple[float, float]:
    """Build exact WGS84 test coordinates displaced by exact metres north and east."""
    step_n = Geodesic.WGS84.Direct(lat, lon, 0.0, north_m)
    step_ne = Geodesic.WGS84.Direct(step_n["lat2"], step_n["lon2"], 90.0, east_m)
    return step_ne["lat2"], step_ne["lon2"]


def _palakkad_rect(width_m: float, height_m: float) -> List[Tuple[float, float]]:
    base_lat, base_lon = 10.7867, 76.6547
    p0 = (base_lat, base_lon)
    p1 = _offset_lat_lon(base_lat, base_lon, 0.0, width_m)
    p2 = _offset_lat_lon(base_lat, base_lon, height_m, width_m)
    p3 = _offset_lat_lon(base_lat, base_lon, height_m, 0.0)
    return [p0, p1, p2, p3]


# ---------------------------------------------------------------------------
# 1. Geodesic Calculation & Polygon Validation Tests (Real WGS84, no mocks)
# ---------------------------------------------------------------------------


def test_known_geodesic_1_hectare_square_palakkad():
    # 100m x 100m exact WGS84 plot -> 10,000 m2 = 1.0000 ha = 2.4711 acres = 247.11 cents
    vertices = _palakkad_rect(100.0, 100.0)
    res = measure_polygon_vertices(vertices)

    assert res.calculation_version == CALCULATION_VERSION
    assert res.vertex_count == 4
    assert res.area_sq_m == pytest.approx(10000.0, abs=1.0)
    assert res.area_ha == pytest.approx(1.0, abs=0.0002)
    assert res.area_acres == pytest.approx(2.4711, abs=0.0005)
    assert res.area_cents == pytest.approx(247.11, abs=0.05)
    assert res.perimeter_m == pytest.approx(400.0, abs=0.2)
    assert res.boundary_geojson["type"] == "Polygon"
    ring = res.boundary_geojson["coordinates"][0]
    assert len(ring) == 5
    assert ring[0] == ring[-1]
    # GeoJSON must preserve [longitude, latitude] ordering
    assert ring[0][0] == pytest.approx(76.6547, abs=1e-6)
    assert ring[0][1] == pytest.approx(10.7867, abs=1e-6)


def test_irregular_l_shaped_paddy_polygon_geodesic_area():
    # 200m x 200m square minus 100m x 100m corner cutout = 30,000 m2 = 3.0 ha, perimeter 800m
    lat0, lon0 = 10.7650, 76.7100
    pts = [
        _offset_lat_lon(lat0, lon0, 0.0, 0.0),
        _offset_lat_lon(lat0, lon0, 0.0, 200.0),
        _offset_lat_lon(lat0, lon0, 100.0, 200.0),
        _offset_lat_lon(lat0, lon0, 100.0, 100.0),
        _offset_lat_lon(lat0, lon0, 200.0, 100.0),
        _offset_lat_lon(lat0, lon0, 200.0, 0.0),
    ]
    res = measure_polygon_vertices(pts)

    assert res.vertex_count == 6
    assert res.area_sq_m == pytest.approx(30000.0, abs=3.0)
    assert res.area_ha == pytest.approx(3.0, abs=0.0005)
    assert res.area_acres == pytest.approx(7.4132, abs=0.001)
    assert res.area_cents == pytest.approx(741.32, abs=0.1)
    assert res.perimeter_m == pytest.approx(800.0, abs=0.5)


def test_polygon_validation_rejects_invalid_and_self_intersecting_geometries():
    # Fewer than 3 vertices
    with pytest.raises(PolygonValidationError, match="At least 3"):
        measure_polygon_vertices([(10.78, 76.65), (10.79, 76.66)])

    # Duplicate consecutive vertices
    with pytest.raises(PolygonValidationError, match="Duplicate consecutive"):
        measure_polygon_vertices([(10.78, 76.65), (10.78, 76.65), (10.79, 76.66), (10.79, 76.65)])

    # Self-intersecting bowtie polygon
    with pytest.raises(PolygonValidationError, match="self-intersecting"):
        measure_polygon_vertices([
            (10.7800, 76.6500),
            (10.7810, 76.6510),
            (10.7810, 76.6500),
            (10.7800, 76.6510),
        ])

    # Uninitialized (0, 0) coordinate
    with pytest.raises(PolygonValidationError, match=r"\(0, 0\)"):
        measure_polygon_vertices([(0.0, 0.0), (10.781, 76.650), (10.780, 76.651)])

    # Out-of-range coordinate & NaN
    with pytest.raises(PolygonValidationError, match="out of valid WGS84"):
        measure_polygon_vertices([(95.0, 76.65), (10.781, 76.650), (10.780, 76.651)])
    with pytest.raises(PolygonValidationError, match="NaN or infinite"):
        measure_polygon_vertices([(float("nan"), 76.65), (10.781, 76.650), (10.780, 76.651)])

    # Unclosed GeoJSON ring
    with pytest.raises(PolygonValidationError, match="not closed"):
        measure_geojson_polygon({
            "type": "Polygon",
            "coordinates": [[[76.650, 10.780], [76.651, 10.780], [76.651, 10.781], [76.650, 10.782]]],
        })

    # Degenerate collinear zero-area polygon
    with pytest.raises(PolygonValidationError, match="too small or degenerate"):
        measure_polygon_vertices([(10.7800, 76.6500), (10.7805, 76.6505), (10.7803, 76.6503)])

    # Implausible oversized boundary (> 10,000 ha)
    with pytest.raises(PolygonValidationError, match="10,000 hectares"):
        measure_polygon_vertices([(10.0, 76.0), (10.0, 76.3), (10.3, 76.3), (10.3, 76.0)])


# ---------------------------------------------------------------------------
# 2. Authenticated Plot-Boundary API, Ownership, Decision & M8.1 Integration
# ---------------------------------------------------------------------------


def _seed_two_farmers(db) -> Tuple[User, FarmerProfile, User, FarmerProfile]:
    ensure_pilot_geographies_seeded(db)
    u1 = User(phone_number="+919900001001", full_name="Farmer One", role=UserRole.FARMER)
    u2 = User(phone_number="+919900001002", full_name="Farmer Two", role=UserRole.FARMER)
    db.add_all([u1, u2])
    db.flush()

    p1 = FarmerProfile(
        user_id=u1.id,
        state="Kerala",
        district="Palakkad",
        sub_district="Malampuzha",
        village="Pudussery",
    )
    p2 = FarmerProfile(
        user_id=u2.id,
        state="Kerala",
        district="Palakkad",
        sub_district="Chittur",
        village="Nallepilly",
    )
    db.add_all([p1, p2])
    db.flush()
    db.commit()
    return u1, p1, u2, p2


def test_plot_boundary_api_crud_ownership_history_and_decision_integration():
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        # Clean only test-created phones if re-run
        for phone in ("+919900001001", "+919900001002"):
            old_u = db.query(User).filter(User.phone_number == phone).first()
            if old_u and old_u.profile:
                for pl in list(old_u.profile.plots):
                    db.query(CropRecord).filter(CropRecord.plot_id == pl.id).delete()
                    db.query(FarmerSoilHealthCard).filter(FarmerSoilHealthCard.plot_id == pl.id).update({"plot_id": None})
                db.delete(old_u)
                db.commit()

        u1, p1, u2, _p2 = _seed_two_farmers(db)
        active_user = {"user": u1}

        app.dependency_overrides[get_current_user] = lambda: active_user["user"]
        app.dependency_overrides[get_db] = lambda: db
        client = TestClient(app)

        rect_vertices = [
            {"latitude": lat, "longitude": lon}
            for lat, lon in _palakkad_rect(100.0, 100.0)
        ]

        # 1. Validate endpoint returns geodesic measurements & rejects self-intersection
        val_resp = client.post(
            "/api/v1/onboarding/plots/validate",
            json={"vertices": rect_vertices, "measurement_method": "MANUAL_MAP"},
        )
        assert val_resp.status_code == 200
        val_data = val_resp.json()
        assert val_data["area_ha"] == pytest.approx(1.0, abs=0.001)
        assert val_data["area_cents"] == pytest.approx(247.11, abs=0.1)

        bad_resp = client.post(
            "/api/v1/onboarding/plots/validate",
            json={
                "vertices": [
                    {"latitude": 10.780, "longitude": 76.650},
                    {"latitude": 10.781, "longitude": 76.651},
                    {"latitude": 10.781, "longitude": 76.650},
                    {"latitude": 10.780, "longitude": 76.651},
                ],
                "measurement_method": "MANUAL_MAP",
            },
        )
        assert bad_resp.status_code == 422

        # 2. Save Plot 1 via MANUAL_MAP (confirmed) and retry idempotently
        save_resp = client.post(
            "/api/v1/onboarding/plots/mapped",
            json={
                "plot_name": "East Paddy Block",
                "soil_type": "ALLUVIAL",
                "water_source": "Canal",
                "vertices": rect_vertices,
                "measurement_method": "MANUAL_MAP",
                "farmer_confirmed": True,
            },
        )
        assert save_resp.status_code == 200
        plot1 = save_resp.json()
        assert plot1["area_ha"] == pytest.approx(1.0, abs=0.001)
        assert plot1["acreage"] == pytest.approx(2.4711, abs=0.001)
        assert plot1["measurement_method"] == "MANUAL_MAP"
        assert plot1["measurement_source"] == "MAP_MARKED"
        assert plot1["farmer_confirmed"] is True
        assert plot1["official_survey_verified"] is False
        assert plot1["geo_id"] == "IN-KL-PKD-GP-221643"
        # Farmer plot mapping must NOT mark GeographicLocation boundary_verified=True
        pudussery = db.query(GeographicLocation).filter(GeographicLocation.geo_id == "IN-KL-PKD-GP-221643").first()
        assert pudussery is not None
        assert pudussery.boundary_verified is False

        # Retry same mapped plot -> updates in place, no duplicate created
        retry_resp = client.post(
            "/api/v1/onboarding/plots/mapped",
            json={
                "plot_name": "East Paddy Block",
                "soil_type": "ALLUVIAL",
                "water_source": "Canal",
                "vertices": rect_vertices,
                "measurement_method": "MANUAL_MAP",
                "farmer_confirmed": True,
            },
        )
        assert retry_resp.status_code == 200
        assert retry_resp.json()["id"] == plot1["id"]

        # Attach historical CropRecord & SHC to plot1 to prove boundary edits preserve history
        crop_rec = CropRecord(
            plot_id=plot1["id"],
            crop_name="Paddy",
            season="Kharif",
            quantity_produced=22.0,
            input_cost_total=35000.0,
        )
        shc = FarmerSoilHealthCard(
            farmer_profile_id=p1.id,
            plot_id=plot1["id"],
            ph_level=6.1,
            testing_lab_name="Pattambi STL",
        )
        db.add_all([crop_rec, shc])
        db.commit()

        # 3. Save Plot 2 via GPS_WALK (initially UNCONFIRMED draft -> should NOT inflate farm area)
        gps_vertices = [
            {"latitude": lat, "longitude": lon}
            for lat, lon in _palakkad_rect(50.0, 50.0)
        ]
        # First create Plot 2 via traditional onboarding with manual 0.50 acres
        onb_resp = client.post(
            "/api/v1/onboarding/farm",
            json={
                "state": "Kerala",
                "district": "Palakkad",
                "plots": [
                    {
                        "plot_name": "East Paddy Block",
                        "acreage": plot1["acreage"],
                        "soil_type": "ALLUVIAL",
                        "water_source": "Canal",
                        "boundary_geojson": plot1["boundary_geojson"],
                        "measurement_method": "MANUAL_MAP",
                        "farmer_confirmed": True,
                    },
                    {
                        "plot_name": "Coconut Slope",
                        "acreage": 0.50,
                        "soil_type": "LATERITE",
                        "water_source": "Rainfed",
                    },
                ],
            },
        )
        assert onb_resp.status_code == 200
        farm_data = client.get("/api/v1/onboarding/farm").json()
        assert len(farm_data["plots"]) == 2
        plot2 = next(p for p in farm_data["plots"] if p["plot_name"] == "Coconut Slope")

        # Update Plot 2 with UNCONFIRMED GPS_WALK boundary -> manual acreage (0.50) remains until confirmed
        unconf_resp = client.put(
            f"/api/v1/onboarding/plots/{plot2['id']}/boundary",
            json={
                "vertices": gps_vertices,
                "measurement_method": "GPS_WALK",
                "gps_accuracy_metadata": {
                    "mean_accuracy_m": 4.2,
                    "max_accuracy_m": 7.5,
                    "recorded_point_count": 12,
                    "filtered_point_count": 4,
                },
                "farmer_confirmed": False,
            },
        )
        assert unconf_resp.status_code == 200
        unconf_data = unconf_resp.json()
        assert unconf_data["farmer_confirmed"] is False
        assert unconf_data["acreage"] == pytest.approx(0.50, abs=1e-4)
        assert unconf_data["area_sq_m"] == pytest.approx(2500.0, abs=1.0)
        assert unconf_data["measurement_method"] == "GPS_WALK"
        assert unconf_data["measurement_source"] == "GPS_RECORDED"

        # Confirm Plot 2 boundary -> acreage updates to 0.6178 acres (0.25 ha)
        conf_resp = client.put(
            f"/api/v1/onboarding/plots/{plot2['id']}/boundary",
            json={
                "vertices": gps_vertices,
                "measurement_method": "GPS_WALK",
                "farmer_confirmed": True,
            },
        )
        assert conf_resp.status_code == 200
        assert conf_resp.json()["farmer_confirmed"] is True
        assert conf_resp.json()["area_ha"] == pytest.approx(0.25, abs=0.001)
        assert conf_resp.json()["acreage"] == pytest.approx(0.6178, abs=0.001)

        # Recalculate Plot 1 and verify historical CropRecord & SHC remained intact
        recalc_resp = client.post(f"/api/v1/onboarding/plots/{plot1['id']}/recalculate", json={"persist": True})
        assert recalc_resp.status_code == 200
        assert db.query(CropRecord).filter(CropRecord.plot_id == plot1["id"]).count() == 1
        assert db.query(FarmerSoilHealthCard).filter(FarmerSoilHealthCard.plot_id == plot1["id"]).count() == 1

        # 4. Cross-farmer ownership denial (Farmer 2 cannot read/modify/recalculate Farmer 1's plot)
        active_user["user"] = u2
        assert client.get(f"/api/v1/onboarding/plots/{plot1['id']}/boundary").status_code == 404
        assert (
            client.put(
                f"/api/v1/onboarding/plots/{plot1['id']}/boundary",
                json={"vertices": rect_vertices, "measurement_method": "MANUAL_MAP", "farmer_confirmed": True},
            ).status_code
            == 404
        )
        assert client.post(f"/api/v1/onboarding/plots/{plot1['id']}/recalculate", json={"persist": True}).status_code == 404

        # 5. Decision orchestration uses sum of Farmer 1's confirmed plots (~1.25 ha) with geodesic provenance
        active_user["user"] = u1
        plan_resp = client.post(
            "/api/v1/decision/plan",
            json={
                "state": "Kerala",
                "district": "Palakkad",
                "farm_area": 10.0,  # overridden by authoritative confirmed mapped plots
                "area_unit": "acres",
                "season": "KHARIF",
                "crops": ["paddy", "banana"],
                "climate": {
                    "seasonal_climate_normal": {
                        "rainfall_mm": 1600.0,
                        "temperature_c": 27.5,
                        "humidity_pct": 78.0,
                    }
                },
            },
        )
        assert plan_resp.status_code == 200
        plan_json = plan_resp.json()
        assert plan_json["farm_context"]["farm_area_ha"] == pytest.approx(1.25, abs=0.005)
        assert plan_json["farm_context"]["geo_id"] == "IN-KL-PKD-GP-221643"
        prov_area = plan_json["input_provenance"]["total_available_ha"]
        assert prov_area["conversion_method"] == "geodesic_wgs84"
        assert "MANUAL_MAP" in prov_area["notes"]
        assert "GPS_WALK" in prov_area["notes"]
    finally:
        app.dependency_overrides.clear()
        try:
            db.rollback()
            for phone in ("+919900001001", "+919900001002"):
                old_u = db.query(User).filter(User.phone_number == phone).first()
                if old_u and old_u.profile:
                    for pl in list(old_u.profile.plots):
                        db.query(CropRecord).filter(CropRecord.plot_id == pl.id).delete()
                        db.query(FarmerSoilHealthCard).filter(FarmerSoilHealthCard.plot_id == pl.id).update({"plot_id": None})
                    db.delete(old_u)
            db.commit()
        finally:
            db.close()


def test_alembic_migration_f5a6b7c8d9e0_preserves_existing_plots(tmp_path: Path):
    db_file = tmp_path / "m82_migration_test.db"
    db_url = f"sqlite:///{db_file}"
    backend_dir = Path(__file__).resolve().parents[1]

    cfg = AlembicConfig(str(backend_dir / "alembic.ini"))
    old_env = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = db_url
    try:
        cfg.set_main_option("sqlalchemy.url", db_url)
        alembic_command.upgrade(cfg, "e4f5a6b7c8d9")

        eng = create_engine(db_url, connect_args={"check_same_thread": False})
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (phone_number, role, is_active, preferred_language, created_at) "
                    "VALUES ('+919911223344', 'FARMER', 1, 'ml', CURRENT_TIMESTAMP)"
                )
            )
            uid = conn.execute(text("SELECT id FROM users WHERE phone_number = '+919911223344'")).scalar()
            conn.execute(
                text(
                    "INSERT INTO farmer_profiles (user_id, state, district, voice_preference) "
                    "VALUES (:uid, 'Kerala', 'Palakkad', 1)"
                ),
                {"uid": uid},
            )
            pid = conn.execute(text("SELECT id FROM farmer_profiles WHERE user_id = :uid"), {"uid": uid}).scalar()
            conn.execute(
                text(
                    "INSERT INTO agricultural_plots (farmer_profile_id, plot_name, acreage, soil_type, water_source) "
                    "VALUES (:pid, 'Legacy Manual Plot', 1.75, 'ALLUVIAL', 'Canal')"
                ),
                {"pid": pid},
            )
        eng.dispose()

        alembic_command.upgrade(cfg, "f5a6b7c8d9e0")

        eng2 = create_engine(db_url, connect_args={"check_same_thread": False})
        with eng2.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT plot_name, acreage, farmer_confirmed, official_survey_verified, boundary_geojson "
                    "FROM agricultural_plots WHERE plot_name = 'Legacy Manual Plot'"
                )
            ).fetchone()
            assert row is not None
            assert row[0] == "Legacy Manual Plot"
            assert row[1] == pytest.approx(1.75)
            assert bool(row[2]) is False
            assert bool(row[3]) is False
            assert row[4] is None
        eng2.dispose()
    finally:
        if old_env is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old_env
