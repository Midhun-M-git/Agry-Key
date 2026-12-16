"""Multi-sector farm portfolio models (crop land, cattle, poultry, fish ponds)."""

from datetime import datetime
from typing import Any, Optional
import sqlalchemy as sa
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AgriculturalPlot(Base):
    """Crop plot entity capturing acreage, soil type, water source, and optional verified boundary."""
    __tablename__ = "agricultural_plots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    farmer_profile_id: Mapped[int] = mapped_column(ForeignKey("farmer_profiles.id"), index=True, nullable=False)
    plot_name: Mapped[str] = mapped_column(String(50), default="Main Plot")
    acreage: Mapped[float] = mapped_column(Float, nullable=False)
    area_ha: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    area_sq_m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    area_cents: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    perimeter_m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    soil_type: Mapped[str] = mapped_column(String(50), nullable=False)
    water_source: Mapped[str] = mapped_column(String(50), nullable=False)
    latitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    longitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    boundary_geojson: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    measurement_method: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    measurement_source: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    measured_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    gps_accuracy_metadata: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    calculation_version: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    farmer_confirmed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    farmer_confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    geo_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("geographic_locations.geo_id"), index=True, nullable=True
    )
    official_survey_verified: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sa.false(), nullable=False
    )
    crop_sowed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    current_crop: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    sowed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class LivestockUnit(Base):
    """Livestock production unit (cows, buffaloes, goats, sheep)."""
    __tablename__ = "livestock_units"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    farmer_profile_id: Mapped[int] = mapped_column(ForeignKey("farmer_profiles.id"), index=True, nullable=False)
    animal_type: Mapped[str] = mapped_column(String(50), nullable=False)
    breed: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    head_count: Mapped[int] = mapped_column(Integer, nullable=False)
    purpose: Mapped[str] = mapped_column(String(20), default="DAIRY")


class PoultryUnit(Base):
    """Poultry production unit (hens, ducks)."""
    __tablename__ = "poultry_units"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    farmer_profile_id: Mapped[int] = mapped_column(ForeignKey("farmer_profiles.id"), index=True, nullable=False)
    bird_type: Mapped[str] = mapped_column(String(50), default="Hen")
    bird_count: Mapped[int] = mapped_column(Integer, nullable=False)
    purpose: Mapped[str] = mapped_column(String(20), default="EGGS")


class AquacultureUnit(Base):
    """Aquaculture pond production unit (freshwater/brackish fish farming)."""
    __tablename__ = "aquaculture_units"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    farmer_profile_id: Mapped[int] = mapped_column(ForeignKey("farmer_profiles.id"), index=True, nullable=False)
    pond_name: Mapped[str] = mapped_column(String(50), default="Pond 1")
    pond_size_acres: Mapped[float] = mapped_column(Float, nullable=False)
    fish_species: Mapped[str] = mapped_column(String(100), nullable=False)
    water_type: Mapped[str] = mapped_column(String(20), default="FRESHWATER")
