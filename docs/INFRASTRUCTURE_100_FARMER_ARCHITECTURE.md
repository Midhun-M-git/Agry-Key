# Agry-Key — Zero-Cost 100-Concurrent-Farmer Architecture & Implementation Plan

**Target Budget:** ₹0/month  
**Prerequisite:** PR #119 (`feature/phase2-hybrid-crop-allocation` → `main`) must be reviewed and merged before Stage 3 implementation begins.

---

## 1. Target System Architecture

```text
Flutter Android App (Lightweight: No local LLM, Riverpod + GoRouter, HTTP timeouts + retry)
        │
        ▼
FastAPI Backend on Render Free (1 worker, GZip compression, bounded pool 5+5, request timeouts)
        │
        ├───────────────────────────────┬───────────────────────────────┐
        ▼                               ▼                               ▼
Supabase PostgreSQL             PostgreSQL Cache & Quota       AI Gateway (Optional CF Worker
(500 MB, Supavisor :6543/:5432,  Tables (Decision cache,        or direct server-side HTTPS)
 RLS enabled on all 49 tables)   AI daily quota atomic RPC)             │
                                                                ┌───────┴───────┐
                                                                ▼               ▼
                                                        Cloudflare Workers AI  Groq Free Tier
                                                        (Primary: 10k N/day)   (Fallback: 1k RPD)
```

---

## 2. Backend Performance & Caching Design (Zero Paid Redis)

### 2.1 Database Connection & Query Optimisation
- Keep `DATABASE_POOL_SIZE=5`, `DATABASE_MAX_OVERFLOW=5`, `pool_pre_ping=True`, `pool_recycle=300` (max 10 connections per Render worker, well below Supabase's 60 direct / 200 pooled limit).
- Use Supabase **Supavisor** (`:6543` transaction mode or `:5432` session mode) in `DATABASE_URL` on Render.
- Enforce explicit pagination (`limit <= 100`) on `/api/v1/market/prices`, `/api/v1/market/history`, `/api/v1/models/predictions`, and `/api/v1/weather/history`.
- Enable `GZipMiddleware(minimum_size=1000)` in `app/main.py` to stay well under Supabase/Render egress limits.

### 2.2 Deterministic Cache Design (PostgreSQL + Bounded In-Memory)
- **Crop Reference Data (`AgriculturalDataService`):** Static in-memory (read-only, zero cross-farmer risk).
- **Weather & Market Snapshots:** Already persisted in PostgreSQL (`weather_observations`, `market_price_trends`) with `fetched_at` and `data_quality`. Never serve `STALE` market prices as `LIVE`.
- **Decision Plan Cache (`decision_plan_cache` table in PostgreSQL — Proposed):**
  - Keyed by `(farmer_profile_id, SHA256(normalized_request_inputs + farm_updated_at + market_latest_date + weather_latest_date + model_version_stamp))`.
  - **Strict Isolation:** Queries always filter by `farmer_profile_id == authenticated_farmer.id`.
  - **Deterministic Invalidation:** Any change to farm area, plots, crops, water/budget, market/weather `latest_observation_date`, or promoted `ForecastModelVersion` produces a new hash key; TTL `<= 6 hours`; failed/error responses are never cached.
  - **Cache Failure Fallback:** If cache read/write fails, log warning and compute normally via M1–M5.

### 2.3 Asynchronous Processing Without Paid Queues
- Render Free spins down after 15 minutes of inactivity, so in-process `asyncio` loops are unreliable.
- **Proposed Zero-Cost Replacement:** Keep `ENABLE_BACKGROUND_SCHEDULER=False` on Render Free and trigger `POST /api/v1/admin/ingestion/run-cycle` (idempotent, lock-guarded) from a **GitHub Actions scheduled workflow** (free for public repos, or 2,000 mins/month private) or **Cloudflare Worker Cron Trigger**.

---

## 3. Stage 2 Implementation Preparation (Exact Files & Plan)

> **Status:** Proposed only — waiting for PR #119 merge and explicit user approval.

| Component | Exact Files to Modify / Create | Purpose |
| :--- | :--- | :--- |
| **GZip & Health** | `backend/app/main.py` | Add `GZipMiddleware(minimum_size=1000)` |
| **Decision Cache & AI Quotas** | `backend/app/models/ai_and_cache.py` *(new)*, `backend/alembic/versions/` *(new migration after `d3e4f5a6b7c8`)* | `decision_plan_cache` and `ai_usage_quotas` (atomic PostgreSQL counters) |
| **AI Grounded Service & Endpoint** | `backend/app/services/ai_assistant_service.py` *(new)*, `backend/app/routers/ai.py` *(new)* | `POST /api/v1/ai/chat` with auth, quotas, circuit breaker, CF Workers AI + Groq fallback |
| **Decision Caching** | `backend/app/services/decision_orchestration_service.py` | Hash-keyed cache lookup/store preserving all M1–M5 contracts |
| **Flutter AI & Retry** | `Frontend/lib/services/ai_service.dart`, `Frontend/lib/screens/crop_advisory_screen.dart` | Call `/api/v1/ai/chat`, handle quota exhaustion & `AI_UNAVAILABLE` gracefully |
| **Load Tests** | `backend/tests/load/locustfile.py` *(new)* | Staged 10/25/50/100 concurrent farmer Locust suite |
| **Dependencies** | None required (reuse `httpx`, `sqlalchemy`, `fastapi`; `locust` dev-only) | Zero paid dependencies |
