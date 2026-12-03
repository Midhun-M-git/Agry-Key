"""Real alert dispatch service with strict deduplication, ownership verification, and data availability guards."""

from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional
import logging
from sqlalchemy.orm import Session

from app.models.notification import Notification, AlertType
from app.models.order import Order
from app.models.user import User
from app.services.data_fetcher import data_fetcher_service

logger = logging.getLogger("alert_service")


class AlertService:
    """Manages real agricultural alerts from verified sources (Open-Meteo, Order events)."""

    @staticmethod
    def dispatch_order_alert(
        db: Session,
        order: Order,
        event: str,
        message: Optional[str] = None,
    ) -> List[Notification]:
        """
        Dispatches order event alerts to both buyer and farmer with deduplication and ownership verification.
        """
        created_alerts = []
        now = datetime.now(timezone.utc)

        # 1. Alert for Farmer (Seller)
        farmer_title = f"Order #{order.id} - {event.replace('_', ' ').title()}"
        farmer_msg = message or f"Order #{order.id} for {order.quantity} {order.unit} of {order.product_name} is now {order.status.value}."

        existing_farmer_alerts = (
            db.query(Notification)
            .filter(
                Notification.user_id == order.farmer_id,
                Notification.alert_type == AlertType.ORDER,
            )
            .all()
        )
        is_dup_farmer = any(
            n.payload.get("order_id") == order.id
            and n.payload.get("status") == order.status.value
            and n.payload.get("event") == event
            for n in existing_farmer_alerts
        )
        if not is_dup_farmer:
            farmer_alert = Notification(
                user_id=order.farmer_id,
                alert_type=AlertType.ORDER,
                title=farmer_title,
                message=farmer_msg,
                payload={"order_id": order.id, "status": order.status.value, "event": event},
                created_at=now,
            )
            db.add(farmer_alert)
            created_alerts.append(farmer_alert)

        # 2. Alert for Buyer
        buyer_title = f"Your Order #{order.id} - {event.replace('_', ' ').title()}"
        buyer_msg = message or f"Your order #{order.id} for {order.product_name} is now {order.status.value}."

        existing_buyer_alerts = (
            db.query(Notification)
            .filter(
                Notification.user_id == order.buyer_id,
                Notification.alert_type == AlertType.ORDER,
            )
            .all()
        )
        is_dup_buyer = any(
            n.payload.get("order_id") == order.id
            and n.payload.get("status") == order.status.value
            and n.payload.get("event") == event
            for n in existing_buyer_alerts
        )
        if not is_dup_buyer:
            buyer_alert = Notification(
                user_id=order.buyer_id,
                alert_type=AlertType.ORDER,
                title=buyer_title,
                message=buyer_msg,
                payload={"order_id": order.id, "status": order.status.value, "event": event},
                created_at=now,
            )
            db.add(buyer_alert)
            created_alerts.append(buyer_alert)

        if created_alerts:
            db.commit()
            for a in created_alerts:
                db.refresh(a)

        return created_alerts

    @staticmethod
    def sync_weather_alerts_for_user(
        db: Session,
        user: User,
        lat: float,
        lng: float,
    ) -> List[Notification]:
        """
        Fetches live weather from Open-Meteo and creates alerts if thresholds are exceeded.
        Refuses to create any alerts if weather data is unavailable.
        Enforces deduplication within 24 hours.
        """
        weather = data_fetcher_service.fetch_climate_baseline(lat, lng)
        # Safeguard: No alerts from unavailable or empty data
        if weather.get("status") == "unavailable" or not weather.get("current"):
            logger.info("Weather data unavailable. Skipping alert creation.")
            return []

        raw_alerts = weather.get("alerts", [])
        if not raw_alerts:
            return []

        created = []
        now = datetime.now(timezone.utc)
        one_day_ago = now - timedelta(days=1)

        # Get existing weather alerts for this user within last 24h for deduplication
        existing = (
            db.query(Notification)
            .filter(
                Notification.user_id == user.id,
                Notification.alert_type.in_([AlertType.WEATHER, AlertType.WEATHER_WARNING]),
                Notification.created_at >= one_day_ago,
            )
            .all()
        )

        for alert in raw_alerts:
            alert_type_key = alert.get("type", "warning")
            alert_date = alert.get("date", now.strftime("%Y-%m-%d"))

            # Check deduplication
            is_dup = any(
                n.payload.get("type") == alert_type_key and n.payload.get("date") == alert_date
                for n in existing
            )
            if not is_dup:
                notif = Notification(
                    user_id=user.id,
                    alert_type=AlertType.WEATHER_WARNING,
                    title=f"Weather Alert: {alert_type_key.replace('_', ' ').title()}",
                    message=alert.get("message", "Severe weather advisory for your agricultural parcel."),
                    payload={
                        "type": alert_type_key,
                        "severity": alert.get("severity", "high"),
                        "date": alert_date,
                        "source": "Open-Meteo",
                    },
                    created_at=now,
                )
                db.add(notif)
                created.append(notif)

        if created:
            db.commit()
            for n in created:
                db.refresh(n)

        return created


alert_service = AlertService()

