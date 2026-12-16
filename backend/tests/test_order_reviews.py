"""Regression tests for verified post-delivery ratings and reviews (P2-4)."""

from decimal import Decimal
import uuid

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.security import create_access_token
from app.main import app
from app.models.marketplace import Product
from app.models.order import Order, OrderReview, OrderStatus
from app.models.user import User, UserRole

client = TestClient(app)


def _auth_headers(user: User) -> dict[str, str]:
    token = create_access_token(user.id)
    return {"Authorization": f"Bearer {token}"}


def _unique_phone() -> str:
    return f"+9198{uuid.uuid4().int % 10**8:08d}"


def test_verified_reviews_lifecycle_authorization_and_aggregates():
    db = SessionLocal()
    created_users: list[User] = []
    created_products: list[Product] = []
    created_orders: list[Order] = []

    try:
        farmer = User(phone_number=_unique_phone(), full_name="Palakkad Farmer", role=UserRole.FARMER, is_active=True)
        other_farmer = User(phone_number=_unique_phone(), full_name="Other Farmer", role=UserRole.FARMER, is_active=True)
        buyer1 = User(phone_number=_unique_phone(), full_name="Asha Buyer", role=UserRole.BUYER, is_active=True)
        buyer2 = User(phone_number=_unique_phone(), full_name="", role=UserRole.BUYER, is_active=True)
        db.add_all([farmer, other_farmer, buyer1, buyer2])
        db.flush()
        created_users = [farmer, other_farmer, buyer1, buyer2]

        product = Product(
            farmer_id=farmer.id,
            name="Nendran Banana",
            crop_type="Banana",
            district="Palakkad",
            quantity=100.0,
            unit="kg",
            price_per_unit=Decimal("50.00"),
            is_active=True,
        )
        other_product = Product(
            farmer_id=other_farmer.id,
            name="Matta Rice",
            crop_type="Paddy",
            district="Palakkad",
            quantity=50.0,
            unit="kg",
            price_per_unit=Decimal("60.00"),
            is_active=True,
        )
        db.add_all([product, other_product])
        db.flush()
        created_products = [product, other_product]

        delivered_1 = Order(
            buyer_id=buyer1.id,
            farmer_id=farmer.id,
            product_id=product.id,
            product_name=product.name,
            quantity=10.0,
            unit="kg",
            price_per_unit=Decimal("50.00"),
            total_amount=Decimal("500.00"),
            delivery_address="Palakkad Town",
            status=OrderStatus.DELIVERED,
        )
        delivered_2 = Order(
            buyer_id=buyer2.id,
            farmer_id=farmer.id,
            product_id=product.id,
            product_name=product.name,
            quantity=5.0,
            unit="kg",
            price_per_unit=Decimal("50.00"),
            total_amount=Decimal("250.00"),
            delivery_address="Secret Buyer Address",
            status=OrderStatus.DELIVERED,
        )
        pending_order = Order(
            buyer_id=buyer1.id,
            farmer_id=farmer.id,
            product_id=product.id,
            product_name=product.name,
            quantity=2.0,
            unit="kg",
            price_per_unit=Decimal("50.00"),
            total_amount=Decimal("100.00"),
            delivery_address="Palakkad Town",
            status=OrderStatus.SHIPPED,
        )
        self_order = Order(
            buyer_id=farmer.id,
            farmer_id=farmer.id,
            product_id=product.id,
            product_name=product.name,
            quantity=1.0,
            unit="kg",
            price_per_unit=Decimal("50.00"),
            total_amount=Decimal("50.00"),
            delivery_address="Same Farm",
            status=OrderStatus.DELIVERED,
        )
        other_delivered = Order(
            buyer_id=buyer1.id,
            farmer_id=other_farmer.id,
            product_id=other_product.id,
            product_name=other_product.name,
            quantity=5.0,
            unit="kg",
            price_per_unit=Decimal("60.00"),
            total_amount=Decimal("300.00"),
            delivery_address="Ottapalam",
            status=OrderStatus.DELIVERED,
        )
        db.add_all([delivered_1, delivered_2, pending_order, self_order, other_delivered])
        db.commit()
        created_orders = [delivered_1, delivered_2, pending_order, self_order, other_delivered]

        # 1. Unauthenticated submission and my-order-ids fail closed with 401
        assert client.post("/api/v1/services/reviews", json={"order_id": delivered_1.id, "rating": 5}).status_code == 401
        assert client.get("/api/v1/services/reviews/my-order-ids").status_code == 401

        # 2. Invalid rating rejected (422)
        assert client.post(
            "/api/v1/services/reviews",
            headers=_auth_headers(buyer1),
            json={"order_id": delivered_1.id, "rating": 6},
        ).status_code == 422
        assert client.post(
            "/api/v1/services/reviews",
            headers=_auth_headers(buyer1),
            json={"order_id": delivered_1.id, "rating": 0},
        ).status_code == 422

        # 3. Missing order returns 404
        assert client.post(
            "/api/v1/services/reviews",
            headers=_auth_headers(buyer1),
            json={"order_id": 9999999, "rating": 5},
        ).status_code == 404

        # 4. Another user or the seller cannot review someone else's order (403)
        assert client.post(
            "/api/v1/services/reviews",
            headers=_auth_headers(buyer2),
            json={"order_id": delivered_1.id, "rating": 5},
        ).status_code == 403
        assert client.post(
            "/api/v1/services/reviews",
            headers=_auth_headers(farmer),
            json={"order_id": delivered_1.id, "rating": 5},
        ).status_code == 403

        # 5. Self-order review blocked (403)
        assert client.post(
            "/api/v1/services/reviews",
            headers=_auth_headers(farmer),
            json={"order_id": self_order.id, "rating": 5},
        ).status_code == 403

        # 6. Undelivered order review blocked (409)
        assert client.post(
            "/api/v1/services/reviews",
            headers=_auth_headers(buyer1),
            json={"order_id": pending_order.id, "rating": 5},
        ).status_code == 409

        # 7. Valid empty state for farmer_id reports no_reviews honestly
        empty_resp = client.get(f"/api/v1/services/reviews?farmer_id={farmer.id}")
        assert empty_resp.status_code == 200
        empty_data = empty_resp.json()
        assert empty_data["reviews_status"] == "no_reviews"
        assert empty_data["reviews"] == []
        assert empty_data["farmer_trust_score"] is None
        assert empty_data["verified_buyers_count"] is None
        assert empty_data["reviews_count"] == 0
        assert empty_data["completed_orders_count"] == 3

        # 8. Buyer 1 submits 5-star review; duplicate blocked with 409
        r1 = client.post(
            "/api/v1/services/reviews",
            headers=_auth_headers(buyer1),
            json={"order_id": delivered_1.id, "rating": 5, "comment": "  Fresh produce!  "},
        )
        assert r1.status_code == 201
        r1_body = r1.json()
        assert r1_body["name"] == "Asha Buyer"
        assert r1_body["review"] == "Fresh produce!"
        assert r1_body["rating"] == 5
        assert r1_body["verified"] is True
        assert "phone" not in r1_body
        assert "delivery_address" not in r1_body

        dup = client.post(
            "/api/v1/services/reviews",
            headers=_auth_headers(buyer1),
            json={"order_id": delivered_1.id, "rating": 4},
        )
        assert dup.status_code == 409

        # 9. Buyer 2 (blank name) submits 3-star review without comment
        r2 = client.post(
            "/api/v1/services/reviews",
            headers=_auth_headers(buyer2),
            json={"order_id": delivered_2.id, "rating": 3, "comment": "   "},
        )
        assert r2.status_code == 201
        assert r2.json()["name"] == "Verified Buyer"
        assert r2.json()["review"] == ""

        # 10. Buyer 1 also reviews another farmer to confirm farmer_id scoping
        r3 = client.post(
            "/api/v1/services/reviews",
            headers=_auth_headers(buyer1),
            json={"order_id": other_delivered.id, "rating": 1, "comment": "Delayed"},
        )
        assert r3.status_code == 201

        # 11. Aggregate computed across ALL matching reviews even when limit=1
        scoped = client.get(f"/api/v1/services/reviews?farmer_id={farmer.id}&limit=1")
        assert scoped.status_code == 200
        scoped_data = scoped.json()
        assert scoped_data["reviews_status"] == "available"
        assert scoped_data["reviews_count"] == 2
        assert scoped_data["verified_buyers_count"] == 2
        assert scoped_data["farmer_trust_score"] == 4.0
        assert len(scoped_data["reviews"]) == 1
        assert scoped_data["reviews"][0]["order_id"] == delivered_2.id
        assert "Secret Buyer Address" not in str(scoped_data)

        # 12. Authenticated my-order-ids reflects only the current buyer's reviews
        mine = client.get("/api/v1/services/reviews/my-order-ids", headers=_auth_headers(buyer1))
        assert mine.status_code == 200
        assert set(mine.json()["reviewed_order_ids"]) == {delivered_1.id, other_delivered.id}
    finally:
        order_ids = [o.id for o in created_orders]
        if order_ids:
            db.query(OrderReview).filter(OrderReview.order_id.in_(order_ids)).delete(synchronize_session=False)
            db.query(Order).filter(Order.id.in_(order_ids)).delete(synchronize_session=False)
        product_ids = [p.id for p in created_products]
        if product_ids:
            db.query(Product).filter(Product.id.in_(product_ids)).delete(synchronize_session=False)
        user_ids = [u.id for u in created_users]
        if user_ids:
            db.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)
        db.commit()
        db.close()
