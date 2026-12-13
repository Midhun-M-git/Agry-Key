# Agry-Key — 100-Concurrent-Farmer Load Testing Plan

**Rule:** Never run destructive load tests against production. Execute against a **staging** Render + Supabase environment using synthetic test accounts, and measure HTTP API concurrency separately from LLM concurrency.

---

## 1. Test Tooling & Synthetic Setup

- **Tool:** `Locust` (Python, runs cleanly alongside `backend/.venv`, zero cost).
- **Synthetic Data:** Create 100 synthetic test farmer accounts (`+919999000001`..`+919999000100`) in staging via `TEST_LOGIN_NUMBERS` / seeded test profiles with realistic multi-plot farms. Clean up synthetic records after test runs.

---

## 2. Staged Concurrency Ramp

| Stage | Concurrent Farmers | Spawn Rate | Duration | Goal |
| :---: | :---: | :---: | :---: | :--- |
| **Stage 1** | 10 | 2/sec | 3 min | Baseline latency, DB pool behavior, zero errors |
| **Stage 2** | 25 | 5/sec | 5 min | Verify cache hit rate & Supavisor pooling |
| **Stage 3** | 50 | 5/sec | 5 min | Identify Render `0.1 vCPU` / `512 MB` RAM saturation |
| **Stage 4** | 100 | 10/sec | 5 min | Measure true max sustainable concurrency & p95/p99 |

---

## 3. Realistic Farmer User Journey Weights

1. `POST /api/v1/auth/login` (once per virtual user session) — JWT stored.
2. `GET /api/v1/onboarding/farm` (weight `3`) — Farm profile retrieval.
3. `GET /api/v1/market/prices` & `GET /api/v1/weather` (weight `3`) — Cached/DB reads.
4. `GET /api/v1/data-quality/status` (weight `1`) — Coverage check.
5. `POST /api/v1/decision/plan` (weight `2`) — Decision-plan generation (tests cache hit vs cold MILP solve).
6. **Separate AI Concurrency Test (capped):** Test `POST /api/v1/ai/chat` separately at `5` concurrent users (`max 50 total requests` in staging) to verify semaphore (`5`), atomic PostgreSQL quota enforcement, and graceful `QUOTA_EXHAUSTED` / `AI_UNAVAILABLE` degradation without exhausting free-tier Neurons.

---

## 4. Metrics & Engineering Targets (To Measure, Not Claim)

- **Targets:**
  - Normal read APIs (`GET /onboarding/farm`, `/market/prices`, `/weather`) `p95 <= 2.0s`.
  - Decision-plan API (`POST /api/v1/decision/plan`) `p95 <= 5.0s` (with cache enabled for repeat identical requests).
  - `0%` cross-farmer data leakage (verified by asserting returned `farmer_profile_id` matches logged-in user).
  - `0` unhandled DB connection exhaustion errors (`max_connections=60`).
  - Graceful `200`/`429` structured degradation when AI quota is exhausted.
- **Recorded Outputs:** RPS, median/p95/p99 latency, HTTP 4xx/5xx rate, timeouts, Supabase `pg_stat_activity` connection count, Render RAM/CPU %, cache hit rate, AI latency, and Neurons/tokens consumed.
