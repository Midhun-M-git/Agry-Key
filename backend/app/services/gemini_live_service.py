"""Secure Gemini Live API session provisioning and allowlisted read-only tools.

Design constraints:
- Feature-flagged off by default (`GEMINI_LIVE_VOICE_ENABLED=False`).
- Permanent `GEMINI_API_KEY` stays strictly on the server; clients receive only
  short-lived, single-use ephemeral tokens constrained to the configured model
  and read-only tool declarations.
- Never persists raw audio, transcripts, tokens, or provider payloads.
- Tool calls use short-lived DB sessions (`SessionLocal()`) and never hold a
  DB session open across the lifetime of a voice conversation.
- Emotion detection is intentionally omitted.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import secrets
import threading
from typing import Any, Callable, Dict, Optional

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.services.voice_intelligence_service import gather_grounding_facts

logger = logging.getLogger("gemini_live")

GEMINI_AUTH_TOKENS_URL = "https://generativelanguage.googleapis.com/v1beta/auth_tokens"
GEMINI_LIVE_WS_BASE_URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)

INPUT_SAMPLE_RATE_HZ = 16000
OUTPUT_SAMPLE_RATE_HZ = 24000
MAX_PCM_FRAME_BYTES = 32000

SUPPORTED_LIVE_LOCALES: Dict[str, str] = {
    "en": "en-IN",
    "en-in": "en-IN",
    "en_in": "en-IN",
    "ml": "ml-IN",
    "ml-in": "ml-IN",
    "ml_in": "ml-IN",
}

PRIVACY_NOTICE_EN = (
    "Live voice streams your microphone audio directly to Google Gemini for real-time "
    "conversation. Agry-Key does not store raw audio."
)
PRIVACY_NOTICE_ML = (
    "ലൈവ് വോയ്സ് സംഭാഷണത്തിനായി നിങ്ങളുടെ ശബ്ദം Google Gemini-ലേക്ക് നേരിട്ട് അയയ്ക്കുന്നു. "
    "Agry-Key ഓഡിയോ സൂക്ഷിക്കുന്നില്ല."
)

SYSTEM_INSTRUCTION_TEMPLATE = (
    "You are Agry-Key's agricultural voice assistant speaking in {language_label}. "
    "Be brief, respectful, and clear. Never invent, recalculate, or alter crop rankings, "
    "yields, mandi prices, costs, profit figures, scheme eligibility, or fertilizer dosages. "
    "Always call the provided read-only tools for agricultural facts and speak back the exact "
    "units, sources, dates, and unavailable/uncertain status returned. Never claim to modify "
    "farm profiles, place orders, or submit loan/scheme applications by voice."
)


class MarketPriceToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    crop: Optional[str] = Field(default=None, max_length=80)
    district: str = Field(default="", max_length=80)
    state: str = Field(default="", max_length=80)


class PriceForecastToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    crop: Optional[str] = Field(default=None, max_length=80)
    district: str = Field(default="", max_length=80)
    state: str = Field(default="", max_length=80)
    horizon_months: int = Field(default=1, ge=1, le=6)


class WeatherToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    district: str = Field(default="", max_length=80)
    state: str = Field(default="", max_length=80)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)


class SchemesToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    district: str = Field(default="", max_length=80)
    state: str = Field(default="", max_length=80)


TOOL_SCHEMAS: Dict[str, type[BaseModel]] = {
    "get_market_prices": MarketPriceToolInput,
    "get_price_forecast": PriceForecastToolInput,
    "get_weather_summary": WeatherToolInput,
    "get_government_schemes": SchemesToolInput,
}

TOOL_INTENTS: Dict[str, str] = {
    "get_market_prices": "market_price",
    "get_price_forecast": "price_forecast",
    "get_weather_summary": "weather",
    "get_government_schemes": "scheme",
}

GEMINI_TOOL_DECLARATIONS: list[Dict[str, Any]] = [
    {
        "functionDeclarations": [
            {
                "name": "get_market_prices",
                "description": "Read-only lookup of verified mandi market prices from Agry-Key.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "crop": {"type": "STRING"},
                        "district": {"type": "STRING"},
                        "state": {"type": "STRING"},
                    },
                },
            },
            {
                "name": "get_price_forecast",
                "description": "Read-only lookup of validated Agry-Key harvest price forecasts.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "crop": {"type": "STRING"},
                        "district": {"type": "STRING"},
                        "state": {"type": "STRING"},
                        "horizon_months": {"type": "INTEGER"},
                    },
                },
            },
            {
                "name": "get_weather_summary",
                "description": "Read-only lookup of weather observations/forecasts from Agry-Key.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "district": {"type": "STRING"},
                        "state": {"type": "STRING"},
                        "latitude": {"type": "NUMBER"},
                        "longitude": {"type": "NUMBER"},
                    },
                },
            },
            {
                "name": "get_government_schemes",
                "description": "Read-only lookup of verified government agricultural schemes.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "district": {"type": "STRING"},
                        "state": {"type": "STRING"},
                    },
                },
            },
        ]
    }
]


@dataclass
class LiveSessionRecord:
    session_id: str
    user_id: int
    locale: str
    model: str
    created_at: datetime
    expires_at: datetime
    closed: bool = False


class LiveVoiceError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class GeminiLiveService:
    """Thread-safe ephemeral session coordinator with strict allowlists and limits."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: Dict[str, LiveSessionRecord] = {}
        self._token_requests: Dict[int, deque[datetime]] = defaultdict(deque)

    def reset_state_for_tests(self) -> None:
        with self._lock:
            self._sessions.clear()
            self._token_requests.clear()

    @staticmethod
    def has_configured_key() -> bool:
        key = (settings.GEMINI_API_KEY or "").strip()
        return bool(key and not key.startswith("sample"))

    def get_status(self) -> Dict[str, Any]:
        enabled = bool(settings.GEMINI_LIVE_VOICE_ENABLED)
        has_key = self.has_configured_key()
        available = enabled and has_key
        if not enabled:
            reason = "Gemini Live voice is disabled by feature flag."
        elif not has_key:
            reason = "GEMINI_API_KEY is not configured on the server."
        else:
            reason = "ready"
        return {
            "enabled": enabled,
            "available": available,
            "reason": reason,
            "model": settings.GEMINI_LIVE_MODEL,
            "transport": "websocket_ephemeral_token",
            "supported_locales": sorted(set(SUPPORTED_LIVE_LOCALES.values())),
            "input_audio": {"encoding": "pcm_s16le", "sample_rate_hz": INPUT_SAMPLE_RATE_HZ, "channels": 1},
            "output_audio": {"encoding": "pcm_s16le", "sample_rate_hz": OUTPUT_SAMPLE_RATE_HZ, "channels": 1},
            "emotion_detection": "omitted",
            "read_only_tools": list(TOOL_SCHEMAS.keys()),
        }

    @staticmethod
    def normalize_locale(raw_locale: str) -> str:
        key = (raw_locale or "").strip().lower()
        canonical = SUPPORTED_LIVE_LOCALES.get(key)
        if not canonical:
            raise LiveVoiceError(
                422,
                "Unsupported live voice locale. Supported locales are en-IN and ml-IN; "
                "use the standard on-device voice path instead.",
            )
        return canonical

    def _prune_expired_locked(self, now: datetime) -> None:
        expired = [sid for sid, rec in self._sessions.items() if rec.closed or rec.expires_at <= now]
        for sid in expired:
            del self._sessions[sid]

    def _enforce_limits_locked(self, user_id: int, now: datetime) -> None:
        self._prune_expired_locked(now)
        active = sum(1 for rec in self._sessions.values() if rec.user_id == user_id and not rec.closed)
        if active >= settings.GEMINI_LIVE_MAX_CONCURRENT_PER_USER:
            raise LiveVoiceError(429, "An active live voice session already exists for this user.")

        window = timedelta(seconds=settings.GEMINI_LIVE_TOKEN_RATE_WINDOW_SECONDS)
        history = self._token_requests[user_id]
        while history and now - history[0] >= window:
            history.popleft()
        if len(history) >= settings.GEMINI_LIVE_TOKEN_RATE_LIMIT_PER_WINDOW:
            raise LiveVoiceError(429, "Too many live voice session requests. Please wait and try again.")
        history.append(now)

    async def create_session(
        self,
        *,
        user_id: int,
        locale: str,
        transport_factory: Optional[Callable[[], httpx.AsyncClient]] = None,
    ) -> Dict[str, Any]:
        status_info = self.get_status()
        if not status_info["available"]:
            raise LiveVoiceError(503, status_info["reason"])

        canonical_locale = self.normalize_locale(locale)
        now = datetime.now(timezone.utc)
        with self._lock:
            self._enforce_limits_locked(user_id, now)

        ttl = settings.GEMINI_LIVE_SESSION_TTL_SECONDS
        new_session_window = min(settings.GEMINI_LIVE_NEW_SESSION_WINDOW_SECONDS, ttl)
        expires_at = now + timedelta(seconds=ttl)
        new_session_expires_at = now + timedelta(seconds=new_session_window)
        lang_label = "Malayalam (ml-IN)" if canonical_locale.startswith("ml") else "English (en-IN)"

        payload: Dict[str, Any] = {
            "uses": 1,
            "expireTime": expires_at.isoformat().replace("+00:00", "Z"),
            "newSessionExpireTime": new_session_expires_at.isoformat().replace("+00:00", "Z"),
            "liveConnectConstraints": {
                "model": settings.GEMINI_LIVE_MODEL,
                "config": {
                    "responseModalities": ["AUDIO"],
                    "systemInstruction": {
                        "parts": [{"text": SYSTEM_INSTRUCTION_TEMPLATE.format(language_label=lang_label)}]
                    },
                    "tools": GEMINI_TOOL_DECLARATIONS,
                },
            },
        }

        client_ctx = transport_factory() if transport_factory else httpx.AsyncClient(timeout=8.0)
        try:
            async with client_ctx as client:
                response = await client.post(
                    GEMINI_AUTH_TOKENS_URL,
                    headers={
                        "x-goog-api-key": settings.GEMINI_API_KEY.strip(),
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                response.raise_for_status()
                body = response.json()
        except (httpx.HTTPError, ValueError, TypeError):
            logger.warning("Failed to provision Gemini Live ephemeral token")
            raise LiveVoiceError(503, "Live voice provider is temporarily unavailable.")

        token_name = body.get("name") if isinstance(body, dict) else None
        if not isinstance(token_name, str) or not token_name.strip():
            logger.warning("Gemini Live auth_tokens response missing token name")
            raise LiveVoiceError(503, "Live voice provider returned an invalid session token.")

        session_id = secrets.token_urlsafe(18)
        record = LiveSessionRecord(
            session_id=session_id,
            user_id=user_id,
            locale=canonical_locale,
            model=settings.GEMINI_LIVE_MODEL,
            created_at=now,
            expires_at=expires_at,
        )
        with self._lock:
            self._sessions[session_id] = record

        return {
            "session_id": session_id,
            "ws_url": GEMINI_LIVE_WS_BASE_URL,
            "ephemeral_token": token_name.strip(),
            "model": record.model,
            "locale": record.locale,
            "expires_at": expires_at.isoformat(),
            "new_session_expires_at": new_session_expires_at.isoformat(),
            "input_sample_rate_hz": INPUT_SAMPLE_RATE_HZ,
            "output_sample_rate_hz": OUTPUT_SAMPLE_RATE_HZ,
            "max_frame_bytes": MAX_PCM_FRAME_BYTES,
            "tools": list(TOOL_SCHEMAS.keys()),
            "emotion_detection": "omitted",
            "privacy_notice": PRIVACY_NOTICE_ML if canonical_locale.startswith("ml") else PRIVACY_NOTICE_EN,
        }

    def get_owned_active_session(self, session_id: str, user_id: int) -> LiveSessionRecord:
        now = datetime.now(timezone.utc)
        with self._lock:
            record = self._sessions.get(session_id)
            if record is None or record.closed:
                raise LiveVoiceError(404, "Live voice session not found.")
            if record.user_id != user_id:
                raise LiveVoiceError(403, "You do not have access to this live voice session.")
            if record.expires_at <= now:
                del self._sessions[session_id]
                raise LiveVoiceError(410, "Live voice session has expired.")
            return record

    def close_session(self, session_id: str, user_id: int) -> bool:
        with self._lock:
            record = self._sessions.get(session_id)
            if record is None:
                return False
            if record.user_id != user_id:
                raise LiveVoiceError(403, "You do not have access to this live voice session.")
            record.closed = True
            del self._sessions[session_id]
            return True

    def execute_allowlisted_tool(
        self,
        *,
        session_id: str,
        user_id: int,
        tool_name: str,
        arguments: Dict[str, Any],
        grounding_fn: Optional[Callable[..., Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        self.get_owned_active_session(session_id, user_id)

        if tool_name not in TOOL_SCHEMAS:
            raise LiveVoiceError(403, f"Tool '{tool_name}' is not allowed in live voice sessions.")

        try:
            validated = TOOL_SCHEMAS[tool_name].model_validate(arguments or {})
        except ValidationError as exc:
            raise LiveVoiceError(422, f"Invalid tool arguments: {exc.error_count()} validation error(s).")

        intent = TOOL_INTENTS[tool_name]
        data = validated.model_dump()
        resolver = grounding_fn or gather_grounding_facts

        # Short-lived DB session strictly scoped to this single read-only tool call.
        db: Session = SessionLocal()
        try:
            result = resolver(
                intent=intent,
                crop=data.get("crop"),
                district=data.get("district", ""),
                state=data.get("state", ""),
                latitude=data.get("latitude"),
                longitude=data.get("longitude"),
                horizon=data.get("horizon_months", 1),
                db=db,
            )
        finally:
            db.close()

        return {
            "tool_name": tool_name,
            "read_only": True,
            "result": result,
        }


gemini_live_service = GeminiLiveService()
