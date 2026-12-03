"""Tests for Section 1 deployed safety guards, Render startup checks, and tester allowlist."""

import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import Settings, settings
from app.core.database import SessionLocal, Base, engine
from app.main import app, lifespan
from app.models.scheme import Scheme
from app.models.user import User, OTPRecord
from app.routers.auth import reset_otp_rate_limiters


@pytest.fixture(autouse=True)
def clean_state():
    reset_otp_rate_limiters()
    yield
    reset_otp_rate_limiters()


def test_render_development_refuses_to_start(monkeypatch):
    """If process detects it is running on Render (RENDER env var present) and ENVIRONMENT is development/test, refuse to start."""
    monkeypatch.setenv("RENDER", "true")
    # 1. Config validation must reject Render + development
    with pytest.raises(ValueError, match="Deployed services on Render cannot run with ENVIRONMENT='development'"):
        Settings(
            ENVIRONMENT="development",
            SECRET_KEY="a" * 64,
            DATABASE_URL="sqlite:///:memory:",
        )

    # 2. Config validation must reject Render + test
    with pytest.raises(ValueError, match="Deployed services on Render cannot run with ENVIRONMENT='test'"):
        Settings(
            ENVIRONMENT="test",
            SECRET_KEY="a" * 64,
            DATABASE_URL="sqlite:///:memory:",
        )


def test_non_allowlisted_number_cannot_login_with_test_code(monkeypatch):
    """A non-allowlisted number gets HTTP 503 'SMS login not available yet' and cannot log in with test code."""
    tester_number = "+919876543210"
    non_tester_number = "+919811122233"
    test_code = "789012"

    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "DEVELOPER_AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "TEST_LOGIN_NUMBERS", tester_number)
    monkeypatch.setattr(settings, "TEST_LOGIN_CODE", test_code)

    client = TestClient(app)

    # 1. Non-tester attempts to request OTP in staging
    resp = client.post("/api/v1/auth/request-otp", json={"phone_number": non_tester_number})
    assert resp.status_code == 503
    assert resp.json()["detail"] == "SMS login not available yet."

    # 2. Non-tester attempts to verify test code directly
    verify_resp = client.post(
        "/api/v1/auth/verify-otp",
        json={"phone_number": non_tester_number, "otp": test_code},
    )
    # No active OTP found or invalid code
    assert verify_resp.status_code == 400


def test_allowlisted_number_can_login_in_staging_but_not_production(monkeypatch):
    """An allowlisted number can log in in staging, but is rejected in production."""
    tester_number = "+919876543210"
    test_code = "654321"

    # --- PART A: STAGING (Allowed only when DEVELOPER_AUTH_ENABLED=True) ---
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "DEVELOPER_AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "TEST_LOGIN_NUMBERS", tester_number)
    monkeypatch.setattr(settings, "TEST_LOGIN_CODE", test_code)

    client = TestClient(app)

    # Request OTP for allowlisted tester
    req_resp = client.post("/api/v1/auth/request-otp", json={"phone_number": tester_number})
    assert req_resp.status_code == 200
    assert req_resp.json()["status"] == "success"

    # Verify with test code
    verify_resp = client.post(
        "/api/v1/auth/verify-otp",
        json={"phone_number": tester_number, "otp": test_code},
    )
    assert verify_resp.status_code == 200
    auth_data = verify_resp.json()
    assert auth_data["access_token"] != ""
    assert auth_data["user"]["phone_number"] == tester_number

    # --- PART B: PRODUCTION (Rejected) ---
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "TEST_LOGIN_NUMBERS", tester_number)
    monkeypatch.setattr(settings, "TEST_LOGIN_CODE", test_code)

    # In production, requesting OTP does not use test code path, and verify rejects test code
    prod_verify_resp = client.post(
        "/api/v1/auth/verify-otp",
        json={"phone_number": tester_number, "otp": test_code},
    )
    # Verification with test code MUST fail in production
    assert prod_verify_resp.status_code == 400


@pytest.mark.anyio
async def test_no_seeding_happens_at_startup():
    """Confirms no schemes or demo rows are seeded into the database during startup lifespan."""
    db = SessionLocal()
    # Delete any existing schemes for this test
    db.query(Scheme).delete()
    db.commit()
    count_before = db.query(Scheme).count()
    assert count_before == 0
    db.close()

    # Run lifespan
    async with lifespan(app):
        pass

    db = SessionLocal()
    count_after = db.query(Scheme).count()
    db.close()

    # Confirms no automatic scheme or demo seeding happened during lifespan
    assert count_after == 0


