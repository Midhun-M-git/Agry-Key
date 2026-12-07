"""M8.1 Stage 1 Tests: Verified Geographic Master, Alias/Coordinate Resolution, and Migration."""

from pathlib import Path
from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import inspect

from app.core.database import SessionLocal
from app.models.geography import GeographicLocation
from app.services.geographic_master_service import (
    ensure_pilot_geographies_seeded,
    geographic_master_service,
)
from app.services.location_intelligence_service import resolve_location_agricultural_context


@pytest.fixture()
def db_session():
    db = SessionLocal()
    try:
        ensure_pilot_geographies_seeded(db)
        db.commit()
        yield db
    finally:
        db.rollback()
        db.query(GeographicLocation).delete(synchronize_session=False)
        db.commit()
        db.close()


def test_puthussery_pudussery_resolution_and_parent_chain(db_session):
    for variant in ("Puthussery", "Pudussery", "pudussery grama panchayat"):
        res = geographic_master_service.resolve_location(
            db_session, locality_name=variant, district="Palakkad", state="Kerala"
        )
        assert res.status == "RESOLVED"
        assert res.location is not None
        assert res.location.geo_id == "IN-KL-PKD-GP-221643"
        assert res.location.official_name == "Pudussery Grama Panchayat"
        assert res.location.official_admin_code == "LGD:221643"
        chain_ids = [n.geo_id for n in res.parent_chain]
        assert chain_ids == [
            "IN-KL-PKD-GP-221643",
            "IN-KL-PKD-BLK-6360",
            "IN-KL-PKD",
            "IN-KL",
        ]
        assert res.user_entered_location["locality_name"] == variant


def test_chittur_ambiguity_and_explicit_disambiguation(db_session):
    amb = geographic_master_service.resolve_location(
        db_session, locality_name="Chittur", district="Palakkad", state="Kerala"
    )
    assert amb.status == "AMBIGUOUS"
    assert amb.location is None
    candidate_ids = {c.geo_id for c in amb.candidates}
    assert candidate_ids == {"IN-KL-PKD-BLK-6049", "IN-KL-PKD-MUN-252178"}
    assert amb.user_entered_location["locality_name"] == "Chittur"

    blk = geographic_master_service.resolve_location(
        db_session, locality_name="Chittur", geo_type="BLOCK", district="Palakkad", state="Kerala"
    )
    assert blk.status == "RESOLVED"
    assert blk.location is not None
    assert blk.location.geo_id == "IN-KL-PKD-BLK-6049"

    mun = geographic_master_service.resolve_location(
        db_session, locality_name="Chittur-Thathamangalam", district="Palakkad", state="Kerala"
    )
    assert mun.status == "RESOLVED"
    assert mun.location is not None
    assert mun.location.geo_id == "IN-KL-PKD-MUN-252178"


def test_nallepilly_variants_and_no_cross_locality_contamination(db_session):
    for variant in ("Nallepilly", "Nalleppilly"):
        gp_res = geographic_master_service.resolve_location(
            db_session, locality_name=variant, district="Palakkad", state="Kerala"
        )
        assert gp_res.status == "RESOLVED"
        assert gp_res.location is not None
        assert gp_res.location.geo_id == "IN-KL-PKD-GP-221620"
        chain_ids = [n.geo_id for n in gp_res.parent_chain]
        assert "IN-KL-PKD-BLK-6049" in chain_ids  # Chittur Block
        assert "IN-KL-PKD-BLK-6360" not in chain_ids  # Never Malampuzha Block

    vil_res = geographic_master_service.resolve_location(
        db_session,
        locality_name="Nalleppilly",
        geo_type="VILLAGE",
        district="Palakkad",
        state="Kerala",
    )
    assert vil_res.status == "RESOLVED"
    assert vil_res.location is not None
    assert vil_res.location.geo_id == "IN-KL-PKD-VIL-627658"
    assert vil_res.location.parent_geo_id == "IN-KL-PKD-GP-221620"


def test_unknown_locality_fails_unresolved_and_preserves_input(db_session):
    res = geographic_master_service.resolve_location(
        db_session, locality_name="NonExistentPanchayatXYZ", district="Palakkad", state="Kerala"
    )
    assert res.status == "UNRESOLVED"
    assert res.location is None
    assert res.user_entered_location["locality_name"] == "NonExistentPanchayatXYZ"


def test_coordinate_resolution_only_with_verified_boundary(db_session):
    # Without verified boundary, coordinate-only lookup stays UNRESOLVED (never guesses)
    unverified = geographic_master_service.resolve_location(
        db_session, latitude=10.671, longitude=76.774, district="Palakkad", state="Kerala"
    )
    assert unverified.status == "UNRESOLVED"

    # Attach a verified polygon to Nallepilly GP and confirm point-in-polygon works
    row = db_session.query(GeographicLocation).filter_by(geo_id="IN-KL-PKD-GP-221620").first()
    row.boundary_verified = True
    row.boundary_source = "Test Verified LSGD Polygon"
    row.boundary_geojson = {
        "type": "Polygon",
        "coordinates": [
            [
                [76.75, 10.65],
                [76.80, 10.65],
                [76.80, 10.70],
                [76.75, 10.70],
                [76.75, 10.65],
            ]
        ],
    }
    db_session.commit()

    inside = geographic_master_service.resolve_location(
        db_session, latitude=10.671, longitude=76.774, district="Palakkad", state="Kerala"
    )
    assert inside.status == "RESOLVED"
    assert inside.match_method == "VERIFIED_BOUNDARY_PIP"
    assert inside.location is not None
    assert inside.location.geo_id == "IN-KL-PKD-GP-221620"

    outside = geographic_master_service.resolve_location(
        db_session, latitude=10.788, longitude=76.737, district="Palakkad", state="Kerala"
    )
    assert outside.status == "UNRESOLVED"


def test_backward_compatible_district_only_context(db_session):
    ctx = resolve_location_agricultural_context(
        db_session, district="Palakkad", state="Kerala", allow_remote_soil=False
    )
    assert ctx["location"]["district"] == "Palakkad"
    assert ctx["location"]["geo_resolution_status"] == "UNRESOLVED"

    nallepilly_ctx = resolve_location_agricultural_context(
        db_session,
        village="Nalleppilly",
        district="Palakkad",
        state="Kerala",
        allow_remote_soil=False,
    )
    assert nallepilly_ctx["location"]["geo_id"] == "IN-KL-PKD-GP-221620"
    assert nallepilly_ctx["location"]["block"] == "Chittur Block Panchayat"
    assert nallepilly_ctx["location"]["panchayat"] == "Nallepilly Grama Panchayat"


def test_alembic_upgrade_and_downgrade_e4f5a6b7c8d9(tmp_path, monkeypatch):
    from app.core.config import settings

    db_path = tmp_path / "mig_test.db"
    db_url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setattr(settings, "DATABASE_URL", db_url)

    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "e4f5a6b7c8d9")
    from sqlalchemy import create_engine

    eng = create_engine(db_url)
    assert "geographic_locations" in inspect(eng).get_table_names()

    command.downgrade(cfg, "d3e4f5a6b7c8")
    assert "geographic_locations" not in inspect(eng).get_table_names()

    command.upgrade(cfg, "e4f5a6b7c8d9")
    assert "geographic_locations" in inspect(eng).get_table_names()
    eng.dispose()
