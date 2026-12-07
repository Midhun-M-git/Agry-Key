"""Geographic master data model for verified administrative hierarchy and boundaries."""

from datetime import datetime, timezone
from typing import Any, List, Optional
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class GeographicLocation(Base):
    """Authoritative administrative geography node (state -> district -> block/taluk -> panchayat/municipality -> village)."""

    __tablename__ = "geographic_locations"
    __table_args__ = (
        Index("ix_geo_state_district_type", "state", "district", "geo_type"),
        Index("ix_geo_normalized_type", "normalized_name", "geo_type"),
    )

    geo_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    official_name: Mapped[str] = mapped_column(String(120), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    aliases: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    geo_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    parent_geo_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("geographic_locations.geo_id"), index=True, nullable=True
    )
    official_admin_code: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    state: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    district: Mapped[Optional[str]] = mapped_column(String(60), index=True, nullable=True)
    centroid_lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    centroid_lon: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    boundary_geojson: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    boundary_source: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    boundary_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), default="VERIFIED", nullable=False)
    source_reference: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
