"""Hermetic tests for the versioned offline Edge Knowledge Pack."""

from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.intelligence.knowledge_pack import (
    build_knowledge_pack,
    build_pack_manifest,
    compute_pack_sha256,
)
from app.main import app
from app.models.economics import MarketPriceTrend
from app.models.scheme import Scheme


def test_knowledge_pack_is_honest_when_empty_and_hash_is_deterministic():
    db = SessionLocal()
    try:
        fixed_ts = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
        p1 = build_knowledge_pack(db, "NowhereState", generated_at=fixed_ts)
        p2 = build_knowledge_pack(db, "NowhereState", generated_at=fixed_ts)

        assert p1["data_quality"] == "EMPTY_REFERENCE"
        assert p1["content"]["district_price_priors"] == []
        assert p1["content"]["schemes_summary"] == []
        assert p1["content"]["crop_profiles"] == []
        assert p1["sha256"] == compute_pack_sha256(p1)
        assert p1["sha256"] == p2["sha256"]
        assert p1["pack_version"] == p2["pack_version"]

        manifest = build_pack_manifest(p1)
        assert manifest["sha256"] == p1["sha256"]
        assert manifest["price_priors_count"] == 0
        assert manifest["schemes_count"] == 0
    finally:
        db.close()


def test_knowledge_pack_without_override_is_stable_between_manifest_and_body_builds():
    db = SessionLocal()
    try:
        manifest_build = build_knowledge_pack(db, "NowhereState")
        body_build = build_knowledge_pack(db, "NowhereState")
        assert manifest_build["generated_at"] == body_build["generated_at"]
        assert manifest_build["pack_version"] == body_build["pack_version"]
        assert manifest_build["sha256"] == body_build["sha256"]
    finally:
        db.close()


def test_knowledge_pack_includes_only_verified_data_and_marks_prices_offline():
    db = SessionLocal()
    suffix = str(datetime.now(timezone.utc).timestamp()).replace(".", "")
    state_name = f"TestState{suffix}"
    try:
        db.add(
            MarketPriceTrend(
                commodity_name="Banana",
                sector="CROP",
                state=state_name,
                district="Palakkad",
                mandi_name="Palakkad Market",
                modal_price=Decimal("3200.00"),
                min_price=Decimal("3000.00"),
                max_price=Decimal("3400.00"),
                price_unit="quintal",
                official_source="Agmarknet Live API",
                observation_date=date(2026, 12, 22),
                data_quality="LIVE",
                validation_status="VALID",
                is_live=True,
                dedupe_key=f"kp-valid-{suffix}",
            )
        )
        db.add(
            Scheme(
                code=f"KP_VERIFIED_{suffix}",
                name="Verified Subsidy",
                level="STATE",
                state=state_name,
                category="SUBSIDY",
                sector="CROP",
                description="Official verified support",
                benefits=[],
                eligibility=[],
                application_process=[],
                documents=[],
                verification_status="verified",
                is_active=True,
            )
        )
        db.add(
            Scheme(
                code=f"KP_UNVERIFIED_{suffix}",
                name="Unverified Rumor",
                level="STATE",
                state=state_name,
                category="SUBSIDY",
                sector="CROP",
                description="Should be excluded",
                benefits=[],
                eligibility=[],
                application_process=[],
                documents=[],
                verification_status="unverified",
                is_active=True,
            )
        )
        db.commit()

        pack = build_knowledge_pack(db, state_name)
        assert pack["data_quality"] == "VERIFIED_REFERENCE"
        assert len(pack["content"]["district_price_priors"]) == 1
        assert pack["content"]["district_price_priors"][0]["is_live"] is False
        assert pack["content"]["district_price_priors"][0]["modal_price"] == 3200.0
        assert pack["content"]["crop_profiles"] == []
        scheme_codes = [s["code"] for s in pack["content"]["schemes_summary"]]
        assert f"KP_VERIFIED_{suffix}" in scheme_codes
        assert f"KP_UNVERIFIED_{suffix}" not in scheme_codes

        client = TestClient(app)
        m_resp = client.get(f"/api/v1/knowledge-pack/{state_name}/manifest")
        assert m_resp.status_code == 200
        assert m_resp.json()["sha256"] == pack["sha256"]
        assert m_resp.headers["ETag"] == f'"{pack["sha256"]}"'

        p_resp = client.get(f"/api/v1/knowledge-pack/{state_name}")
        assert p_resp.status_code == 200
        assert p_resp.headers["X-AgryKey-Pack-SHA256"] == pack["sha256"]
        assert p_resp.json()["sha256"] == pack["sha256"]
    finally:
        db.rollback()
        db.query(MarketPriceTrend).filter(
            MarketPriceTrend.dedupe_key == f"kp-valid-{suffix}"
        ).delete(synchronize_session=False)
        db.query(Scheme).filter(
            Scheme.code.in_([f"KP_VERIFIED_{suffix}", f"KP_UNVERIFIED_{suffix}"])
        ).delete(synchronize_session=False)
        db.commit()
        db.close()


def test_kerala_pack_contains_only_cited_reference_crop_profiles():
    db = SessionLocal()
    try:
        pack = build_knowledge_pack(
            db, "Kerala", generated_at=datetime(2026, 12, 23, tzinfo=timezone.utc)
        )
        crops = pack["content"]["crop_profiles"]
        assert crops
        banana = next(crop for crop in crops if crop["crop_key"] == "banana")
        assert banana["name_en"] == "Banana"
        assert banana["season_window"]
        assert banana["source_id"]
        assert all(crop.get("name_ml") is None for crop in crops)
        assert pack["sha256"] == compute_pack_sha256(pack)
    finally:
        db.close()
