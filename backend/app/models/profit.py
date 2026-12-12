"""Profit Intelligence persistence models.

Stores immutable prediction snapshots, farmer-recorded actual outcomes, and
privacy-aware regional crop intentions. Historical predictions are never
rewritten when models or inputs change.
"""

from datetime import date, datetime, timezone
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ProfitPrediction(Base):
    """Immutable snapshot of a farm-level profit-intelligence prediction run."""

    __tablename__ = "profit_predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    farmer_profile_id: Mapped[int] = mapped_column(
        ForeignKey("farmer_profiles.id"), index=True, nullable=False
    )
    plot_id: Mapped[int | None] = mapped_column(
        ForeignKey("agricultural_plots.id"), index=True, nullable=True
    )
    planting_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    season: Mapped[str | None] = mapped_column(String(40), nullable=True)
    area_value: Mapped[float] = mapped_column(Float, nullable=False)
    area_unit: Mapped[str] = mapped_column(String(16), default="acres", nullable=False)
    budget_inr: Mapped[float | None] = mapped_column(Numeric(14, 2), nullable=True)
    risk_tolerance: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # Full request inputs (geography, soil, water, costs, preferences) for
    # reproducibility; never mutated after insert.
    request_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    # Full per-crop comparison payload plus recommendation summary.
    results_json: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_crop_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="COMPLETED", index=True)
    model_note: Mapped[str | None] = mapped_column(String(160), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )


class FarmerCropOutcome(Base):
    """Farmer-recorded actual cultivation/sale outcome linked to a prediction."""

    __tablename__ = "farmer_crop_outcomes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    prediction_id: Mapped[int | None] = mapped_column(
        ForeignKey("profit_predictions.id"), index=True, nullable=True
    )
    farmer_profile_id: Mapped[int] = mapped_column(
        ForeignKey("farmer_profiles.id"), index=True, nullable=False
    )
    crop_name: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    plot_id: Mapped[int | None] = mapped_column(
        ForeignKey("agricultural_plots.id"), index=True, nullable=True
    )
    # Actuals: yield, marketable qty, selling prices/dates, expenses, revenue.
    actuals_json: Mapped[str] = mapped_column(Text, nullable=False)
    # Validation: SUBMITTED -> VALIDATED, or ANOMALY when implausible.
    validation_status: Mapped[str] = mapped_column(String(24), default="SUBMITTED", index=True)
    validation_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )


class RegionalCropIntention(Base):
    """Privacy-aware declared crop intention used only for aggregated supply
    statistics. One row per farmer/crop/district/season; individual rows are
    never exposed through the API — only aggregates above a minimum count."""

    __tablename__ = "regional_crop_intentions"
    __table_args__ = (
        UniqueConstraint(
            "farmer_profile_id",
            "crop_id",
            "district",
            "season",
            name="uq_regional_crop_intention",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    farmer_profile_id: Mapped[int] = mapped_column(
        ForeignKey("farmer_profiles.id"), index=True, nullable=False
    )
    plot_id: Mapped[int | None] = mapped_column(
        ForeignKey("agricultural_plots.id"), nullable=True
    )
    crop_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    crop_name: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[str | None] = mapped_column(String(60), nullable=True)
    district: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    season: Mapped[str] = mapped_column(String(40), default="", index=True)
    area_ha: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_harvest_window: Mapped[str | None] = mapped_column(String(120), nullable=True)
    declared_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
