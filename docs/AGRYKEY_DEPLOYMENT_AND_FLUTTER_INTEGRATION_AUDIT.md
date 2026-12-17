# Agry-Key — Existing Flutter, Backend & Render Deployment Audit Report

**Date:** December 3, 2026  
**Audited Branch / Commit:** `feature/phases-2-5-intelligence` (`0787165`, Alembic `d2aca55c32fa (head)`)  
**Audit Mode:** Strictly read-only (zero code, `.env`, Flutter, database, or production infrastructure modifications).

> **Verification Legend:**  
> - **VERIFIED:** Directly observed in repository files, configuration, or live command/HTTP outputs.  
> - **NOT VERIFIED:** Not observable from the workspace (requires Render Dashboard / GCP / Play / Firebase console inspection).  
> - **NEEDS ACTION:** Confirmed defect, missing integration, or configuration risk requiring remediation before production rollout.

---

## 1. Current Architecture (**VERIFIED**)

```
┌─────────────────────────────────────────────────────────────────────────┐
│ Flutter Mobile / Web App (Frontend/, Riverpod + GoRouter + package:http)│
│  - Build-time ApiConfig.baseUrl (default: https://agry-key.onrender.com)│
│  - TokenService JWT session + auto-refresh (/api/v1/auth/refresh)       │
│  - Integrated: Auth, Market Prices, Legacy Crop Planner, Soil, Alerts   │
│  - NOT yet wired: Phase 3–5 (/api/v1/crops/*, /api/v1/financial/*)      │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │ HTTPS REST JSON
                                ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ Python FastAPI Backend (backend/app/main.py, Alembic d2aca55c32fa)      │
│  - Deployed spec (render.yaml): agry-key-api, Singapore, Free Python    │
│  - CORS allowlist + Render/deployed security guards in config.py        │
│  - Phase 2–5 Services: AGMARKNET ingestion, Forecasting, Suitability,   │
│    Regional Yield, 13-Cat Cost Engine, Integrated Financial Decision    │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │ SQLAlchemy 2.0 + psycopg2-binary
                                ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ Database Layer                                                          │
│  - Local dev/CI: sqlite:///./agry_key.db (ephemeral in cloud containers)│
│  - render.yaml spec: Render Managed PostgreSQL `agry-key-db` (plan:free)│
│  - Live Render DB attachment: NOT VERIFIED (live service timed out)     │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Existing Flutter Functionality (**VERIFIED** & **NEEDS ACTION**)

- **Routing & State Management (`VERIFIED`):**
  - [main.dart](file:///d:/Agry-key/Frontend/lib/main.dart) initializes Riverpod `ProviderScope`, 4-language localization (`AppLocalizations`), and `GoRouter` ([app_router.dart](file:///d:/Agry-key/Frontend/lib/core/app_router.dart) with `60+` named routes across farmer and buyer flows).
- **Backend Base URL & Over-the-Air Update Behavior (`VERIFIED`):**
  - [api_config.dart](file:///d:/Agry-key/Frontend/lib/core/api_config.dart) injects `BACKEND_URL` at compile time via `String.fromEnvironment('BACKEND_URL', defaultValue: 'https://agry-key.onrender.com')`.
  - **Can Flutter receive updated backend responses without reinstalling?**
    - **Yes (for existing wired endpoints):** Market prices (`/api/v1/market/prices`), soil surveys, alerts, and legacy crop planner (`/api/v1/advisory/crop-recommendations`) fetch dynamic JSON responses on load. Server-side data updates and logic fixes behind existing contracts appear immediately without reinstalling.
    - **No (for new Phase 3–5 endpoints or changing domain):** Flutter has no UI/service calls to `/api/v1/crops/*` or `/api/v1/financial/*`, and `ApiConfig.baseUrl` is baked into the binary at build time. Shipping Phase 3–5 screens or pointing to a new Render URL requires rebuilding and distributing a new APK (automated APK self-update already exists via [update_service.dart](file:///d:/Agry-key/Frontend/lib/services/update_service.dart) for GitHub builds).
- **Authentication & Session Handling (`VERIFIED`):**
  - [token_service.dart](file:///d:/Agry-key/Frontend/lib/services/token_service.dart) persists access/refresh JWTs in `SharedPreferences`, validates JWT `exp` locally, deduplicates concurrent token refreshes (`_ongoingRefresh`), and calls `POST /api/v1/auth/refresh`.
  - [api_service.dart](file:///d:/Agry-key/Frontend/lib/services/api_service.dart) intercepts `HTTP 401`, refreshes tokens once, retries, and logs out cleanly if refresh fails.
- **Error, Loading & Empty States (`VERIFIED`):**
  - [crop_advisory_screen.dart](file:///d:/Agry-key/Frontend/lib/screens/crop_advisory_screen.dart) renders loading/error states, refuses metrics lacking `source_label`/`entered_by_farmer`, and displays localized unavailable cards (`_buildUnavailableCard`) without fallback synthetic rupee amounts.
  - [market_screen.dart](file:///d:/Agry-key/Frontend/lib/screens/market_screen.dart) handles loading spinners, `RefreshIndicator`, `MarketServiceException`, and localized empty-price states.
  - [alerts_screen.dart](file:///d:/Agry-key/Frontend/lib/screens/alerts_screen.dart) handles unread counts, category filtering, read-marking, and weather alert sync.
- **Confirmed Flutter Compile Defect (`NEEDS ACTION`):**
  - In [ai_service.dart](file:///d:/Agry-key/Frontend/lib/services/ai_service.dart#L16-L27) (`generateAdvisory`) and [ai_service.dart](file:///d:/Agry-key/Frontend/lib/services/ai_service.dart#L77-L88) (`askQuestion`), leftover mock checks reference undefined symbols (`acreage`, `soilType`, `waterSource`, `cropCandidates`) and attempt to return `Future<Map<String, dynamic>>` inside `Future<AdvisoryResponse>` / `Future<String>`. **This breaks `flutter analyze` / APK compilation until removed.**
- **Broken Endpoint Reference (`NEEDS ACTION`):**
  - `MarketService.searchCrops` ([market_service.dart](file:///d:/Agry-key/Frontend/lib/services/market_service.dart#L78)) calls `GET /api/v1/market/search`, which does not exist in [market.py](file:///d:/Agry-key/backend/app/routers/market.py) (backend uses `GET /api/v1/market/prices?crop=...`).

---

## 3. Backend Deployment Status (**VERIFIED** vs **NOT VERIFIED**)

Live read-only HTTP probes executed on `2026-12-03`:

| Check / Target | Observed Result | Classification |
| :--- | :--- | :--- |
| `https://agry-key-api.onrender.com/api/v1/health/liveness` (Blueprint service name in `render.yaml`) | HTTP `404 Not Found` (`x-render-routing: no-server`) | **VERIFIED — Not deployed under `agry-key-api`** |
| `https://agry-key.onrender.com/api/v1/health/liveness` (URL hardcoded in Flutter `ApiConfig` & GitHub workflow) | TCP connect succeeded, HTTP read timed out (`ReadTimeout` at 35s, 65s, and 20s) | **VERIFIED — Service unresponsive / failing boot or suspended** |
| Deployed commit SHA on Render | Cannot reach `/api/v1/health` or `/api/v1/openapi.json` | **NOT VERIFIED — Check Render Dashboard** |
| Render dashboard `Auto-Deploy` branch (`main` vs `version-2-trial` vs `feature/phases-2-5-intelligence`) | Configured as `autoDeploy: true` in `render.yaml`, active branch not inspectable locally | **NOT VERIFIED — Check Render Dashboard** |
| Live dashboard secret env vars (`TWILIO_*`, `DATA_GOV_IN_API_KEY`, `DATABASE_URL`, `SECRET_KEY`) | Marked `sync: false` in `render.yaml` | **NOT VERIFIED — Check Render Dashboard** |

---

## 4. Database Type & Persistence Status (**VERIFIED** vs **NEEDS ACTION**)

- **Application Support (`VERIFIED`):**
  - [requirements.txt](file:///d:/Agry-key/backend/requirements.txt) includes `psycopg2-binary>=2.9.9` and `alembic>=1.13.1`.
  - [config.py](file:///d:/Agry-key/backend/app/core/config.py#L149-L157) normalizes `postgres://` and `postgresql://` -> `postgresql+psycopg2://` while defaulting to `sqlite:///./agry_key.db` when `DATABASE_URL` is unset.
  - [alembic/env.py](file:///d:/Agry-key/backend/alembic/env.py#L26) reads `os.environ.get("DATABASE_URL")` cleanly, and `render.yaml` `startCommand` runs `alembic upgrade head && uvicorn ...`.
- **Persistence Findings (`NOT VERIFIED` / `NEEDS ACTION`):**
  1. **Live Production DB Unverified:** Because `agry-key.onrender.com` timed out and `agry-key-api.onrender.com` returned `404`, we **cannot confirm** whether the running Render service actually attaches `agry-key-db` PostgreSQL or falls back to ephemeral local SQLite (`sqlite:///./agry_key.db`).
  2. **Ephemeral Risk if SQLite:** Render Web Service containers discard local filesystem state on every restart, sleep/wake cycle, and redeploy. If SQLite is active on Render, ingested `market_price_trends`, users, alerts, and forecast models are lost on restart.
  3. **Render Free Postgres Expiry Risk (`VERIFIED` in `render.yaml`):** `render.yaml` configures `agry-key-db` with `plan: free`. Render Free PostgreSQL instances expire and are **permanently deleted after 30 days** unless upgraded to a paid Render plan or hosted on a persistent external PostgreSQL provider.
  4. **Dockerfile Startup Gap (`VERIFIED`):** [Dockerfile](file:///d:/Agry-key/Dockerfile#L39) runs `uvicorn` without `alembic upgrade head` (safe only if deployed via `render.yaml` Python runtime rather than Docker runtime).

---

## 5. Render Configuration Findings ([render.yaml](file:///d:/Agry-key/render.yaml))

| Setting | Configured Value in `render.yaml` | Assessment | Status |
| :--- | :--- | :--- | :--- |
| Service name / URL mismatch | `name: agry-key-api` (`agry-key-api.onrender.com`) vs Flutter `https://agry-key.onrender.com` | Naming mismatch; `agry-key-api` returns `404`, `agry-key` times out | **NEEDS ACTION** |
| `ENVIRONMENT` | `"staging"` | Passes Render security check in `config.py` (blocks `development`/`test`) | **VERIFIED** |
| `healthCheckPath` | `/api/v1/health/liveness` | Lightweight liveness route without DB blocking | **VERIFIED** |
| `startCommand` | `sh -c "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT"` | Correctly fails fast if migration fails (`no || true`) | **VERIFIED** |
| `CORS_ORIGINS` | `"https://agry-key.onrender.com,https://agrykey.web.app"` | Safe non-wildcard allowlist for web; add custom domain or local web dev origin if needed | **VERIFIED** |
| Missing Ingestion Key in Blueprint | `DATA_GOV_IN_API_KEY` absent from `render.yaml` `envVars` | Must be added (`sync: false`) if deployed backend runs live AGMARKNET ingestion | **NEEDS ACTION** |
| `ENABLE_BACKGROUND_SCHEDULER` | Defaults to `False` in `config.py`; not in `render.yaml` | Good for free single-worker stability; use external cron/GitHub Action or explicit worker for daily ingestion | **VERIFIED** |

---

## 6. API Integration Coverage (Phase 2–5 vs Flutter)

| Capability & Backend Endpoint | Backend Status (Phase 5 Smoke Verified) | Flutter Integration Status | Schema Compatibility & Gaps |
| :--- | :--- | :--- | :--- |
| Market Prices (`GET /api/v1/market/prices`, `/history`) | **VERIFIED** (`200`) | **Integrated** ([market_service.dart](file:///d:/Agry-key/Frontend/lib/services/market_service.dart)) | **NEEDS ACTION:** `searchCrops()` calls non-existent `/api/v1/market/search` instead of `/api/v1/market/prices?crop=...` |
| Market Forecast (`GET /api/v1/market/forecast`) | **VERIFIED** (`200`, fails closed when no model) | **Not integrated** | Missing service method & UI badge (`unavailable` vs `available`) |
| Crop Catalog (`GET /api/v1/crops/catalog`) | **VERIFIED** (`200`, 7 crops) | **Not integrated** | Needed to drive dynamic crop dropdowns & data sources |
| Crop Suitability (`GET /api/v1/crops/suitability`) | **VERIFIED** (`200`) | **Not integrated** | New service method + factor breakdown UI needed |
| Yield Estimation (`POST /api/v1/crops/estimate-yield`) | **VERIFIED** (`200`) | **Not integrated** | Incompatible with legacy `/advisory/crop-recommendations` schema (`strategies` vs `expected_yield_range`) |
| Cultivation Cost (`POST /api/v1/crops/estimate-cost`) | **VERIFIED** (`200`) | **Not integrated** | Needs UI form for optional farmer cost overrides & provenance display |
| Financial Crop Comparison (`POST /api/v1/financial/compare-crops`) | **VERIFIED** (`200`) | **Not integrated** | Needs new `FinancialService` + Screen refactor replacing/extending `AIService.getCropRecommendations` |
| Forecast Evaluation (`GET /api/v1/financial/forecast-evaluation`) | **VERIFIED** (`200`) | **Not integrated** | Optional transparency view / diagnostics card |

---

## 7. CI/CD Readiness (**VERIFIED**)

- **Backend CI ([.github/workflows/backend.yml](file:///d:/Agry-key/.github/workflows/backend.yml)):**
  - Runs on `backend/**` pushes/PRs using Python `3.12`, installs dependencies, runs `alembic upgrade head` against SQLite `ci.db`, and runs `pytest -q`.
  - Gaps (`NEEDS ACTION`): Should also test migrations against a PostgreSQL service container (`postgres:16` in GitHub Actions) and optionally call a Render Deploy Hook only AFTER tests pass (rather than relying on un-gated Render `autoDeploy` on push).
- **Mobile CI/CD ([.github/workflows/build-mobile-app.yml](file:///d:/Agry-key/.github/workflows/build-mobile-app.yml)):**
  - Already configures JDK 17, Flutter `stable`, `flutter analyze`, `flutter test`, release APK signing (`ANDROID_KEYSTORE_BASE64`), Play vs GitHub flavor separation (`REQUEST_INSTALL_PACKAGES` safety check), and automated GitHub Releases (`agrikey-latest.apk`).
  - Gaps (`NEEDS ACTION`): Only watches `main` and `version-2-trial` (not `feature/**`), and does not yet upload test builds to **Firebase App Distribution** for 3–5 testers.
- **Platform Recommendation — GitHub Actions (`VERIFIED`):**
  - **Recommend GitHub Actions over Codemagic** for both pipelines. Both `backend.yml` and `build-mobile-app.yml` already live in `.github/workflows/`, Android signing secrets belong in GitHub Secrets, and adding a Firebase App Distribution step (`wzieba/Firebase-Distribution-Github-Action`) plus Render Deploy Hook keeps CI/CD unified, versioned in-repo, and free within standard GitHub Actions quotas. (Revisit Codemagic only if automated cloud iOS builds are later added.)

---

## 8. Problems Discovered (**NEEDS ACTION** Summary)

1. **Critical — Live Render Service Unreachable (`agry-key.onrender.com` ReadTimeout / `agry-key-api.onrender.com` 404):** Must be inspected manually in Render Dashboard (check service name, runtime logs, build/start failures, `ENVIRONMENT`/Twilio/`SECRET_KEY` guards, and active branch).
2. **Critical — Database Persistence Unverified & Free Postgres 30-Day Expiry:** Cannot verify live Postgres vs ephemeral SQLite; `render.yaml` specifies `plan: free` Postgres (expires in 30 days) and `Dockerfile` omits `alembic upgrade head`.
3. **High — Flutter Compile Error in `ai_service.dart`:** `generateAdvisory` and `askQuestion` reference undefined variables (`acreage`, `soilType`, `waterSource`, `cropCandidates`), breaking compilation/static analysis.
4. **High — Phase 3–5 Backend Endpoints Not Yet Wired in Flutter:** Flutter still hits legacy `/api/v1/advisory/crop-recommendations` and missing `/api/v1/market/search`, leaving suitability, yield, 13-category cost, financial comparison, and forecasting inaccessible in the mobile app.
5. **Medium — `DATA_GOV_IN_API_KEY` Missing from `render.yaml` & Un-gated Render Auto-Deploy:** Add key declaration (`sync: false`) and move from blind `autoDeploy` to test-gated Render Deploy Hook.

---

## 9. Recommended Architecture

```
GitHub Push (main / release / feature/*)
   ├──► GitHub Actions: Backend CI
   │       ├── pytest (SQLite + PostgreSQL 16 service container)
   │       ├── alembic upgrade head verification
   │       └── On `main` pass ──► Render Deploy Hook ──► Render Web Service (Python + Alembic)
   │                                                          └── Managed Persistent PostgreSQL
   │                                                              (Paid Render Starter or Neon/Supabase)
   └──► GitHub Actions: Flutter CI/CD
           ├── flutter analyze & flutter test
           ├── Build Release APK (`--dart-define=BACKEND_URL=<verified Render URL>`)
           ├── Upload to Firebase App Distribution (Tester Group: 3–5 devices)
           └── Tag / Release push ──► GitHub Releases (agrikey-latest.apk)
```

---

## 10. Prioritized Implementation Roadmap

1. **P0 — Restore & Verify Render + Persistent PostgreSQL (Manual Dashboard + `render.yaml` Fix):**
   - Check Render Dashboard logs for `agry-key` vs `agry-key-api`, attach a persistent PostgreSQL database (migrate off ephemeral SQLite or expiring 30-day free DB), verify `ENVIRONMENT=staging`, `SECRET_KEY`, `TWILIO_*`, `DATA_GOV_IN_API_KEY`, and deploy branch (`feature/phases-2-5-intelligence` -> merge to `main` via PR), then confirm live `/api/v1/health/liveness`, `/readiness`, and `/api/v1/financial/compare-crops` return HTTP `200`.
2. **P0 — Fix Flutter Compilation Bug (`ai_service.dart`) & Search Route:**
   - Remove erroneous `mockGetCropRecommendations` copy-paste blocks in `AIService.generateAdvisory` / `askQuestion` and point `MarketService.searchCrops` to `/api/v1/market/prices?crop=...`.
3. **P1 — Integrate Phase 3–5 APIs into Flutter:**
   - Create/extend `FinancialService` + crop suitability/yield/cost UI cards cleanly inside `CropAdvisoryScreen` / dedicated comparison flow, honoring `incomplete_data`, `insufficient_historical_data`, `confidence_level`, and farmer input precedence.
4. **P1 — Upgrade CI/CD Pipelines (GitHub Actions):**
   - Add a `postgres:16` service container + Render Deploy Hook step to `backend.yml`.
   - Add Firebase App Distribution (`FIREBASE_APP_ID`, `FIREBASE_CREDENTIAL_FILE_CONTENT` in GitHub Secrets) to `build-mobile-app.yml` for automated delivery to 3–5 tester devices.
5. **P2 — Scheduled Daily Market & Weather Accumulation:**
   - Run a daily GitHub Actions cron or Render Cron Job (`python -m app.cli ingest-data-gov --state Kerala --district Palakkad`) against persistent PostgreSQL to accumulate multi-day history for Phase 2 forecasting & Phase 5 conservative/optimistic scenarios.



## Decision evidence in Flutter (#116)

Dashboard associates verified forecasts with the active crop ID, including on
a saved plot. Each advisory alternative renders its own evidence. Both screens
show source-specific weather and market update times, soil classification and
evidence gaps. Cached time and observation time have separate labels.
Decision plan rankings retain the financial summary for observed quotes,
farmer entries and validated forecasts. Only validated forecasts display
the supplied prediction interval in INR per tonne. Unknown values stay absent.
See `decision_widgets_test.dart` and `responsive_layout_test.dart` for
source, interval, warning and large-text coverage.
