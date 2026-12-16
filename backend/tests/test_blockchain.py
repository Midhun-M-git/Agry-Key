"""Unit tests for Blockchain Anti-Fraud, Merkle Hashing, and Produce Registries."""

import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.core.database import SessionLocal
from app.models.blockchain import OfficialFertilizerMRP, BlockchainLedgerBlock
from app.models.marketplace import Product
from app.models.order import Order, OrderStatus
from app.models.payment import Payment, PaymentStatus
from app.models.user import User, FarmerProfile, UserRole
from app.routers.auth import get_current_user
from app.services.blockchain_service import BlockchainService

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_blockchain_db():
    db = SessionLocal()
    # Ensure sample official fertilizer MRP is present
    test_batch = "IFFCO-TEST-2026-01"
    existing = db.query(OfficialFertilizerMRP).filter(OfficialFertilizerMRP.batch_number == test_batch).first()
    if not existing:
        payload = {
            "batch_number": test_batch,
            "fertilizer_name": "IFFCO Nano Urea 500ml",
            "manufacturer": "IFFCO India Ltd",
            "official_mrp_inr": 225.0,
        }
        h = BlockchainService.calculate_merkle_hash(payload)
        rec = OfficialFertilizerMRP(
            batch_number=test_batch,
            manufacturer="IFFCO India Ltd",
            fertilizer_name="IFFCO Nano Urea 500ml",
            official_mrp_inr=225.0,
            merkle_hash=h,
            qr_code_payload=f'{{"batch":"{test_batch}","mrp":225.0,"hash":"{h}"}}',
        )
        db.add(rec)
        db.commit()

    # Ensure farmer user exists
    farmer = db.query(User).filter(User.phone_number == "+919988776655").first()
    if not farmer:
        farmer = User(
            phone_number="+919988776655",
            full_name="Palakkad Verified Farmer",
            role=UserRole.FARMER,
        )
        db.add(farmer)
        db.commit()
        db.refresh(farmer)

        profile = FarmerProfile(
            user_id=farmer.id,
            state="Kerala",
            district="Palakkad",
        )
        db.add(profile)
        db.commit()

    db.close()
    yield


def test_merkle_hash_calculation():
    payload_a = {"item": "Paddy", "quantity": 100}
    payload_b = {"quantity": 100, "item": "Paddy"}
    # Canonical ordering produces identical hash
    assert BlockchainService.calculate_merkle_hash(payload_a) == BlockchainService.calculate_merkle_hash(payload_b)


