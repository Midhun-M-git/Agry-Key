"""Tests for Phase 3 Crop Income Planner and Real Alerts with deduplication and ownership verification."""

from decimal import Decimal
import pytest
from app.core.database import SessionLocal
from app.models.notification import AlertType, Notification
from app.models.order import Order, OrderStatus
from app.models.marketplace import Product
from app.models.user import User, UserRole
from app.services.alert_service import alert_service
from app.services.financial_crop_optimizer import FinancialCropOptimizer, financial_crop_optimizer


def test_crop_planner_decimal_math_and_scenario_labels():
    """Validates Decimal calculation, absence of synthetic tomato fallback, and scenario labels."""
    user_crops = [
        {
            "crop_id": "paddy_jyothi",
            "name": "Jyothi Paddy",
            "expected_yield_quintals_per_acre": 22.5,
            "harvest_price_per_quintal": 2850.0,
            "seed_cost_per_acre": 3500.0,
            "fertilizer_cost_per_acre": 4200.0,
            "labor_cost_per_acre": 8500.0,
            "mandi_distance_km": 15.0,
            "strategy_type": "PRIMARY",
        }
    ]

    res = FinancialCropOptimizer.optimize(
        state="Kerala",
        district="Palakkad",
        acreage=2.0,
        crop_candidates=user_crops,
    )

    assert res["status"] == "success"
    # Mandatory disclaimer label
    assert "Scenario, not a guarantee" in res["disclaimer"]
    assert "Scenario, not a guarantee" in res["scenario_label"]

    best = res["strategies"]["highest_net_profit"]
    assert best["name"] == "Jyothi Paddy"
    assert "Tomato" not in best["name"]

    # Verify Decimal calculation: 22.5 * 2.0 = 45.0 quintals
    assert best["expected_yield_quintals"] == 45.0
    # Gross revenue: 45.0 * 2850.0 = 128250.0
    assert best["gross_revenue"] == 128250.0
    # Total input cost: (3500 + 4200 + 8500) * 2 = 16200 * 2 = 32400.0
    assert best["total_input_cost"] == 32400.0
    # Net profit must be strictly less than gross revenue
    assert best["net_profit"] > 0
    assert best["net_profit"] < best["gross_revenue"]


def test_crop_planner_fails_closed_without_synthetic_fallback():
    """Without explicit crop candidates, engine must return unavailable rather than falling back to tomato."""
    res = FinancialCropOptimizer.optimize(
        state="Kerala",
        district="Palakkad",
        acreage=1.5,
        crop_candidates=None,
    )
    assert res["status"] == "unavailable"
    assert "not provided" in res["reason"].lower()
    assert res["all_ranked_crops"] == []


def test_order_alerts_dispatch_and_deduplication():
    """Confirms alerts are generated for both buyer and farmer with strict deduplication."""
    db = SessionLocal()
    try:
        # Create buyer and farmer users
        buyer = User(phone_number="+919811100001", role=UserRole.BUYER, is_active=True)
        farmer = User(phone_number="+919811100002", role=UserRole.FARMER, is_active=True)
        db.add_all([buyer, farmer])
        db.commit()
        db.refresh(buyer)
        db.refresh(farmer)

        product = Product(
            farmer_id=farmer.id,
            name="Palakkadan Matta Rice",
            crop_type="RICE",
            district="Palakkad",
            quantity=100.0,
            unit="kg",
            price_per_unit=Decimal("65.0"),
            is_active=True,
        )
        db.add(product)
        db.commit()
        db.refresh(product)

        order = Order(
            buyer_id=buyer.id,
            farmer_id=farmer.id,
            product_id=product.id,
            product_name="Palakkadan Matta Rice",
            quantity=10.0,
            unit="kg",
            price_per_unit=Decimal("65.0"),
            total_amount=Decimal("650.0"),
            delivery_address="Palakkad Town",
            status=OrderStatus.PENDING,
        )
        db.add(order)
        db.commit()
        db.refresh(order)

        # 1. Dispatch created alert
        alerts1 = alert_service.dispatch_order_alert(db, order, event="created")
        assert len(alerts1) == 2  # One for buyer, one for farmer

        # Verify ownership: one alert for buyer, one for farmer
        user_ids = {a.user_id for a in alerts1}
        assert user_ids == {buyer.id, farmer.id}

        # 2. Duplicate dispatch attempt for same event must return 0 alerts
        alerts_dup = alert_service.dispatch_order_alert(db, order, event="created")
        assert len(alerts_dup) == 0

        # Total notifications in DB for this order
        total = db.query(Notification).filter(Notification.payload["order_id"].as_integer() == order.id).count()
        assert total == 2
    finally:
        db.rollback()
        db.close()


