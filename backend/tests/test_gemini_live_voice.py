"""Mocked unit and API tests for secure Gemini Live voice provisioning and tools."""

from datetime import datetime, timedelta, timezone
import logging
import uuid

import httpx
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import create_access_token
from app.main import app
from app.models.user import User, UserRole
from app.services.gemini_live_service import (
    GEMINI_AUTH_TOKENS_URL,
    LiveVoiceError,
    gemini_live_service,
)

client = TestClient(app)


def _create_user(role: UserRole = UserRole.FARMER):
    db = SessionLocal()
    user = User(
        phone_number=f"+9196{uuid.uuid4().int % 10**8:08d}",
        full_name="Live Voice Test User",
        role=role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_access_token(user.id)
    return db, user, {"Authorization": f"Bearer {token}"}


def _mock_async_client(response_json=None, status_code=200, capture=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if capture is not None:
            capture["url"] = str(request.url)
            capture["headers"] = dict(request.headers)
            capture["body"] = request.content.decode("utf-8")
        return httpx.Response(status_code=status_code, json=response_json or {})

    transport = httpx.MockTransport(handler)
    return lambda: httpx.AsyncClient(transport=transport, timeout=8.0)


def test_live_status_disabled_by_default_and_never_exposes_key(monkeypatch):
    gemini_live_service.reset_state_for_tests()
    monkeypatch.setattr(settings, "GEMINI_LIVE_VOICE_ENABLED", False)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "super-secret-live-key-12345")

    db, user, headers = _create_user()
    try:
        assert client.get("/api/v1/voice/live/status").status_code == 401
        resp = client.get("/api/v1/voice/live/status", headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["enabled"] is False
        assert body["available"] is False
        assert body["emotion_detection"] == "omitted"
        assert "super-secret-live-key-12345" not in str(body)
        assert "en-IN" in body["supported_locales"]
        assert "ml-IN" in body["supported_locales"]

        # Feature-flagged off returns 503 on session creation
        sess = client.post("/api/v1/voice/live/session", headers=headers, json={"locale": "en-IN"})
        assert sess.status_code == 503
    finally:
        db.delete(user)
        db.commit()
        db.close()


def test_create_session_enforces_ephemeral_token_ownership_expiry_limits_and_cleanup(monkeypatch, caplog):
    import asyncio

    gemini_live_service.reset_state_for_tests()
    monkeypatch.setattr(settings, "GEMINI_LIVE_VOICE_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "server-only-gemini-key-xyz")
    monkeypatch.setattr(settings, "GEMINI_LIVE_MAX_CONCURRENT_PER_USER", 1)
    monkeypatch.setattr(settings, "GEMINI_LIVE_TOKEN_RATE_LIMIT_PER_WINDOW", 2)

    captured = {}
    with caplog.at_level(logging.DEBUG, logger="gemini_live"):
        session = asyncio.run(
            gemini_live_service.create_session(
                user_id=101,
                locale="ml_IN",
                transport_factory=_mock_async_client(
                    response_json={"name": "auth_tokens/mock-ephemeral-1"},
                    capture=captured,
                ),
            )
        )

    # Permanent key sent only to Google provisioning endpoint, never returned or logged
    assert captured["url"] == GEMINI_AUTH_TOKENS_URL
    assert captured["headers"]["x-goog-api-key"] == "server-only-gemini-key-xyz"
    assert session["ephemeral_token"] == "auth_tokens/mock-ephemeral-1"
    assert "server-only-gemini-key-xyz" not in str(session)
    assert "server-only-gemini-key-xyz" not in caplog.text
    assert "auth_tokens/mock-ephemeral-1" not in caplog.text
    assert session["locale"] == "ml-IN"
    assert session["emotion_detection"] == "omitted"

    # Concurrent session blocked for same user
    try:
        asyncio.run(
            gemini_live_service.create_session(
                user_id=101,
                locale="en-IN",
                transport_factory=_mock_async_client({"name": "auth_tokens/mock-2"}),
            )
        )
        assert False, "Expected concurrency 429"
    except LiveVoiceError as exc:
        assert exc.status_code == 429

    # Cross-user close blocked (403)
    try:
        gemini_live_service.close_session(session["session_id"], user_id=202)
        assert False, "Expected ownership 403"
    except LiveVoiceError as exc:
        assert exc.status_code == 403

    # Unsupported locale rejected with clear message (422)
    try:
        gemini_live_service.normalize_locale("fr-FR")
        assert False, "Expected unsupported locale 422"
    except LiveVoiceError as exc:
        assert exc.status_code == 422

    # Owner can close session cleanly
    assert gemini_live_service.close_session(session["session_id"], user_id=101) is True
    assert gemini_live_service.close_session(session["session_id"], user_id=101) is False


def test_allowlisted_tool_preserves_exact_backend_result_and_blocks_disallowed_tools(monkeypatch):
    import asyncio

    gemini_live_service.reset_state_for_tests()
    monkeypatch.setattr(settings, "GEMINI_LIVE_VOICE_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "server-only-gemini-key-abc")

    session = asyncio.run(
        gemini_live_service.create_session(
            user_id=303,
            locale="en-IN",
            transport_factory=_mock_async_client({"name": "auth_tokens/mock-tool-1"}),
        )
    )
    sid = session["session_id"]

    expected_backend = {
        "status": "ok",
        "data_quality": "unavailable",
        "unit": "INR/quintal",
        "source": "AGMARKNET",
        "date": "2026-12-15",
        "min_price": 4800.0,
        "max_price": 7000.0,
    }

    def fake_grounding(**kwargs):
        assert kwargs["intent"] == "market_price"
        assert kwargs["crop"] == "banana"
        assert kwargs["district"] == "Palakkad"
        assert kwargs["db"] is not None
        return expected_backend

    out = gemini_live_service.execute_allowlisted_tool(
        session_id=sid,
        user_id=303,
        tool_name="get_market_prices",
        arguments={"crop": "banana", "district": "Palakkad", "state": "Kerala"},
        grounding_fn=fake_grounding,
    )
    assert out["read_only"] is True
    assert out["result"] == expected_backend

    # Disallowed mutating tool blocked (403)
    try:
        gemini_live_service.execute_allowlisted_tool(
            session_id=sid,
            user_id=303,
            tool_name="place_order",
            arguments={"product_id": 1},
            grounding_fn=fake_grounding,
        )
        assert False, "Expected disallowed tool 403"
    except LiveVoiceError as exc:
        assert exc.status_code == 403

    # Extra unknown argument rejected (422)
    try:
        gemini_live_service.execute_allowlisted_tool(
            session_id=sid,
            user_id=303,
            tool_name="get_market_prices",
            arguments={"crop": "banana", "override_profit": 999999},
            grounding_fn=fake_grounding,
        )
        assert False, "Expected strict schema 422"
    except LiveVoiceError as exc:
        assert exc.status_code == 422

    # Expired session rejected (410)
    gemini_live_service._sessions[sid].expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    try:
        gemini_live_service.execute_allowlisted_tool(
            session_id=sid,
            user_id=303,
            tool_name="get_market_prices",
            arguments={"crop": "banana"},
            grounding_fn=fake_grounding,
        )
        assert False, "Expected expired session 410"
    except LiveVoiceError as exc:
        assert exc.status_code == 410


def test_provider_failure_returns_503_without_leaking_key(monkeypatch):
    import asyncio

    gemini_live_service.reset_state_for_tests()
    monkeypatch.setattr(settings, "GEMINI_LIVE_VOICE_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "never-leak-this-key-999")

    try:
        asyncio.run(
            gemini_live_service.create_session(
                user_id=404,
                locale="en-IN",
                transport_factory=_mock_async_client(status_code=500, response_json={"error": "boom"}),
            )
        )
        assert False, "Expected provider 503"
    except LiveVoiceError as exc:
        assert exc.status_code == 503
        assert "never-leak-this-key-999" not in exc.detail
