# ADR: Secure Gemini Live Voice Integration

- **Status:** Proposed (behind feature flag `GEMINI_LIVE_VOICE_ENABLED=false`)
- **Date:** 2026-12-19
- **Branch:** `feat/gemini-live-voice` (based on `origin/main` @ `6e026e1`)

---

## 1. Verified Current Agry-Key Voice Architecture

Inspected directly in this worktree before design:

| Layer | File | Current Behavior |
|---|---|---|
| On-device STT + Command Router | `Frontend/lib/services/voice_navigation_service.dart` | Uses `speech_to_text` (`^7.0.0`) on-device (`ml_IN`, `ta_IN`, `hi_IN`, `en_IN`). Routes allowlisted commands locally; sends free-form questions to `AIService.askFarmVoiceQuery(...)`. |
| Cloud Clip Fallback | `Frontend/lib/services/cloud_speech.dart` | Requests consent once (`cloud_speech_permission_v1`), records up to 7 s of 16 kHz mono 16-bit PCM using `record` (`^6.2.1`), wraps it in WAV, and POSTs complete base64 audio to `/api/v1/voice/transcribe`. This is **clip transcription**, not live streaming conversation. |
| Device TTS | `Frontend/lib/services/tts_service.dart` | Speaks text replies using `flutter_tts` (`^4.2.2`) with mute toggle and immediate `stop()`. |
| Voice Companion UI | `Frontend/lib/widgets/voice_companion_bar.dart` | Displays listening/processing/speaking/clarifying/failed/idle states, stop control, and mute toggle. |
| Advisory Client | `Frontend/lib/services/ai_service.dart` | Calls `/api/v1/advisory/voice-query` (text) with fallback to `/api/v1/advisory/chat`. |
| Backend Audio Fallback | `backend/app/routers/voice.py` | Authenticated (`get_current_user`). Exposes `GET /api/v1/voice/status` and `POST /api/v1/voice/transcribe` using `settings.GEMINI_AUDIO_MODEL` (`gemini-2.5-flash`) via `generateContent`. |
| Backend Grounding | `backend/app/services/voice_intelligence_service.py` | Classifies en/ml/ta/hi intent and gathers real mandi, forecast, weather, and scheme data from Agry-Key services. |
| Text Chat LLM | `backend/app/agents/llm_client.py` | Cloudflare Workers AI (`@cf/google/gemma-4-26b-a4b-it`) is used for text chat when `LLM_PROVIDER=cloudflare`. Left untouched by this ADR. |