def test_weather_alerts_no_alerts_from_unavailable_data(monkeypatch):
    """If Open-Meteo weather is unavailable, zero alerts are generated."""
    from app.services.data_fetcher import data_fetcher_service
    # Mock data fetcher returning unavailable
    monkeypatch.setattr(
        data_fetcher_service,
        "fetch_climate_baseline",
        lambda lat, lng: {"status": "unavailable", "current": None, "alerts": []},
    )

    db = SessionLocal()
    try:
        user = User(phone_number="+919811100003", role=UserRole.FARMER, is_active=True)
        db.add(user)
        db.commit()
        db.refresh(user)

        alerts = alert_service.sync_weather_alerts_for_user(db, user, lat=10.78, lng=76.65)
        assert alerts == []
    finally:
        db.rollback()
        db.close()


def test_notifications_get_and_mark_read_ownership_and_auth():
    """Validates notification ownership security: users cannot view or mark others' alerts."""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.security import create_access_token

    db = SessionLocal()
    try:
        user1 = User(phone_number="+919811100010", role=UserRole.FARMER, is_active=True)
        user2 = User(phone_number="+919811100020", role=UserRole.FARMER, is_active=True)
        db.add_all([user1, user2])
        db.commit()
        db.refresh(user1)
        db.refresh(user2)

        # Create alert for user1
        notif1 = Notification(
            user_id=user1.id,
            alert_type=AlertType.WEATHER,
            title="Heavy Rainfall Warning",
            message="Rainfall > 50mm expected",
            is_read=False,
        )
        db.add(notif1)
        db.commit()
        db.refresh(notif1)

        token1 = create_access_token(subject=str(user1.id))
        token2 = create_access_token(subject=str(user2.id))
        notif1_id = notif1.id
        db.close()

        client = TestClient(app)

        # user1 fetches notifications -> sees 1 alert
        resp1 = client.get("/api/v1/notifications", headers={"Authorization": f"Bearer {token1}"})
        assert resp1.status_code == 200
        data1 = resp1.json()
        assert len(data1) == 1
        assert data1[0]["id"] == notif1_id

        # user2 fetches notifications -> sees 0 alerts (strictly isolated!)
        resp2 = client.get("/api/v1/notifications", headers={"Authorization": f"Bearer {token2}"})
        assert resp2.status_code == 200
        assert len(resp2.json()) == 0

        # user2 attempts to mark user1's alert as read -> HTTP 404 Not Found!
        resp_hack = client.post(f"/api/v1/notifications/mark-read/{notif1_id}", headers={"Authorization": f"Bearer {token2}"})
        assert resp_hack.status_code == 404

        # user1 marks own alert as read -> HTTP 200 OK
        resp_own = client.post(f"/api/v1/notifications/mark-read/{notif1_id}", headers={"Authorization": f"Bearer {token1}"})
        assert resp_own.status_code == 200
        assert resp_own.json()["is_read"] is True
    finally:
        pass


def test_crop_data_loader_empty_template_loads_zero_rows():
    """Validates that loading empty CSV templates loads 0 rows and invents nothing."""
    from app.services.crop_data_loader import load_crop_suitability_and_costs

    db = SessionLocal()
    try:
        res = load_crop_suitability_and_costs(db)
        assert res["status"] == "success"
        assert res["suitability_loaded"] == 0
        assert res["costs_loaded"] == 0
    finally:
        db.close()



def test_crop_planner_empty_db_returns_unavailable_zero_rupees():
    """Confirms empty DB/CSVs returns unavailable with 0 rupee figures and no default crop (especially tomato)."""
    res = financial_crop_optimizer.optimize(
        state="Kerala",
        district="Palakkad",
        acreage=2.0,
        crop_candidates=[],
    )
    assert res["status"] == "unavailable"
    assert res["disclaimer"] == "Scenario, not a guarantee."
    assert res["strategies"] == {}
    assert res["all_ranked_crops"] == []
    # No tomato default fallback!
    assert "tomato" not in str(res).lower()


