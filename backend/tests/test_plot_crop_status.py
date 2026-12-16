from fastapi.testclient import TestClient
import pytest

from app.core.database import SessionLocal, get_db
from app.core.security import create_access_token
from app.main import app
from app.models.farm import AgriculturalPlot
from app.models.user import FarmerProfile, User, UserRole


@pytest.fixture()
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        for phone in ("+919876591001", "+919876591002"):
            u = db.query(User).filter(User.phone_number == phone).first()
            if u is not None:
                p = db.query(FarmerProfile).filter(FarmerProfile.user_id == u.id).first()
                if p is not None:
                    db.query(AgriculturalPlot).filter(AgriculturalPlot.farmer_profile_id == p.id).delete(
                        synchronize_session=False
                    )
                    db.delete(p)
                db.delete(u)
        db.commit()
        db.close()


def _create_farmer_with_plot(db, phone: str, *, district: str = "Thrissur", acreage: float = 0.34):
    user = User(phone_number=phone, full_name="Thrissur Farmer", role=UserRole.FARMER, is_active=True)
    db.add(user)
    db.flush()
    profile = FarmerProfile(
        user_id=user.id,
        state="Kerala",
        district=district,
        latitude=10.5276,
        longitude=76.2144,
    )
    db.add(profile)
    db.flush()
    plot = AgriculturalPlot(
        farmer_profile_id=profile.id,
        plot_name="Home Plot",
        acreage=acreage,
        area_ha=round(acreage * 0.40468564224, 6),
        soil_type="LATERITE",
        water_source="Open Well",
        latitude=10.5276,
        longitude=76.2144,
        farmer_confirmed=True,
    )
    db.add(plot)
    db.commit()
    db.refresh(user)
    db.refresh(profile)
    db.refresh(plot)
    return user, profile, plot


def test_patch_plot_crop_status_validation_ownership_and_persistence(db_session):
    owner, _, owner_plot = _create_farmer_with_plot(db_session, "+919876591001")
    other, _, _ = _create_farmer_with_plot(db_session, "+919876591002")

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        owner_tok = create_access_token(subject=str(owner.id))
        other_tok = create_access_token(subject=str(other.id))

        # Initial plot leaves crop_sowed unanswered (None)
        farm_res = client.get("/api/v1/onboarding/farm", headers={"Authorization": f"Bearer {owner_tok}"})
        assert farm_res.status_code == 200
        assert farm_res.json()["plots"][0]["crop_sowed"] is None
        assert farm_res.json()["plots"][0]["current_crop"] is None

        # Setting crop_sowed=True without a crop is rejected (422)
        bad_res = client.patch(
            f"/api/v1/onboarding/plots/{owner_plot.id}/crop-status",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"crop_sowed": True, "current_crop": "  "},
        )
        assert bad_res.status_code == 422

        # Other farmer cannot read or modify owner's plot
        foreign_res = client.patch(
            f"/api/v1/onboarding/plots/{owner_plot.id}/crop-status",
            headers={"Authorization": f"Bearer {other_tok}"},
            json={"crop_sowed": True, "current_crop": "Paddy"},
        )
        assert foreign_res.status_code == 404

        # Setting crop_sowed=True persists canonical crop ID and timestamp
        sowed_res = client.patch(
            f"/api/v1/onboarding/plots/{owner_plot.id}/crop-status",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"crop_sowed": True, "current_crop": "Paddy"},
        )
        assert sowed_res.status_code == 200, sowed_res.text
        sowed_body = sowed_res.json()
        assert sowed_body["crop_sowed"] is True
        assert sowed_body["current_crop"] == "paddy"
        assert sowed_body["crops_currently_grown"] == ["paddy"]
        assert sowed_body["sowed_at"] is not None

        # Switching to crop_sowed=False (Planning) clears current_crop
        plan_res = client.patch(
            f"/api/v1/onboarding/plots/{owner_plot.id}/crop-status",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"crop_sowed": False},
        )
        assert plan_res.status_code == 200, plan_res.text
        plan_body = plan_res.json()
        assert plan_body["crop_sowed"] is False
        assert plan_body["current_crop"] is None
        assert plan_body["crops_currently_grown"] == []
        assert plan_body["sowed_at"] is None
    finally:
        app.dependency_overrides.pop(get_db)


def test_selected_plot_does_not_bypass_missing_evidence(db_session, monkeypatch):
    user, _, plot = _create_farmer_with_plot(db_session, "+919876591001")
    plot.crop_sowed = True
    plot.current_crop = "paddy"
    db_session.commit()

    async def missing_weather(*args, **kwargs):
        return {"missing": ["weather"], "eligible": [], "fuel": None}

    monkeypatch.setattr("app.routers.decision.collect_telemetry", missing_weather)
    response = TestClient(app).post(
        "/api/v1/decision/auto-recommend",
        headers={"Authorization": f"Bearer {create_access_token(subject=str(user.id))}"},
        json={"plot_id": plot.id},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["active_plot_id"] == plot.id
    assert body["active_plot_name"] == plot.plot_name
    assert body["active_plot_crop_sowed"] is True
    assert body["active_plot_current_crop"] == "paddy"
    assert "weather" in body["data_collection_status"]["missing_evidence"]
    assert body["recommended_alternatives"] == []
    assert body["decision_plan"] is None
    assert body["original_crop_net_profit_inr"] is None


def test_learning_prediction_matches_migration_float():
    from sqlalchemy import Float
    from app.models.learning import LearningObservation

    assert type(LearningObservation.__table__.c.prediction_before.type) is Float