def test_verify_fertilizer_authentic_and_overcharging():
    # 1. Authentic at normal price
    resp = client.post(
        "/api/v1/blockchain/verify-fertilizer",
        json={"batch_number": "IFFCO-TEST-2026-01", "dealer_asking_price": 225.0},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["is_authentic"] is True
    assert data["status"] == "AUTHENTIC"
    assert data["official_mrp_inr"] == 225.0
    assert data["overcharging_detected"] is False

    # 2. Overcharging dealer asking 275 INR
    resp_overcharge = client.post(
        "/api/v1/blockchain/verify-fertilizer",
        json={"batch_number": "IFFCO-TEST-2026-01", "dealer_asking_price": 275.0},
    )
    assert resp_overcharge.status_code == 200
    data_oc = resp_overcharge.json()
    assert data_oc["overcharging_detected"] is True
    assert data_oc["overcharge_amount_inr"] == 50.0

    # 3. GET endpoint for QR barcode scanner links
    resp_get = client.get("/api/v1/blockchain/verify-fertilizer?batch_number=IFFCO-TEST-2026-01")
    assert resp_get.status_code == 200
    assert resp_get.json()["is_authentic"] is True


def test_verify_fertilizer_unregistered_counterfeit():
    resp = client.post(
        "/api/v1/blockchain/verify-fertilizer",
        json={"batch_number": "FAKE-DEALER-BATCH-999"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["is_authentic"] is False
    assert data["status"] == "UNREGISTERED_BATCH"


def test_register_and_verify_produce_stock():
    db = SessionLocal()
    farmer = db.query(User).filter(User.phone_number == "+919988776655").first()
    db.close()

    app.dependency_overrides[get_current_user] = lambda: farmer

    # Register produce
    resp = client.post(
        "/api/v1/blockchain/register-produce",
        json={"produce_type": "Palakkad Matta Rice", "quantity": 500.0, "quantity_unit": "kg"},
    )
    app.dependency_overrides.clear()
    assert resp.status_code == 201
    prod_data = resp.json()
    assert prod_data["produce_batch_id"].startswith("PROD-")
    assert prod_data["quantity"] == 500.0
    batch_id = prod_data["produce_batch_id"]

    # Verify produce provenance via POST
    verify_resp = client.post(
        "/api/v1/blockchain/verify-produce",
        json={"identifier": batch_id},
    )
    assert verify_resp.status_code == 200
    v_data = verify_resp.json()
    assert v_data["is_verified"] is True
    assert v_data["produce_type"] == "Palakkad Matta Rice"
    assert v_data["anti_hoarding_verified"] is True

    endpoint = "/api/v1/blockchain/record-sale"
    sale = {
        "produce_batch_id": batch_id,
        "quantity_sold": 150.0,
        "sale_price_total": 7500.0,
        "verification_tier": "PLATFORM_VERIFIED",
    }
    app.dependency_overrides[get_current_user] = lambda: farmer
    try:
        assert client.post(endpoint, json=sale).status_code == 409
        with SessionLocal() as db:
            buyer = User(phone_number="+919988775555", full_name="Buyer", role=UserRole.BUYER)
            product = Product(farmer_id=farmer.id, name="Palakkad Matta Rice", crop_type="Rice",
                              district="Palakkad", quantity=500, unit="kg", price_per_unit=50)
            db.add_all([buyer, product])
            db.flush()
            order = Order(farmer_id=farmer.id, buyer_id=buyer.id, product_id=product.id,
                          product_name=product.name, quantity=150, unit="kg", price_per_unit=50,
                          total_amount=7500, delivery_address="Palakkad", status=OrderStatus.CONFIRMED)
            db.add(order)
            db.flush()
            payment = Payment(order_id=order.id, buyer_id=buyer.id, amount=7500,
                              razorpay_order_id="order_sale_test", status=PaymentStatus.PENDING)
            db.add(payment)
            db.commit()
            sale["order_id"] = order.id
            assert client.post(endpoint, json=sale).status_code == 409
            payment.status = PaymentStatus.SUCCESS
            payment.razorpay_payment_id = "pay_sale_test"
            payment.razorpay_order_id = "order_mock_sale"
            db.commit()
            assert client.post(endpoint, json=sale).status_code == 409
            payment.razorpay_order_id = "order_sale_test"
            order.farmer_id = buyer.id
            db.commit()
            assert client.post(endpoint, json=sale).status_code == 403
            order.farmer_id = farmer.id
            db.commit()

        for change in ({"produce_batch_id": "missing"}, {"quantity_sold": 151}, {"sale_price_total": 1}):
            assert client.post(endpoint, json={**sale, **change}).status_code == 409
        sale_resp = client.post(endpoint, json=sale)
        assert client.post(endpoint, json=sale).status_code == 409
        offline = client.post(endpoint, json={
            "produce_batch_id": "offline", "quantity_sold": 1, "sale_price_total": 50,
        })
        assert offline.status_code == 200
        assert offline.json()["verification_tier"] == "SELF_REPORTED"
        assert offline.json()["remaining_verified_stock"] is None
    finally:
        app.dependency_overrides.pop(get_current_user)
    assert sale_resp.status_code == 200
    s_data = sale_resp.json()
    assert s_data["status"] == "SUCCESS"
    assert s_data["verification_tier"] == "PLATFORM_VERIFIED"
    assert s_data["remaining_verified_stock"] == 350.0


def test_blockchain_ledger_blocks_retrieval():
    resp = client.get("/api/v1/blockchain/ledger?limit=10")
    assert resp.status_code == 200
    blocks = resp.json()
    assert isinstance(blocks, list)
    if len(blocks) > 0:
        assert "block_hash" in blocks[0]
        assert "previous_hash" in blocks[0]


def test_produce_registration_and_sale_ownership_enforcement():
    """Validates that a farmer cannot register produce or record a sale against another farmer's profile/batch."""
    db = SessionLocal()
    farmer_a = db.query(User).filter(User.phone_number == "+919988776655").first()
    farmer_b = db.query(User).filter(User.phone_number == "+919988776600").first()
    if not farmer_b:
        farmer_b = User(
            phone_number="+919988776600",
            full_name="Second Kerala Farmer",
            role=UserRole.FARMER,
        )
        db.add(farmer_b)
        db.commit()
        db.refresh(farmer_b)
        profile_b = FarmerProfile(user_id=farmer_b.id, state="Kerala", district="Wayanad")
        db.add(profile_b)
        db.commit()

    farmer_a_id = farmer_a.id
    farmer_a_profile_id = farmer_a.profile.id
    farmer_b_id = farmer_b.id
    db.close()

    def _get_farmer_a():
        s = SessionLocal()
        return s.query(User).filter(User.id == farmer_a_id).first()

    def _get_farmer_b():
        s = SessionLocal()
        return s.query(User).filter(User.id == farmer_b_id).first()

    # 1. Farmer A registers produce batch
    app.dependency_overrides[get_current_user] = _get_farmer_a
    resp = client.post(
        "/api/v1/blockchain/register-produce",
        json={"produce_type": "Wayanad Robusta Coffee", "quantity": 300.0, "quantity_unit": "kg"},
    )
    assert resp.status_code == 201
    batch_id = resp.json()["produce_batch_id"]
    app.dependency_overrides.clear()

    # 2. Farmer B attempts to record a sale on Farmer A's batch -> 403 Forbidden
    app.dependency_overrides[get_current_user] = _get_farmer_b
    unauth_sale = client.post(
        "/api/v1/blockchain/record-sale",
        json={
            "produce_batch_id": batch_id,
            "quantity_sold": 50.0,
            "sale_price_total": 2500.0,
            "verification_tier": "PLATFORM_VERIFIED",
        },
    )
    assert unauth_sale.status_code == 403
    assert "belonging to your own farmer profile" in unauth_sale.json()["detail"].lower()

    # 3. Farmer B attempts to register produce using Farmer A's profile id -> 403 Forbidden
    unauth_reg = client.post(
        "/api/v1/blockchain/register-produce",
        json={
            "farmer_profile_id": farmer_a_profile_id,
            "produce_type": "Sneaky Wayanad Coffee",
            "quantity": 100.0,
            "quantity_unit": "kg",
        },
    )
    assert unauth_reg.status_code == 403
    assert "under your own farmer profile" in unauth_reg.json()["detail"].lower()

    app.dependency_overrides.clear()