def test_crop_planner_fixture_with_two_crops_traceable_numbers():
    """Confirms fixture with 2 crops produces 2 cards where every number has verified provenance."""
    fixture_crops = [
        {
            "crop_id": "paddy_matta",
            "name": "Paddy (Matta)",
            "expected_yield_quintals_per_acre": 22.0,
            "yield_source_label": "CACP Benchmark 2024",
            "yield_source_id": "cacp_2024",
            "seed_cost_per_acre": 1800.0,
            "seed_source_label": "NSC Price Notification",
            "seed_source_id": "nsc_seeds",
            "fertilizer_cost_per_acre": 3200.0,
            "fertilizer_source_label": "mFMS Portal MRP Subsidy Index",
            "fertilizer_source_id": "mfms_2024",
            "labor_cost_per_acre": 7500.0,
            "labor_source_label": "MGNREGA Kerala Wage Notification",
            "labor_source_id": "mgnrega_wage",
            "harvest_price_per_quintal": 2850.0,
            "harvest_price_source_label": "Agmarknet APMC Palakkad",
            "harvest_price_source_id": "agmarknet_live",
            "mandi_distance_km": 15.0,
            "duration_days": 120,
        },
        {
            "crop_id": "cardamom",
            "name": "Small Cardamom",
            "expected_yield_quintals_per_acre": 2.5,
            "yield_source_label": "Spices Board Regional Benchmark",
            "yield_source_id": "spices_board_2024",
            "seed_cost_per_acre": 5000.0,
            "seed_source_label": "Spices Board Nursery Rate",
            "seed_source_id": "spices_nursery",
            "fertilizer_cost_per_acre": 6000.0,
            "fertilizer_source_label": "mFMS Portal MRP Subsidy Index",
            "fertilizer_source_id": "mfms_2024",
            "labor_cost_per_acre": 12000.0,
            "labor_source_label": "Kerala Plantation Labour Act",
            "labor_source_id": "pla_kerala",
            "harvest_price_per_quintal": 140000.0,
            "harvest_price_source_label": "Spices Board E-Auction Bodinayakanur",
            "harvest_price_source_id": "spices_auction",
            "mandi_distance_km": 40.0,
            "duration_days": 210,
        },
    ]

    res = financial_crop_optimizer.optimize(
        state="Kerala",
        district="Idukki",
        acreage=1.0,
        farmer_soil_ph=5.8,
        crop_candidates=fixture_crops,
    )
    assert res["status"] == "success"
    assert res["disclaimer"] == "Scenario, not a guarantee."
    assert len(res["all_ranked_crops"]) == 2
    # Ensure ranked by net profit
    assert res["all_ranked_crops"][0]["name"] == "Small Cardamom"
    assert res["all_ranked_crops"][1]["name"] == "Paddy (Matta)"

    # Verify every number has source_label or entered_by_farmer
    for crop in res["all_ranked_crops"]:
        metrics = crop["metrics"]
        for metric_name, m in metrics.items():
            assert "value" in m and isinstance(m["value"], (int, float))
            assert "unit" in m and len(m["unit"]) > 0
            has_source = (m.get("source_label") is not None and len(m["source_label"]) > 0)
            has_farmer = m.get("entered_by_farmer") is True
            assert has_source or has_farmer, f"Metric {metric_name} lacks verifiable provenance!"

    # Verify soil pH provenance
    profile = res["farmer_profile"]
    assert profile["soil_ph"]["entered_by_farmer"] is True
    assert profile["soil_ph"]["value"] == 5.8
    assert profile["soil_ph"]["source_label"] == "Farmer Entry"


def test_crop_planner_db_loader_skips_crop_without_verified_market_price():
    """Missing MarketPriceTrend must never become ₹0/quintal and fake a negative profit."""
    from decimal import Decimal
    from app.models.economics import CropCost, CropSuitability

    db = SessionLocal()
    suit = None
    cost = None
    try:
        district = "PriceMissingGuardDistrict"
        crop_name = "PriceMissingGuardCrop"
        suit = CropSuitability(
            crop_name=crop_name,
            state="Kerala",
            district=district,
            soil_type="LATERITE",
            water_source="BOREWELL",
            growing_season="kharif",
            min_ph=Decimal("5.5"),
            max_ph=Decimal("7.0"),
        )
        cost = CropCost(
            crop_name=crop_name,
            state="Kerala",
            district=district,
            expected_yield_quintals_per_acre=Decimal("20.0"),
            seed_cost_per_acre=Decimal("1000.0"),
            fertilizer_cost_per_acre=Decimal("2000.0"),
            labor_cost_per_acre=Decimal("5000.0"),
        )
        db.add_all([suit, cost])
        db.commit()

        res = financial_crop_optimizer.optimize(
            state="Kerala",
            district=district,
            acreage=1.0,
            db=db,
        )
        assert res["status"] == "unavailable"
        assert res["all_ranked_crops"] == []
    finally:
        db.rollback()
        if cost is not None and cost.id is not None:
            db.delete(cost)
        if suit is not None and suit.id is not None:
            db.delete(suit)
        db.commit()
        db.close()