### Key Dependency Gaps Found
- **Backend (`backend/requirements.txt`):** Uses legacy `google-generativeai==0.8.5` (not `google-genai`), plus `httpx>=0.26.0` and `uvicorn[standard]>=0.27.0`. Ephemeral tokens can be requested directly over HTTPS via `httpx` without adding new Python dependencies.
- **Flutter (`Frontend/pubspec.yaml`):** Already includes `record: ^6.2.1` for 16 kHz PCM capture, but has **no streaming 24 kHz raw-PCM playback plugin** (e.g., `flutter_pcm_sound` or an Android `AudioTrack` platform channel) and no `web_socket_channel` package (Dart's built-in `dart:io` `WebSocket` covers WSS on mobile/desktop).

---

## 2. Current Gemini Live API Findings (Official Docs, Verified 2026-12-19)

Sources reviewed:
- Gemini Live API: `https://ai.google.dev/gemini-api/docs/live`
- Ephemeral tokens & security (`POST /v1beta/auth_tokens` and `BidiGenerateContent`)
- Cloudflare Agents Voice comparison: `https://developers.cloudflare.com/agents/communication-channels/voice`

| Dimension | Verified Finding |
|---|---|
| **API Surface** | Stateful bidirectional WebSocket: `wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?access_token=<EPHEMERAL_TOKEN>`. |
| **Model** | Native audio model `gemini-2.5-flash-native-audio` (configurable via `GEMINI_LIVE_MODEL`; never hardcoded in client). Verify exact account entitlement/model availability in Google AI Studio before enabling in production. |
| **Auth / Ephemeral Tokens** | `POST https://generativelanguage.googleapis.com/v1beta/auth_tokens` with server-side `x-goog-api-key`. Supports `uses: 1`, `newSessionExpireTime` (default 60 s), `expireTime` (default 30 min; capped lower here at 5–15 min), and `liveConnectConstraints` locking the model, `responseModalities: ["AUDIO"]`, and system instruction. The permanent `GEMINI_API_KEY` never leaves the server. |
| **Audio Formats** | **Input:** raw 16-bit signed PCM, 16 kHz, mono, little-endian (base64 frames over WSS). **Output:** raw 16-bit signed PCM, 24 kHz, mono, little-endian (+ optional transcripts). |
| **VAD & Barge-in** | Built-in server-side voice activity detection, continuous audio streaming, and barge-in/interruption support. |
| **Tool Calling** | Supported via structured tool declarations in setup config; backend executes only typed, allowlisted, read-only tools using short-lived DB sessions. |
| **Languages** | Official Live API docs list English (`en` / `en-IN`) and Malayalam (`ml` / `ml-IN`) with automatic language detection and code-switching. **Agry-Key real-device Malayalam/Manglish accuracy has not yet been tested.** |
| **Session Limits** | Audio-only sessions default to ~15 minutes max continuous duration; inactivity timeouts (~120 s) also apply. This slice caps ephemeral session TTL at 300 s default (max 900 s). |
| **Pricing (Check Billing Before Rollout)** | Token-based billing on Live API: docs cite approximately ~$3.00 / 1M audio input tokens (~$0.005/min) and ~$12.00 / 1M audio output tokens (~$0.018/min), plus thinking/text tokens. Free tier is prototyping-limited. Verify live Google AI Studio billing rates before farmer rollout. |
| **Data Handling & Retention** | Audio frames are transmitted to Google. Free-tier vs paid-tier API data-logging/retention policies differ; **confirm paid-tier data-handling terms and show explicit farmer audio-transmission disclosure before enabling**. Agry-Key never persists raw audio and never logs audio, full transcripts, or tokens. |

---

## 3. Emotion Detection Decision: **OMITTED**

- Gemini's `enableAffectiveDialog` option is documented as a `v1alpha`-only preview capability tied to specific preview dialog models (`1007` errors if misplaced on `v1beta`/standard setup schemas).
- It does not provide a calibrated, auditable emotion classifier, and **no ethically approved Malayalam or Kerala-dialect emotion evaluation exists**.
- Inferring emotion from transcripts or generic sentiment analysis would be unreliable and misleading.
- **Decision:** Leave emotion detection completely out of this vertical slice. Agricultural, financial, credit, and scheme logic remain strictly deterministic and unaffected by tone or prosody.

---

## 4. Recommended Architecture & Alternatives Considered

### Chosen Architecture (Contained Vertical Slice)
1. **Backend Session Minting (`backend/app/routers/voice.py`, `backend/app/services/gemini_live_service.py`):**
   - Protected by `get_current_user`.
   - Gated behind `GEMINI_LIVE_VOICE_ENABLED=false`.
   - Enforces locale allowlist (`en`, `en-IN`, `ml`, `ml-IN`), per-user concurrency limit (default 1), and sliding-window rate limit (default 6 / 10 min).
   - Mints single-use ephemeral tokens constrained to `GEMINI_LIVE_MODEL` and read-only tools.
   - Executes allowlisted read-only tools (`get_market_prices`, `get_price_forecast`, `get_weather_summary`, `get_government_schemes`) via `POST /api/v1/voice/live/tool` using short-lived `SessionLocal()` sessions (`try/finally: db.close()`). Never mutates profiles, orders, or applications.
2. **Flutter Streaming Adapter (`Frontend/lib/services/gemini_live_voice_service.dart`):**
   - Connects directly to Google WSS using only the ephemeral token (zero permanent API keys in APK).
   - Streams validated 16 kHz mono 16-bit PCM frames (rejecting empty, odd-length, or >32 KB frames).
   - Provides stop, mute, cancel, barge-in/interrupt, disconnect, and retry controls.
   - Automatically falls back to the existing `VoiceNavigationService` (on-device STT + `/api/v1/advisory/voice-query` + `flutter_tts`) when the feature flag is off, credentials/network are unavailable, locale is unsupported, or no native 24 kHz PCM playback sink is installed.
3. **Cloudflare Text Chat:** Completely unchanged.

### Alternatives Considered
- **Cloudflare Agents Voice (`withVoice`):** Experimental Durable Object mixin requiring separate STT/TTS providers, Workers deployment changes, and default SQLite history persistence. Rejected for this slice because Agry-Key already uses FastAPI/Render + Gemini for audio fallback, and we must not alter the existing Cloudflare text-chat path or persist raw audio/transcripts unnecessarily.
- **Full Backend Audio Proxy:** Adds latency, Render bandwidth load, and holds server connections open during audio turns. Ephemeral tokens avoid exposing the master key while keeping audio latency direct.
- **Sending Base64 Clips to `generateContent`:** Already exists as the 7 s `CloudSpeech` fallback; not a live bidirectional conversation.

---

## 5. Deployment Prerequisites Before Enabling in Production
1. Verify `GEMINI_API_KEY` entitlement and exact model ID (`gemini-2.5-flash-native-audio`) in Google AI Studio.
2. Confirm paid-tier data-retention/privacy terms for farmer audio sent to Google.
3. Add and device-test a native 24 kHz mono PCM playback sink on Android (`flutter_pcm_sound` or an `AudioTrack` platform channel) implementing `LiveAudioPlayer`.
4. Add explicit user-facing audio-disclosure consent UI before starting a live session.
5. Run real-device English and Malayalam/Manglish accuracy, latency, barge-in, audio-focus, and backgrounding tests.
6. Set `GEMINI_LIVE_VOICE_ENABLED=true` only after steps 1–5 pass.
