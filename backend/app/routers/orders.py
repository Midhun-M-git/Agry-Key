"""Order placement, fulfillment, cancellation, and tracking routes."""

import logging
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.marketplace import Product
from app.models.order import Order, OrderStatus
from app.models.payment import Payment, PaymentStatus
from app.models.user import User, UserRole
from app.routers.auth import get_current_user
from app.schemas.order import OrderCreate, OrderResponse, OrderStatusUpdate, TrackingEvent
from app.services.alert_service import alert_service
from app.services.invoice_generator import InvoiceGenerator

router = APIRouter(prefix="/orders", tags=["Orders"])
logger = logging.getLogger(__name__)


_STATUS_SEQUENCE = [
    OrderStatus.PENDING,
    OrderStatus.CONFIRMED,
    OrderStatus.SHIPPED,
    OrderStatus.DELIVERED,
]


def _require_role(current_user: User, role: UserRole) -> None:
    if current_user.role != role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Only {role.value.lower()}s can perform this action",
        )


def _get_order_for_user(order_id: int, current_user: User, db: Session) -> Order:
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    if current_user.role != UserRole.ADMIN and current_user.id not in (order.buyer_id, order.farmer_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this order.",
        )
    return order


def _tracking(order: Order) -> list[TrackingEvent]:
    timestamps = {
        OrderStatus.PENDING: order.created_at,
        OrderStatus.CONFIRMED: order.confirmed_at,
        OrderStatus.SHIPPED: order.shipped_at,
        OrderStatus.DELIVERED: order.delivered_at,
    }
    if order.status == OrderStatus.CANCELLED:
        return [
            TrackingEvent(status=OrderStatus.PENDING, timestamp=order.created_at, completed=True),
            TrackingEvent(status=OrderStatus.CANCELLED, timestamp=order.cancelled_at, completed=True),
        ]

    current_index = _STATUS_SEQUENCE.index(order.status)
    return [
        TrackingEvent(
            status=tracking_status,
            timestamp=timestamps[tracking_status],
            completed=index <= current_index,
        )
        for index, tracking_status in enumerate(_STATUS_SEQUENCE)
    ]


def _to_response(order: Order, db: Session) -> OrderResponse:
    buyer = db.query(User).filter(User.id == order.buyer_id).first()
    farmer = db.query(User).filter(User.id == order.farmer_id).first()
    return OrderResponse(
        id=order.id,
        buyer_id=order.buyer_id,
        buyer_name=buyer.full_name if buyer else None,
        farmer_id=order.farmer_id,
        farmer_name=farmer.full_name if farmer else None,
        product_id=order.product_id,
        product_name=order.product_name,
        quantity=order.quantity,
        unit=order.unit,
        price_per_unit=float(order.price_per_unit),
        total_amount=float(order.total_amount),
        delivery_address=order.delivery_address,
        notes=order.notes,
        status=order.status,
        created_at=order.created_at,
        updated_at=order.updated_at,
        tracking=_tracking(order),
    )