def test_deployed_cors_origins_wildcard_forbidden():
    """In staging/production, CORS_ORIGINS cannot be '*' (wildcard); explicit origins required."""
    with pytest.raises(ValueError, match="Wildcard CORS"):
        Settings(
            ENVIRONMENT="staging",
            ALLOW_MOCK_PAYMENT=False,
            OTP_PROVIDER="twilio",
            TWILIO_ACCOUNT_SID="test_only_twilio_account_sid",
            TWILIO_AUTH_TOKEN="auth_token_mock_12345678",
            SECRET_KEY="b" * 64,
            CORS_ORIGINS="*",
            DATABASE_URL="sqlite:///:memory:",
        )

    # Explicit origins must succeed
    cfg = Settings(
        ENVIRONMENT="staging",
        ALLOW_MOCK_PAYMENT=False,
        OTP_PROVIDER="twilio",
        TWILIO_ACCOUNT_SID="test_only_twilio_account_sid",
        TWILIO_AUTH_TOKEN="auth_token_mock_12345678",
        SECRET_KEY="c" * 64,
        CORS_ORIGINS="https://agry-key.onrender.com,https://agrykey.web.app",
        DATABASE_URL="sqlite:///:memory:",
    )
    assert cfg.CORS_ORIGINS == ["https://agry-key.onrender.com", "https://agrykey.web.app"]


def test_staging_rejects_developer_auth_when_flag_false(monkeypatch):
    """Staging must reject developer OTP auth and require real SMS config when DEVELOPER_AUTH_ENABLED=false."""
    with pytest.raises(ValueError, match="Twilio credentials"):
        Settings(
            ENVIRONMENT="staging",
            ALLOW_MOCK_PAYMENT=False,
            DEVELOPER_AUTH_ENABLED=False,
            OTP_PROVIDER="twilio",
            TEST_LOGIN_NUMBERS="+919876543210",
            TEST_LOGIN_CODE="654321",
            CORS_ORIGINS="https://agrykey.web.app",
            SECRET_KEY="d" * 64,
            DATABASE_URL="sqlite:///:memory:",
        )

    tester_number = "+919876543211"
    test_code = "654321"
    dispatched = []

    class CaptureSMSProvider:
        async def send_otp(self, phone: str, otp: str) -> bool:
            dispatched.append((phone, otp))
            return True

    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "DEVELOPER_AUTH_ENABLED", False)
    monkeypatch.setattr(settings, "TEST_LOGIN_NUMBERS", tester_number)
    monkeypatch.setattr(settings, "TEST_LOGIN_CODE", test_code)
    monkeypatch.setattr("app.routers.auth.get_otp_provider", lambda: CaptureSMSProvider())
    monkeypatch.setattr("app.routers.auth.generate_otp_code", lambda: "738291")

    client = TestClient(app)
    req_resp = client.post("/api/v1/auth/request-otp", json={"phone_number": tester_number})
    assert req_resp.status_code == 200
    assert dispatched == [(tester_number, "738291")]

    # Submitting TEST_LOGIN_CODE must be rejected in staging when DEVELOPER_AUTH_ENABLED=False
    bad_verify = client.post(
        "/api/v1/auth/verify-otp",
        json={"phone_number": tester_number, "otp": test_code},
    )
    assert bad_verify.status_code == 400


def test_staging_uses_real_provider_when_developer_auth_disabled(monkeypatch):
    """When DEVELOPER_AUTH_ENABLED=false in staging, real OTP provider path runs and never fakes failures."""
    class FailingSMSProvider:
        async def send_otp(self, phone: str, otp: str) -> bool:
            return False

    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "DEVELOPER_AUTH_ENABLED", False)
    monkeypatch.setattr(settings, "TEST_LOGIN_NUMBERS", "+919876543212")
    monkeypatch.setattr(settings, "TEST_LOGIN_CODE", "654321")
    monkeypatch.setattr("app.routers.auth.get_otp_provider", lambda: FailingSMSProvider())

    client = TestClient(app)
    resp = client.post("/api/v1/auth/request-otp", json={"phone_number": "+919876543212"})
    assert resp.status_code == 502
    assert "Failed to send verification SMS" in resp.json()["detail"]
