"""Phase 2 Market Price Forecasting Model Registry and Prediction History Models."""

from datetime import date, datetime, timezone
from decimal import Decimal
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ForecastModelVersion(Base):
    """Stores versioned model training metadata, walk-forward backtest metrics, and validation gate status."""
    __tablename__ = "forecast_model_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    matured_forecasts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    observed_mae: Mapped[float | None] = mapped_column(Float, nullable=True)
    model_name: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    commodity_name: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    district: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    market_name: Mapped[str] = mapped_column(String(100), default="ALL", index=True)
    price_unit: Mapped[str] = mapped_column(String(20), default="quintal")
    frequency: Mapped[str] = mapped_column(String(16), default="monthly", index=True)
    horizon: Mapped[int] = mapped_column(Integer, default=1, index=True)

    training_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    training_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    training_dataset_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    observation_count: Mapped[int] = mapped_column(Integer, default=0)

    features_used_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    training_parameters_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    validation_method: Mapped[str] = mapped_column(String(64), default="chronological_walk_forward")
    backtest_folds: Mapped[int] = mapped_column(Integer, default=0)

    mae: Mapped[float | None] = mapped_column(Float, nullable=True)
    rmse: Mapped[float | None] = mapped_column(Float, nullable=True)
    mape: Mapped[float | None] = mapped_column(Float, nullable=True)
    smape: Mapped[float | None] = mapped_column(Float, nullable=True)
    bias: Mapped[float | None] = mapped_column(Float, nullable=True)
    directional_accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    interval_coverage: Mapped[float | None] = mapped_column(Float, nullable=True)

    baseline_mae: Mapped[float | None] = mapped_column(Float, nullable=True)
    baseline_rmse: Mapped[float | None] = mapped_column(Float, nullable=True)

    passed_validation_gate: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    gate_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    deployment_status: Mapped[str] = mapped_column(String(24), default="CANDIDATE", index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class PriceForecastHistory(Base):
    """Stores generated harvest-horizon forecasts, uncertainty bounds, and observed outcomes."""
    __tablename__ = "price_forecast_history"
    __table_args__ = (
        CheckConstraint(
            "(actual_price IS NULL AND actual_evaluation_version IS NULL) OR "
            "(actual_price IS NOT NULL AND actual_evaluation_version IS NOT NULL)",
            name="ck_price_forecast_actual_evaluation_pair",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    model_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("forecast_model_versions.id"), index=True, nullable=True
    )
    commodity_name: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    district: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    market_name: Mapped[str] = mapped_column(String(100), default="ALL")
    price_unit: Mapped[str] = mapped_column(String(20), default="quintal")
    frequency: Mapped[str] = mapped_column(String(16), default="monthly")
    horizon: Mapped[int] = mapped_column(Integer, default=1)

    origin_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    target_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)

    expected_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    lower_prediction_bound: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    upper_prediction_bound: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    confidence_level: Mapped[float] = mapped_column(Float, default=0.80)
    actual_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    actual_evaluation_version: Mapped[str | None] = mapped_column(String(32), nullable=True)

    data_quality: Mapped[str] = mapped_column(String(24), default="UNAVAILABLE", index=True)
    status: Mapped[str] = mapped_column(String(24), default="UNAVAILABLE", index=True)
    limitations_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

