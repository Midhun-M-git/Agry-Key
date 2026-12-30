"""Unit tests for agricultural and emergency veterinary services."""

from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_veterinary_directory_does_not_fabricate_palakka_district_results():
    response = client.get("/api/v1/services/veterinary?district=Palakkad")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert all("palakkad" in d["district"].lower() for d in data)


def test_veterinary_directory_does_not_fabricate_coimbatore_results():
    response = client.get("/api/v1/services/veterinary?district=Coimbatore")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert all("coimbatore" in d["district"].lower() for d in data)


def test_check_app_update():
    response = client.get("/api/v1/services/app-update")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] in {"ok", "unavailable"}
    if data["status"] == "ok":
        assert data["latest_version"]
        if data["download_url"]:
            assert data["download_url"].lower().split("?")[0].endswith(".apk")


def test_update_fallback_checks_both_the_public_tag_and_asset():
    import asyncio
    import httpx
    from app.routers.services import _published_release, _RELEASES

    tag = "v2.0.0-beta.242"
    url = f"{_RELEASES}/download/{tag}/agrikey-latest.apk"
    page = f"{_RELEASES}/tag/{tag}"

    async def lookup(location=page, available=True, api_data=None):
        def handler(request):
            if request.url.host == "api.github.com":
                return httpx.Response(200, json=api_data) if api_data else httpx.Response(403)
            assert request.method == "HEAD"
            if str(request.url) == f"{_RELEASES}/latest":
                return httpx.Response(302, headers={"Location": location})
            assert str(request.url) == url
            if not available:
                return httpx.Response(404)
            return httpx.Response(302, headers={
                "Location": "https://release-assets.githubusercontent.com/temporary?test=secret"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await _published_release(client)

    result = asyncio.run(lookup())
    assert result["download_url"] == url and result["latest_version"] == tag
    assert "secret" not in str(result)
    assert asyncio.run(lookup(available=False)) is None
    assert asyncio.run(lookup(location="https://invalid.example/tag/" + tag)) is None
    assert asyncio.run(lookup(location=page + "/x")) is None
    asset = dict(state="uploaded", browser_download_url=url, size=100)
    assert asyncio.run(lookup(available=False, api_data=dict(
        tag_name=tag, assets=[asset])))["download_url"] == url
    assert asyncio.run(lookup(available=False, api_data=dict(
        tag_name=tag, assets=[dict(asset, size=0)]))) is None


def test_reviews_endpoint_has_no_synthetic_reviews():
    response = client.get("/api/v1/services/reviews")
    assert response.status_code == 200
    data = response.json()
    assert data["reviews"] == []
    assert data["farmer_trust_score"] is None
    assert data["verified_buyers_count"] is None


def test_unit_aware_price_conversions():
    """Validates that price conversions only apply to compatible mass units and reject incompatible units."""
    from app.services.data_fetcher import to_unit_aware_quintal_price

    # Quintal remains same
    assert to_unit_aware_quintal_price(2500.0, "quintal") == 2500.0
    assert to_unit_aware_quintal_price(2500.0, "qtl") == 2500.0

    # Kg converts by 100x
    assert to_unit_aware_quintal_price(25.0, "kg") == 2500.0
    assert to_unit_aware_quintal_price(30.5, "kilogram") == 3050.0

    # Ton / metric ton converts by 0.1x (10 quintals per ton)
    assert to_unit_aware_quintal_price(30000.0, "tonne") == 3000.0
    assert to_unit_aware_quintal_price(20000.0, "ton") == 2000.0

    # Incompatible units return None rather than corrupting calculations
    assert to_unit_aware_quintal_price(5.0, "piece") is None
    assert to_unit_aware_quintal_price(10.0, "count") is None
    assert to_unit_aware_quintal_price(50.0, "litre") is None
    assert to_unit_aware_quintal_price(100.0, "") is None


def test_financial_optimizer_requires_explicit_parameters():
    """Validates that financial optimizer returns status unavailable when crop parameters are not supplied."""
    from app.services.financial_crop_optimizer import FinancialCropOptimizer

    # 1. Without crop candidates -> returns status unavailable (fail-closed)
    result = FinancialCropOptimizer.optimize(
        state="Kerala",
        district="Palakkad",
        acreage=2.0,
        soil_type="RED_LOAMY",
    )
    assert result.get("status") == "unavailable"
    assert "not provided" in result.get("reason", "").lower()

    # 2. With explicit user-provided crop candidates -> computes optimization
    user_crops = [
        {
            "crop_id": "custom_crop",
            "name_en": "Groundnut",
            "expected_yield_quintals": 12.0,
            "harvest_price_per_quintal": 6500.0,
            "seed_cost_per_acre": 3000.0,
            "fertilizer_cost_per_acre": 2500.0,
            "labor_cost_per_acre": 6000.0,
            "duration_days": 105,
            "risk_level": "LOW",
            "strategy_type": "BALANCED",
        }
    ]
    calc_result = FinancialCropOptimizer.optimize(
        state="Kerala",
        district="Palakkad",
        acreage=1.0,
        soil_type="RED_LOAMY",
        crop_candidates=user_crops,
    )
    assert "strategies" in calc_result
    assert len(calc_result["strategies"]) > 0


def test_llm_fallback_advisory_removes_ungrounded_percentage_claims():
    """Validates that offline fallback advisory does not synthesize fabricated numerical percentage improvements."""
    from app.agents.llm_client import LLMClient

    client_llm = LLMClient()
    insights = client_llm.generate_response(
        prompt="Farmer in Palakkad looking for strategy for crop harvest."
    )
    assert "12-18%" not in insights
    assert "30-40%" not in insights
    assert "25%" not in insights
    assert "unavailable" in insights.lower()


def test_production_mock_payment_lockdown():
    """Validates that ALLOW_MOCK_PAYMENT cannot be set to True in production environment."""
    from app.core.config import Settings
    import pytest

    # Should raise ValueError
    with pytest.raises(ValueError, match="ALLOW_MOCK_PAYMENT cannot be True in"):
        Settings(
            ENVIRONMENT="production",
            ALLOW_MOCK_PAYMENT=True,
            SECRET_KEY="a" * 32,
        )


def test_cli_demo_data_verifier():
    """Validates that cli check_demo_data function executes without error."""
    from app.cli import check_demo_data
    # Should run and return boolean
    result = check_demo_data()
    assert isinstance(result, bool)


def test_farmers_directory_returns_active_farmers_and_filters_crop():
    """Regression test for /api/v1/services/farmers (formerly 500 due to bad FarmerProfile import)."""
    from decimal import Decimal
    import uuid
    from app.core.database import SessionLocal
    from app.models.marketplace import Product
    from app.models.user import FarmerProfile, User, UserRole

    suffix = f"{uuid.uuid4().int % 900000 + 100000:06d}"
    phone_full = f"+919988{suffix}"
    db = SessionLocal()
    farmer = User(
        phone_number=phone_full,
        full_name="Test Directory Farmer",
        role=UserRole.FARMER,
        is_active=True,
    )
    short_phone_farmer = User(
        phone_number=suffix[:5],
        full_name="Short Phone Farmer",
        role=UserRole.FARMER,
        is_active=True,
    )
    db.add_all([farmer, short_phone_farmer])
    db.flush()

    profile = FarmerProfile(
        user_id=farmer.id,
        state="Kerala",
        district="TestDirDistrict",
        sub_district="Alathur",
        village="Kavassery",
    )
    short_profile = FarmerProfile(
        user_id=short_phone_farmer.id,
        state="Kerala",
        district="TestDirDistrict",
    )
    active_product = Product(
        farmer_id=farmer.id,
        name="Nendran Bunch",
        crop_type="Banana",
        district="TestDirDistrict",
        quantity=50.0,
        unit="kg",
        price_per_unit=Decimal("45.00"),
        is_active=True,
    )
    inactive_product = Product(
        farmer_id=farmer.id,
        name="Old Paddy",
        crop_type="Paddy",
        district="TestDirDistrict",
        quantity=100.0,
        unit="kg",
        price_per_unit=Decimal("25.00"),
        is_active=False,
    )
    db.add_all([profile, short_profile, active_product, inactive_product])
    db.commit()

    try:
        resp = client.get("/api/v1/services/farmers?district=TestDirDistrict")
        assert resp.status_code == 200
        rows = resp.json()
        assert len(rows) == 2

        by_name = {r["farmer_name"]: r for r in rows}
        f1 = by_name["Test Directory Farmer"]
        assert f1["crop"] == "Banana"
        assert f1["village"] == "Kavassery"
        assert f1["phone_masked"] is None
        assert phone_full not in resp.text

        from app.core.security import create_access_token
        path = "/api/v1/services/farmers?district=TestDirDistrict"
        invalid = client.get(path, headers={"Authorization": "Bearer invalid"})
        assert invalid.status_code == 200
        assert all(row["phone_masked"] is None for row in invalid.json())

        token = create_access_token(subject=str(farmer.id))
        signed_in = client.get(path, headers={"Authorization": f"Bearer {token}"})
        assert signed_in.status_code == 200
        assert "no-store" in signed_in.headers["cache-control"]
        assert "Authorization" in signed_in.headers["vary"]
        masked = {row["farmer_name"]: row["phone_masked"] for row in signed_in.json()}
        assert masked["Test Directory Farmer"] == f"+91 9988{suffix[:2]}****"
        assert masked["Short Phone Farmer"] is None
        assert phone_full not in signed_in.text

        f2 = by_name["Short Phone Farmer"]
        assert f2["phone_masked"] is None

        filtered = client.get("/api/v1/services/farmers?district=TestDirDistrict&crop=banana")
        assert filtered.status_code == 200
        assert [r["farmer_name"] for r in filtered.json()] == ["Test Directory Farmer"]

        no_match = client.get("/api/v1/services/farmers?district=TestDirDistrict&crop=paddy")
        assert no_match.status_code == 200
        assert no_match.json() == []
    finally:
        db.delete(active_product)
        db.delete(inactive_product)
        db.delete(profile)
        db.delete(short_profile)
        db.delete(farmer)
        db.delete(short_phone_farmer)
        db.commit()
        db.close()


