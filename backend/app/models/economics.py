"""Official primary source economic indexes.

All data in these tables is fetched and verified by the Data Checker Agent (Phase 4)
from official government primary sources. No data is hardcoded here.

Sources:
- Fertilizer MRP      → mFMS Portal (Ministry of Chemicals & Fertilizers)
- Fuel rates          → PPAC Portal (Petroleum Planning & Analysis Cell)
- Feed prices         → NDDB, NFDB, KEPCO, State Poultry Boards
- Labour rates        → State Labour Department / dated rural employment notifications
- Electricity tariffs → State Electricity Regulatory Commissions (SERC)
- Transport costs     → PPAC fuel rates × distance model
- Market prices       → Agmarknet APMC, NDDB, Matsyafed, State Fisheries Boards
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from sqlalchemy import CheckConstraint, func, Boolean, Date, DateTime, Float, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class DistrictMarketReport(Base):
    """Bounded public display cache, kept out of training and profit calculations."""
    __tablename__ = "district_market_reports"

    state: Mapped[str] = mapped_column(Text, primary_key=True)
    district: Mapped[str] = mapped_column(Text, primary_key=True)
    latest: Mapped[date] = mapped_column(Date, nullable=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    markets: Mapped[int] = mapped_column(Integer, nullable=False)
    commodities: Mapped[int] = mapped_column(Integer, nullable=False)
    quotes: Mapped[int] = mapped_column(Integer, nullable=False)
    rows_json: Mapped[str] = mapped_column(Text, nullable=False)


class FertilizerPriceIndex(Base):
    """Official mFMS manufacturer MRP price index for fertilizers (national MRP, state subsidy offsets vary)."""
    __tablename__ = "fertilizer_price_index"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    fertilizer_type: Mapped[str] = mapped_column(String(50), nullable=False)
    bag_weight_kg: Mapped[float] = mapped_column(Float, default=45.0)
    official_mrp_per_bag: Mapped[float] = mapped_column(Float, nullable=False)
    state: Mapped[str] = mapped_column(String(50), nullable=True)
    state_subsidy_offset: Mapped[float] = mapped_column(Float, default=0.0)
    effective_price_per_bag: Mapped[float] = mapped_column(Float, nullable=False)
    official_source: Mapped[str] = mapped_column(String(100), default="mFMS Portal")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class FuelPriceIndex(Base):
    """Official PPAC district-level diesel and petrol retail rates (varies by state tax structure)."""
    __tablename__ = "fuel_price_index"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    state: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    district: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    diesel_rate_per_liter: Mapped[float] = mapped_column(Float, nullable=False)
    petrol_rate_per_liter: Mapped[float] = mapped_column(Float, nullable=False)
    effective_date: Mapped[date | None] = mapped_column(Date, index=True, nullable=True)
    official_source: Mapped[str] = mapped_column(String(100), default="PPAC Portal")
    source_record_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    data_quality: Mapped[str] = mapped_column(String(24), default="HISTORICAL", index=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(128), unique=True, index=True, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class FeedPriceIndex(Base):
    """Official livestock, poultry, and aquaculture feed price index per state."""
    __tablename__ = "feed_price_index"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    state: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    sector: Mapped[str] = mapped_column(String(20), nullable=False)
    feed_name: Mapped[str] = mapped_column(String(50), nullable=False)
    official_price_per_kg: Mapped[float] = mapped_column(Float, nullable=False)
    official_source: Mapped[str] = mapped_column(String(100), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class LabourRateIndex(Base):
    """Task rates with distinct statutory and negotiated provenance."""
    __tablename__ = "labour_rate_index"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    state: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    district: Mapped[str] = mapped_column(String(50), index=True, nullable=True)
    labour_type: Mapped[str] = mapped_column(String(50), nullable=False)
    rate_per_day_inr: Mapped[float | None] = mapped_column(Float)
    rate_per_hour_inr: Mapped[float | None] = mapped_column(Float)
    classification: Mapped[str | None] = mapped_column(String(40))
    notification: Mapped[str | None] = mapped_column(String(100))
    effective_from: Mapped[date | None] = mapped_column(Date)
    floor_key: Mapped[str | None] = mapped_column(String(128), unique=True)
    season: Mapped[str] = mapped_column(String(20), nullable=True)
    official_source: Mapped[str] = mapped_column(String(100), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class ElectricityTariffIndex(Base):
    """State Electricity Regulatory Commission (SERC) agricultural pump tariff per unit."""
    __tablename__ = "electricity_tariff_index"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    state: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    consumer_category: Mapped[str] = mapped_column(String(50), nullable=False)
    rate_per_unit_inr: Mapped[float] = mapped_column(Float, nullable=False)
    official_source: Mapped[str] = mapped_column(String(100), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class TransportCostIndex(Base):
    """District-to-mandi transport cost model derived from fuel rates and distance bands."""
    __tablename__ = "transport_cost_index"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    from_district: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    to_mandi: Mapped[str] = mapped_column(String(100), nullable=False)
    distance_km: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_cost_per_quintal_inr: Mapped[float] = mapped_column(Float, nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(30), default="MINI_TRUCK")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class MarketPriceTrend(Base):
    """Append-oriented historical and live verified produce market prices from official mandis."""
    __tablename__ = "market_price_trends"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    commodity_name: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    sector: Mapped[str] = mapped_column(String(20), nullable=False)
    state: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    district: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    mandi_name: Mapped[str] = mapped_column(String(100), nullable=False)
    variety: Mapped[str | None] = mapped_column(String(100), nullable=True)
    grade: Mapped[str | None] = mapped_column(String(50), nullable=True)
    arrival_date: Mapped[date | None] = mapped_column(Date, index=True, nullable=True)
    observation_date: Mapped[date | None] = mapped_column(Date, index=True, nullable=True)
    arrival_quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    arrival_unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    modal_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    min_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    max_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    price_unit: Mapped[str] = mapped_column(String(20), default="quintal")
    official_source: Mapped[str] = mapped_column(String(120), nullable=False)
    source_id: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    data_quality: Mapped[str] = mapped_column(String(24), default="HISTORICAL", index=True)
    validation_status: Mapped[str] = mapped_column(String(20), default="VALID", index=True)
    validation_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_live: Mapped[bool] = mapped_column(Boolean, default=False)
    dedupe_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True, index=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class MarketPriceRawRecord(Base):
    """Raw unmodified source payload archive for auditability and reprocessing."""
    __tablename__ = "market_price_raw_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    source_name: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(100), index=True, nullable=True)
    record_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    raw_payload: Mapped[str] = mapped_column(Text, nullable=False)
    processing_status: Mapped[str] = mapped_column(String(24), default="PROCESSED", index=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class CultivationCostRecord(Base):
    """Append-oriented historical cultivation cost observations with strict unit & quality provenance."""
    __tablename__ = "cultivation_cost_records"
    __table_args__ = (CheckConstraint(
        "effective_to IS NULL OR effective_to >= COALESCE(effective_from, effective_date)",
        name="ck_cost_effective_window",
    ),)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)

    @classmethod
    def active_on(cls, day: date):
        return (
            (func.coalesce(cls.effective_from, cls.effective_date) <= day)
            & (cls.effective_to.is_(None) | (cls.effective_to >= day))
            & (cls.validation_status == "VALID")
        )


    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    crop: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    cost_category: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    district: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    season: Mapped[str | None] = mapped_column(String(40), index=True, nullable=True)
    effective_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    source: Mapped[str] = mapped_column(String(150), nullable=False)
    data_quality: Mapped[str] = mapped_column(String(24), default="HISTORICAL", index=True)
    validation_status: Mapped[str] = mapped_column(String(20), default="VALID", index=True)
    validation_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class CropSuitability(Base):
    """Crop agro-climatic suitability parameters based on soil, water, and region."""
    __tablename__ = "crop_suitability"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    crop_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    district: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    soil_type: Mapped[str] = mapped_column(String(50), nullable=False)
    water_source: Mapped[str] = mapped_column(String(50), nullable=False)
    min_ph: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    max_ph: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    growing_season: Mapped[str | None] = mapped_column(String(50), nullable=True)
    source_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class CropCost(Base):
    """Crop input costs, labor, and expected yields per acre with source attribution."""
    __tablename__ = "crop_costs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    crop_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    district: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    seed_cost_per_acre: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal('0.00'), nullable=False)
    fertilizer_cost_per_acre: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal('0.00'), nullable=False)
    labor_cost_per_acre: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal('0.00'), nullable=False)
    irrigation_cost_per_acre: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal('0.00'), nullable=False)
    expected_yield_quintals_per_acre: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal('0.00'), nullable=False)
    source_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_updated: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class DistrictCropProduction(Base):
    """Official government district-season-year crop area, production, and yield statistics."""
    __tablename__ = "district_crop_productions"
    __table_args__ = (
        Index("ix_crop_prod_crop_dist_year", "crop_name", "district", "agricultural_year"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    state: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    district: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    crop_name: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    season: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    agricultural_year: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    cultivated_area_ha: Mapped[float] = mapped_column(Float, nullable=False)
    production_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    reported_yield_t_ha: Mapped[float | None] = mapped_column(Float, nullable=True)
    calculated_yield_t_ha: Mapped[float] = mapped_column(Float, nullable=False)
    yield_unit: Mapped[str] = mapped_column(String(32), default="tonnes/hectare", nullable=False)
    official_source: Mapped[str] = mapped_column(String(150), index=True, nullable=False)
    source_record_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    publication_date: Mapped[date | None] = mapped_column(Date, index=True, nullable=True)
    data_quality: Mapped[str] = mapped_column(String(24), default="HISTORICAL", index=True, nullable=False)
    validation_status: Mapped[str] = mapped_column(String(20), default="VALID", index=True, nullable=False)
    validation_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
