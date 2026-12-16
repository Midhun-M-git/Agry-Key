"""Security regression tests for soil survey upload path confinement (Issue #130)."""

import shutil
from pathlib import Path
import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.regions import district_registry
from app.core.security import create_access_token
from app.main import app
from app.models.user import User, UserRole

client = TestClient(app)


def _create_admin():
    db = SessionLocal()
    admin = User(
        phone_number=f"+9197{uuid.uuid4().int % 10**8:08d}",
        full_name="Security Test Admin",
        role=UserRole.ADMIN,
        is_active=True,
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    token = create_access_token(admin.id)
    return db, admin, {"Authorization": f"Bearer {token}"}


_VALID_TALUK = [
    {"taluk": "TestTaluk", "predominant_soil_type": "Lateritic"}
]


@pytest.mark.parametrize(
    ("state", "district"),
    [
        ("../../outside", "palakkad"),
        ("kerala", "../../escaped"),
        ("kerala/nested", "palakkad"),
        ("kerala", "palakkad\\other"),
        ("..", "palakkad"),
        ("kerala", ".hidden"),
        ("   ", "palakkad"),
    ],
)
def test_soil_survey_upload_rejects_path_traversal(state: str, district: str):
    db, admin, headers = _create_admin()
    try:
        resp = client.post(
            "/api/v1/soil/survey-upload",
            headers=headers,
            json={"state": state, "district": district, "panchayaths_and_taluks": _VALID_TALUK},
        )
        assert resp.status_code == 400
    finally:
        db.delete(admin)
        db.commit()
        db.close()


def test_soil_survey_upload_allows_valid_region_slug_inside_regions_dir():
    db, admin, headers = _create_admin()
    district_name = f"TestSecDistrict {uuid.uuid4().hex[:6]}"
    slug = district_name.lower().replace(" ", "_")
    regions_base = Path(__file__).resolve().parent.parent / "app" / "core" / "regions"
    target_dir = (regions_base / "kerala" / slug).resolve()
    try:
        resp = client.post(
            "/api/v1/soil/survey-upload",
            headers=headers,
            json={"state": "Kerala", "district": district_name, "panchayaths_and_taluks": _VALID_TALUK},
        )
        assert resp.status_code == 200
        assert target_dir.is_relative_to(regions_base.resolve())
        assert (target_dir / "soil_survey.json").is_file()
    finally:
        district_registry._soil_surveys.pop(slug, None)
        if target_dir.exists() and target_dir.is_relative_to(regions_base.resolve()):
            shutil.rmtree(target_dir, ignore_errors=True)
        db.delete(admin)
        db.commit()
        db.close()
