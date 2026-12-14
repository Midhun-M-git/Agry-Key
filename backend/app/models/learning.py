"""PostgreSQL is the authority for model state, event IDs and outcomes."""
from datetime import datetime, timezone
from sqlalchemy import JSON, DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class OnlineModel(Base):
    __tablename__ = "agrykey_online_models"
    scope: Mapped[str] = mapped_column(String(220), primary_key=True)
    state: Mapped[dict] = mapped_column(JSON, nullable=False)


class LearningObservation(Base):
    __tablename__ = "agrykey_learning_observations"
    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    scope: Mapped[str] = mapped_column(String(220), index=True, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    prediction_before: Mapped[float | None] = mapped_column(Float, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=lambda: datetime.now(timezone.utc))
