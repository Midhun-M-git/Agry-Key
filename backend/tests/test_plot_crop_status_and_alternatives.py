"""Tests for per-plot crop_sowed branching and zero-fake-data alternate crop suggestions."""

from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest

from app.core.database import SessionLocal, get_db
from app.core.security import create_access_token
from app.intelligence.constants import DataQuality, ValidationStatus
from app.main import app
from app.models.climate import WeatherObservation
from app.models.economics import CultivationCostRecord, MarketPriceTrend
from app.models.farm import AgriculturalPlot
from app.models.soil import FarmerSoilHealthCard
from app.models.user import FarmerProfile, User, UserRole


@pytest.fixture()
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        for key in ("wx_thr_real_1",):
            db.query(WeatherObservation).filter(WeatherObservation.dedupe_key == key).delete(synchronize_session=False)
        for key in ("mkt_thr_real_paddy", "mkt_thr_real_banana", "mkt_thr_fake_demo"):
            db.query(MarketPriceTrend).filter(MarketPriceTrend.dedupe_key == key).delete(synchronize_session=False)
        for key in ("cost_thr_real_paddy", "cost_thr_real_banana"):
            db.query(CultivationCostRecord).filter(CultivationCostRecord.dedupe_key == key).delete(synchronize_session=False)
        for phone in ("+919876591001", "+919876591002"):
            u = db.query(User).filter(User.phone_number == phone).first()
            if u is not None:
                p = db.query(FarmerProfile).filter(FarmerProfile.user_id == u.id).first()
                if p is not None:
                    db.query(FarmerSoilHealthCard).filter(FarmerSoilHealthCard.farmer_profile_id == p.id).delete(
                        synchronize_session=False
                    )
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
    finally:
        app.dependency_overrides.clear()


def test_auto_recommend_uses_verified_cached_evidence_without_fabricating_profit(db_session):
    user, profile, plot = _create_farmer_with_plot(db_session, "+919876591001", district="Thrissur", acreage=0.34)
    now = datetime.now(timezone.utc)
    obs_day = (now - timedelta(days=3)).date()

    # Add plot SHC + historical weather + dated real mandi/cost records (no live today OMC fuel or ML model needed)
    db_session.add(
        FarmerSoilHealthCard(
            farmer_profile_id=profile.id,
            plot_id=plot.id,
            ph_level=5.8,
            organic_carbon_percent=1.1,
            testing_lab_name="Thrissur Soil Testing Lab",
            issue_date=now,
        )
    )
    db_session.add(
        WeatherObservation(
            state="Kerala",
            district="Thrissur",
            latitude=10.5276,
            longitude=76.2144,
            observation_date=obs_day,
            observation_type="HISTORICAL_DAILY",
            temp_mean_c=28.5,
            rainfall_mm=5.0,
            relative_humidity_pct=72.0,
            source_name="open_meteo_archive",
            data_quality=DataQuality.HISTORICAL.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="wx_thr_real_1",
            fetched_at=now,
        )
    )
    # Include a synthetic demo row that MUST be ignored by *market_evidence()
    db_session.add(
        MarketPriceTrend(
            state="Kerala",
            district="Thrissur",
            sector="CROP",
            mandi_name="Fake Demo Mandi",
            commodity_name="Ginger (Green)",
            observation_date=obs_day,
            modal_price=99999.0,
            min_price=99999.0,
            max_price=99999.0,
            price_unit="quintal",
            official_source="Demo Seed Synthetic",
            source_id="demo_seed",
            data_quality=DataQuality.LIVE.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="mkt_thr_fake_demo",
            fetched_at=now,
        )
    )
    db_session.add_all([
        MarketPriceTrend(
            state="Kerala",
            district="Thrissur",
            sector="CROP",
            mandi_name="Thrissur APMC",
            commodity_name="Paddy (Dhan) Common",
            observation_date=obs_day,
            modal_price=2850.0,
            min_price=2650.0,
            max_price=3000.0,
            price_unit="quintal",
            official_source="AGMARKNET",
            source_id="data_gov_in_agmarknet",
            data_quality=DataQuality.HISTORICAL.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="mkt_thr_real_paddy",
            fetched_at=now,
        ),
        MarketPriceTrend(
            state="Kerala",
            district="Thrissur",
            sector="CROP",
            mandi_name="Wadakkanchery APMC",
            commodity_name="Banana",
            observation_date=obs_day,
            modal_price=4200.0,
            min_price=3900.0,
            max_price=4500.0,
            price_unit="quintal",
            official_source="AGMARKNET",
            source_id="data_gov_in_agmarknet",
            data_quality=DataQuality.HISTORICAL.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="mkt_thr_real_banana",
            fetched_at=now,
        ),
        CultivationCostRecord(
            crop="Paddy (Dhan) Common",
            cost_category="human_labour",
            amount=42000.0,
            unit="INR/hectare",
            state="Kerala",
            district="Thrissur",
            season="RABI",
            effective_date=date(2026, 11, 15),
            source="KAU Package of Practices",
            data_quality=DataQuality.HISTORICAL.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="cost_thr_real_paddy",
            fetched_at=now,
        ),
        CultivationCostRecord(
            crop="Banana",
            cost_category="human_labour",
            amount=160000.0,
            unit="INR/hectare",
            state="Kerala",
            district="Thrissur",
            season="RABI",
            effective_date=date(2026, 11, 15),
            source="KAU Package of Practices",
            data_quality=DataQuality.HISTORICAL.value,
            validation_status=ValidationStatus.VALID.value,
            dedupe_key="cost_thr_real_banana",
            fetched_at=now,
        ),
    ])
    db_session.commit()

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        tok = create_access_token(subject=str(user.id))
        res = client.post(
            "/api/v1/decision/auto-recommend",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "plot_id": plot.id,
                "district": "Thrissur",
                "state": "Kerala",
                "farm_area": 0.34,
                "area_unit": "acres",
                "irrigation_available": True,
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["active_plot_id"] == plot.id
        assert body["active_plot_name"] == "Home Plot"
        assert body["active_plot_crop_sowed"] is None
        alts = body["recommended_alternatives"]
        assert len(alts) >= 2
        by_id = {item["crop_id"]: item for item in alts}
        assert "paddy" in by_id
        assert "banana" in by_id
        assert by_id["paddy"]["recommendation_tier"] == "EVIDENCE_BACKED_ESTIMATE"
        assert by_id["paddy"]["forecast_verified"] is False
        assert by_id["paddy"]["price_source_type"] == "CACHED_MANDI"
        assert by_id["paddy"]["price_observation_date"] == obs_day.isoformat()
        assert by_id["paddy"]["expected_net_profit_inr"] is not None
        # Ginger had only a demo_seed row -> must remain UNAVAILABLE with None net profit (no fake money!)
        if "ginger" in by_id:
            assert by_id["ginger"]["price_source_type"] == "UNAVAILABLE"
            assert by_id["ginger"]["expected_net_profit_inr"] is None
    finally:
        app.dependency_overrides.clear()
