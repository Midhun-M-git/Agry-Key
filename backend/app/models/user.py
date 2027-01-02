"""User accounts, farmer profiles, and mobile OTP authentication models."""

from datetime import datetime, timezone
import enum
from typing import Optional, List
from sqlalchemy import CheckConstraint, Boolean, DateTime, Enum, ForeignKey, Integer, String, Float
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class UserRole(str, enum.Enum):
    """Supported platform user roles."""
    FARMER = "FARMER"
    BUYER = "BUYER"
    ADMIN = "ADMIN"


class User(Base):
    """Core user authentication and account model."""
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    __table_args__ = (
        CheckConstraint("phone_number IS NOT NULL OR google_subject IS NOT NULL", name="ck_users_identity"),
    )
    phone_number: Mapped[Optional[str]] = mapped_column(String(20), unique=True, index=True, nullable=True)
    google_subject: Mapped[Optional[str]] = mapped_column(String(255), unique=True, index=True, nullable=True)
    hashed_password: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    full_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), default=UserRole.FARMER, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    preferred_language: Mapped[str] = mapped_column(String(10), default="ta")
    source_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    profile: Mapped[Optional["FarmerProfile"]] = relationship("FarmerProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")


class FarmerProfile(Base):
    """Top-level farmer profile linking geographic location and voice preferences."""
    __tablename__ = "farmer_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, nullable=False)
    state: Mapped[str] = mapped_column(String(50), nullable=False)
    district: Mapped[str] = mapped_column(String(50), nullable=False)
    sub_district: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    village: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    latitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    longitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    voice_preference: Mapped[bool] = mapped_column(Boolean, default=True)

    user: Mapped["User"] = relationship("User", back_populates="profile")
    plots: Mapped[List["AgriculturalPlot"]] = relationship("AgriculturalPlot", cascade="all, delete-orphan", lazy="select")
    livestock: Mapped[List["LivestockUnit"]] = relationship("LivestockUnit", cascade="all, delete-orphan", lazy="select")
    poultry: Mapped[List["PoultryUnit"]] = relationship("PoultryUnit", cascade="all, delete-orphan", lazy="select")
    aquaculture: Mapped[List["AquacultureUnit"]] = relationship("AquacultureUnit", cascade="all, delete-orphan", lazy="select")


class OTPRecord(Base):
    """One-time password dispatch and verification log."""
    __tablename__ = "otp_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    phone_number: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    otp_code: Mapped[str] = mapped_column(String(64), nullable=False)  # Stores SHA-256 hash of OTP
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