@router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def create_order(
    req: OrderCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Place an order for an active marketplace product."""
    if current_user.role not in (UserRole.BUYER, UserRole.FARMER, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Authenticated user role required to place orders",
        )
    product = (
        db.query(Product)
        .filter(Product.id == req.product_id, Product.is_active.is_(True))
        .first()
    )
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    now = datetime.now(timezone.utc)
    if product.expires_at:
        p_exp = product.expires_at if product.expires_at.tzinfo else product.expires_at.replace(tzinfo=timezone.utc)
        if p_exp < now:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This produce listing has expired and can no longer be ordered.",
            )

    # Atomic decrement with concurrency guard
    rows = (
        db.query(Product)
        .filter(
            Product.id == req.product_id,
            Product.is_active.is_(True),
            Product.quantity >= req.quantity,
        )
        .update({Product.quantity: Product.quantity - req.quantity}, synchronize_session="fetch")
    )
    if rows == 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Insufficient available product quantity or listing is no longer active.",
        )

    calculated_total = round(Decimal(str(req.quantity)) * Decimal(str(product.price_per_unit)), 2)

    order = Order(
        buyer_id=current_user.id,
        farmer_id=product.farmer_id,
        product_id=product.id,
        product_name=product.name,
        quantity=req.quantity,
        unit=product.unit,
        price_per_unit=product.price_per_unit,
        total_amount=calculated_total,
        delivery_address=req.delivery_address,
        notes=req.notes,
    )
    db.add(order)
    db.commit()
    db.refresh(order)
    try:
        alert_service.dispatch_order_alert(db, order, event="created")
    except Exception:
        logger.exception("Failed to dispatch order created alert for order_id=%s", order.id)
    return _to_response(order, db)


@router.get("", response_model=list[OrderResponse])
def list_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List orders belonging to the current buyer or farmer."""
    query = db.query(Order).filter(
        (Order.buyer_id == current_user.id) | (Order.farmer_id == current_user.id)
    )
    orders = query.order_by(Order.created_at.desc()).all()
    return [_to_response(order, db) for order in orders]


@router.get("/{order_id}", response_model=OrderResponse)
def get_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return order details and its fulfillment tracking timeline."""
    return _to_response(_get_order_for_user(order_id, current_user, db), db)


@router.put("/{order_id}/status", response_model=OrderResponse)
def update_order_status(
    order_id: int,
    req: OrderStatusUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Advance an order through the farmer-controlled fulfillment lifecycle."""
    _require_role(current_user, UserRole.FARMER)
    order = _get_order_for_user(order_id, current_user, db)
    # Require that the user is the actual seller of this product
    if current_user.role != UserRole.ADMIN and order.farmer_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the seller of this product can update order fulfillment status.",
        )

    if order.status == OrderStatus.CANCELLED or req.status == OrderStatus.CANCELLED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cancelled orders cannot change status")
    if req.status not in _STATUS_SEQUENCE or _STATUS_SEQUENCE.index(req.status) != _STATUS_SEQUENCE.index(order.status) + 1:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Invalid order status transition")

    if order.status == OrderStatus.PENDING:
        authorized_payment = (
            db.query(Payment)
            .filter(
                Payment.order_id == order.id,
                (Payment.status == PaymentStatus.SUCCESS)
                | (
                    (Payment.status == PaymentStatus.PENDING)
                    & (Payment.razorpay_payment_id == "pay_cod_pending_collection")
                ),
            )
            .first()
        )
        if not authorized_payment:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Order cannot be confirmed until payment is verified or COD is selected.",
            )

    now = datetime.now(timezone.utc)
    order.status = req.status
    if req.status == OrderStatus.CONFIRMED:
        order.confirmed_at = now
    elif req.status == OrderStatus.SHIPPED:
        order.shipped_at = now
    elif req.status == OrderStatus.DELIVERED:
        order.delivered_at = now
        # When order is delivered, cash is collected for COD payments
        cod_payment = (
            db.query(Payment)
            .filter(
                Payment.order_id == order.id,
                Payment.status == PaymentStatus.PENDING,
                Payment.razorpay_payment_id == "pay_cod_pending_collection",
            )
            .first()
        )
        if cod_payment:
            cod_payment.status = PaymentStatus.SUCCESS
            cod_payment.updated_at = now
    db.commit()
    db.refresh(order)
    try:
        alert_service.dispatch_order_alert(db, order, event=f"status_{req.status.value.lower()}")
    except Exception:
        logger.exception("Failed to dispatch order status alert for order_id=%s status=%s", order.id, req.status.value)
    return _to_response(order, db)


@router.post("/{order_id}/cancel", response_model=OrderResponse)
def cancel_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cancel a pending order (owning buyer or seller) and return its quantity to the listing."""
    order = _get_order_for_user(order_id, current_user, db)
    if current_user.role != UserRole.ADMIN and current_user.id not in (order.buyer_id, order.farmer_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the buyer or seller of this order can cancel it.",
        )

    if order.status != OrderStatus.PENDING:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only pending orders can be cancelled")

    # Atomic replenishment back into listing stock
    db.query(Product).filter(Product.id == order.product_id).update(
        {Product.quantity: Product.quantity + order.quantity},
        synchronize_session="fetch",
    )
    order.status = OrderStatus.CANCELLED
    order.cancelled_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(order)
    try:
        alert_service.dispatch_order_alert(db, order, event="cancelled")
    except Exception:
        logger.exception("Failed to dispatch order cancelled alert for order_id=%s", order.id)
    return _to_response(order, db)


@router.get("/{order_id}/invoice")
def get_order_invoice_pdf(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Generates the order receipt PDF for an order."""
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    if current_user.role != UserRole.ADMIN and current_user.id not in (order.buyer_id, order.farmer_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to view or download this invoice.",
        )

    buyer = db.query(User).filter(User.id == order.buyer_id).first()
    farmer = db.query(User).filter(User.id == order.farmer_id).first()

    pdf_bytes = InvoiceGenerator.generate_order_invoice_pdf(
        order=order,
        buyer=buyer,
        farmer=farmer,
    )

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename=AgryKey_Invoice_{order.id}.pdf"
        },
    )
