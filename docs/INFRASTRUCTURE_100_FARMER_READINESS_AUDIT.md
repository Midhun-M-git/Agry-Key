# Agry-Key — Zero-Cost 100-Concurrent-Farmer Infrastructure Readiness Audit

**Audit Date:** 2026-12-07  
**Branch Inspected:** `feature/phase2-hybrid-crop-allocation` (`2faacea`, PR #119 open)  
**Mode:** Strictly Read-Only Audit (no source code, migrations, DB records, or deployments modified).

---

## 1. Verified Facts vs Assumptions & Risks

| Category | Status | Details |
| :--- | :---: | :--- |
| **Supabase PostgreSQL (`aws-1-ap-northeast-1.pooler.supabase.com`)** | **Verified Fact** | DB size `14 MB` / `500 MB` free quota; `max_connections = 60`; `active_connections = 8`; RLS enabled on all `49` `public` tables; Alembic head `d3e4f5a6b7c8` applied. |
| **SQLAlchemy Pooling (`backend/app/core/database.py`)** | **Verified Fact** | `QueuePool` with `pool_size=5`, `max_overflow=5` (max 10 connections/worker), `pool_timeout=15s`, `pool_recycle=300s`, `pool_pre_ping=True`, `sslmode=require`. Safe within Supabase's 60-connection limit. |
| **Render Deployment (`render.yaml`)** | **Verified Fact** | `plan: free`, `region: singapore`, `uvicorn app.main:app --host 0.0.0.0 --port $PORT` (1 worker), `512 MB` RAM, `0.1 vCPU`, `15 min` spin-down, `30–60s` cold start, `750 hrs/month`. `autoDeploy: true` tracks `main` (PR #119 is **not** yet merged). |
| **Rate Limiting (`rate_limit.py`)** | **Verified Fact** | Process-local in-memory `RateLimitMiddleware` (`120 req/60s` per IP). Works for 1 Render worker, not shared across instances. |
| **AI Infrastructure (`advisory.py`, `llm_client.py`)** | **Verified Fact** | Legacy `LLM_PROVIDER=huggingface` default in `config.py`, but Hugging Face now provides **$0 free inference credits** (returns 402). No `POST /api/v1/ai/chat` with per-farmer/global PostgreSQL quotas or circuit breaker exists yet. |
| **100-Concurrent-Farmer Capacity** | **Unverified / Assumption** | **Not yet load-tested.** On Render Free (`0.1 vCPU`, `512 MB` RAM), 100 simultaneous `POST /api/v1/decision/plan` (LP/MILP) requests will likely queue or hit CPU/memory contention without caching and concurrency limits. |

---

## 2. Zero-Cost Provider Evaluation (Official Current Limits)

| Provider | Free Tier Allowance | Key Limits & Risks | Role in Agry-Key |
| :--- | :--- | :--- | :--- |
| **Render Free (Web Service)** | `750 hrs/month`, `512 MB` RAM, `0.1 vCPU` | 15-min inactivity spin-down (`30–60s` cold start); ephemeral disk; no always-on background worker. | Existing FastAPI backend host |
| **Supabase Free (PostgreSQL)** | `500 MB` DB, `5 GB` egress/month, `60` direct / `200` Supavisor pooled connections | Pauses after 7 days of inactivity; 2 active free projects max. | Existing canonical PostgreSQL DB |
| **Cloudflare Workers Free** | `100,000 requests/day`, `10 ms` CPU time/invocation | Network `fetch()` wait time does not count toward 10 ms CPU; daily cap resets 00:00 UTC. | Optional AI gateway, credential isolation, edge throttling |
| **Cloudflare Workers AI Free** | `10,000 Neurons/day` (resets 00:00 UTC) | Shared across all models; hard failure once 10,000 Neurons exhausted; smaller 8B models use far fewer Neurons than 70B. | **Primary remote AI inference** |
| **Groq Free Tier** | `~30 RPM`, `1,000 RPD`, `8,000 TPM`, `200,000 TPD` (model-dependent) | Organization-level limits; whichever limit hits first blocks further calls. | **Fallback remote AI inference** |
| **Hugging Face Inference API** | `$0` free Inference Provider credits (Hub metadata only) | Hosted LLM inference returns `402 Insufficient Credits`. | **Not viable** for free inference |

---

## 3. Critical Bottlenecks & Unresolved Risks

1. **Render `main` vs Supabase Schema Skew:** Supabase is at Alembic head `d3e4f5a6b7c8`, while `main` (deployed by Render `autoDeploy`) is behind PR #119. **Action:** Merge PR #119 before any Stage 3 infra branch.
2. **Render Free CPU/RAM Under 100 Concurrent Solves:** `0.1 vCPU` + `512 MB` RAM cannot run 100 simultaneous MILP solves (`scipy`/`pulp`) or heavy `pandas` backtests inside HTTP workers.
3. **In-Memory Quotas & Caches:** Process-local counters reset on Render spin-down/restart; AI daily quotas must be stored atomically in Supabase PostgreSQL.
4. **Background Scheduler on Render Free:** `ENABLE_BACKGROUND_SCHEDULER` inside `uvicorn` stops whenever Render spins down after 15 minutes of inactivity. Scheduled ingestion should be triggered externally via GitHub Actions cron or Cloudflare Cron Trigger calling an admin-authenticated endpoint.
