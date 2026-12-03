# Agry-Key — Supabase Readiness Stage 1 Implementation Report

**Branch:** `feature/phases-2-5-intelligence`  
**Alembic Head:** `d2aca55c32fa` (single linear head, 12 existing migrations preserved unmodified)  
**Scope:** Backend compatibility, Alembic URL precedence & SSL handling, PostgreSQL connection pooling, GitHub Actions PostgreSQL 16 CI/CD, and Render/environment configuration prep prior to live Supabase cutover.

---

## 1. Files Modified & Created

### Modified Tracked Files (9 files)
1. `backend/app/core/config.py`
2. `backend/app/core/database.py`
3. `backend/app/main.py`
4. `backend/alembic/env.py`
5. `backend/tests/conftest.py`
6. `backend/tests/test_database.py`
7. `backend/.env.example`
8. `render.yaml`
9. `.github/workflows/backend.yml`

### New Documentation File
- `docs/SUPABASE_IMPLEMENTATION_PHASE1_REPORT.md` (this report)

### Preserved Unmodified
- All 12 existing migration files in `backend/alembic/versions/` (`7e3c0ece8abe` through `d2aca55c32fa`).
- `backend/alembic.ini` (`sqlalchemy.url = sqlite:///./agry_key.db` retained strictly as last fallback).
- Local `backend/agry_key.db` and `.env` (untouched; never printed or committed).
- All Flutter files and Phase 2–5 intelligence/financial services.

---

## 2. Changes Made

- **`backend/app/core/config.py`**:
  - Added `normalize_database_url_value(raw_url: str) -> str` converting `postgres://` and `postgresql://` prefixes to `postgresql+psycopg2://` while leaving `sqlite://...` and `postgresql+psycopg2://...` untouched.
  - Added `redact_database_url(raw_url: Optional[str]) -> str` masking embedded passwords (`***`) before logging.
  - Added PostgreSQL pool/SSL configuration fields to `Settings`:
    - `DATABASE_POOL_SIZE: int = 5` (`ge=1, le=50`)
    - `DATABASE_MAX_OVERFLOW: int = 5` (`ge=0, le=50`)
    - `DATABASE_POOL_TIMEOUT: int = 15` (`ge=1, le=120`)
    - `DATABASE_POOL_RECYCLE: int = 300` (`ge=30, le=3600`)
    - `DATABASE_SSL_MODE: Optional[str] = None`
- **`backend/app/core/database.py`**:
  - Added `build_ssl_connect_args(database_url, *, is_deployed=False, explicit_ssl_mode=None)` and `build_engine_options(...)`.
  - Applied dialect-specific SQLAlchemy `create_engine` options (`engine_options`) and logged `redact_database_url(effective_database_url)`.
- **`backend/app/main.py`**:
  - Added `get_expected_alembic_heads()` and `verify_deployed_schema_migrated(target_engine=engine) -> None` to verify `alembic_version` exists, has applied revision rows, and matches the expected Alembic migration head(s) defined in `backend/alembic.ini` / `backend/alembic/versions/`.
  - Gated `Base.metadata.create_all(bind=engine)` inside `lifespan()` to `if not settings.is_deployed:`, running `verify_deployed_schema_migrated(engine)` in deployed environments (`staging`, `production`, etc.).
- **`backend/alembic/env.py`**:
  - Implemented explicit URL resolution precedence (`os.environ.get("DATABASE_URL")` > `settings.DATABASE_URL` > `config.get_main_option("sqlalchemy.url")`), passed through `normalize_database_url_value(...)` with `%` escaping (`db_url.replace("%", "%%")`).
  - Wired `build_ssl_connect_args(...)` into `run_migrations_online()` alongside `pool.NullPool`.
- **`backend/tests/conftest.py` & `backend/tests/test_database.py`**:
  - Added safe `CI_TEST_DATABASE_URL` opt-in restricted strictly to local/CI hosts (`localhost`, `127.0.0.1`, `postgres`), retaining a disposable temp SQLite database by default.
  - Added 4 unit/integration tests covering URL normalization/redaction, SQLite vs PostgreSQL/Supabase engine options & SSL behavior, deployed `lifespan()` `create_all` suppression + `alembic_version` verification, and `alembic upgrade head --sql` URL precedence with `postgres://`.
- **`render.yaml` & `backend/.env.example`**:
  - Updated `agry-key-api` env vars to decouple `DATABASE_URL` (`sync: false`) from `agry-key-db` for external Supabase provisioning while keeping the legacy `agry-key-db` declaration intact with a preservation warning comment until cutover is verified.
  - Documented Supabase Session Pooler IPv4 format and pool/SSL variables in `backend/.env.example`.
- **`.github/workflows/backend.yml`**:
  - Replaced single-job SQLite CI with dual-job CI (`sqlite-tests` + `postgres-tests` backed by `postgres:16`).

---

## 3. Database Initialization Behavior

- **Local / Test (`settings.is_deployed == False`, i.e., `ENVIRONMENT` in `development`, `dev`, `test`, `testing`, `local`)**:
  - `lifespan()` runs `Base.metadata.create_all(bind=engine)` for convenience in local/hermetic test runs, preserving existing local workflow and tests (`test_no_seeding_happens_at_startup`).
- **Deployed (`settings.is_deployed == True`, e.g., `staging`, `production`)**:
  - `Base.metadata.create_all(bind=engine)` is skipped.
  - `verify_deployed_schema_migrated(engine)` inspects the database and raises `RuntimeError` if `alembic_version` is missing, empty, or does not match `get_expected_alembic_heads()`, preventing silent schema drift when Render executes `alembic upgrade head && uvicorn app.main:app ...`.

---

## 4. Alembic URL Configuration

- **Resolution precedence in `backend/alembic/env.py`**:
  1. `os.environ.get("DATABASE_URL")` (highest priority — overrides `.env` and `alembic.ini` during CI/Render migrations)
  2. `settings.DATABASE_URL`
  3. `config.get_main_option("sqlalchemy.url")` (final fallback in `backend/alembic.ini`)
- **Driver & syntax handling**:
  - `normalize_database_url_value()` converts `postgres://` and `postgresql://` -> `postgresql+psycopg2://`.
  - `.replace("%", "%%")` prevents ConfigParser interpolation failures on URL-encoded database passwords.
  - `run_migrations_online()` uses `pool.NullPool` and forwards `build_ssl_connect_args(...)` as `connect_args`.

---

## 5. PostgreSQL Pooling Configuration

In `backend/app/core/database.py` (`build_engine_options`):
- **SQLite (`sqlite:///...`)**:
  - Sets `pool_pre_ping=True` and `connect_args={"check_same_thread": False}`.
  - Explicitly omits `pool_size`, `max_overflow`, `pool_timeout`, and `pool_recycle` to avoid invalid dialect arguments.
- **PostgreSQL (`postgresql+psycopg2://...`)**:
  - `pool_pre_ping=True` (detects stale/dropped connections before query execution)
  - `pool_size=5` (`DATABASE_POOL_SIZE`)
  - `max_overflow=5` (`DATABASE_MAX_OVERFLOW`, max 10 concurrent connections per worker instance — conservative for Supabase Session Pooler limits)
  - `pool_timeout=15` (`DATABASE_POOL_TIMEOUT`)
  - `pool_recycle=300` (`DATABASE_POOL_RECYCLE`, refreshes connections every 5 minutes before idle termination)

---

## 6. SSL Configuration

In `backend/app/core/database.py` (`build_ssl_connect_args`):
1. Returns `{}` for SQLite URLs.
2. Preserves an explicit `?sslmode=...` query parameter in `DATABASE_URL` (e.g., `?sslmode=disable` for tests or `?sslmode=verify-full`) by returning `{}`.
3. Otherwise honors `DATABASE_SSL_MODE` when set (`{"sslmode": explicit_ssl_mode.strip()}`).
4. Otherwise automatically returns `{"sslmode": "require"}` if hostname ends with `.supabase.co` / `.supabase.com` **or** `settings.is_deployed` is `True`.
5. Returns `{}` for local/CI PostgreSQL (`localhost`, `127.0.0.1`, `postgres`) when `is_deployed=False` and no explicit SSL mode is set.

---

## 7. PostgreSQL CI Implementation

`.github/workflows/backend.yml` triggers on `push` and `pull_request` touching `backend/**`, `render.yaml`, or `.github/workflows/backend.yml`, running two jobs on `ubuntu-latest` with Python `3.11`:
1. **`sqlite-tests` (`SQLite Migrations & Unit Tests`)**:
   - Checks single Alembic head equals `d2aca55c32fa`.
   - Runs `alembic upgrade head`, `alembic current`, `alembic check`.
   - Runs full `pytest -q` against SQLite.
2. **`postgres-tests` (`PostgreSQL 16 Migrations & Integration Tests`)**:
   - Spins up `postgres:16` service container (`pg_isready` healthchecked) with `agrykey_test`.
   - Verifies single Alembic head equals `d2aca55c32fa`.
   - Runs `alembic upgrade head`, `alembic current`, `alembic check` against PostgreSQL 16.
   - Creates a disposable `agrykey_roundtrip` database, verifies `alembic upgrade head` -> `alembic downgrade base`, and drops `agrykey_roundtrip`.
   - Runs full `pytest -q` with `CI_TEST_DATABASE_URL` pointing to `localhost:5432/agrykey_test`.

---

## 8. Migration Validation Results

### VERIFIED (Executed Locally in This Environment)
- **Alembic head/state on local SQLite (`backend/agry_key.db`)**:
  - `alembic heads` -> `d2aca55c32fa (head)` (single head)
  - `alembic current` -> `d2aca55c32fa (head)`
  - `alembic check` -> `No new upgrade operations detected.` (exited `0`)
- **Disposable SQLite full lifecycle roundtrip** (`DATABASE_URL` pointing to temp SQLite DB):
  - `alembic upgrade head` -> exit `0`
  - `alembic current` -> `d2aca55c32fa (head)`
  - `alembic check` -> exit `0` (`No new upgrade operations detected.`)
  - `alembic downgrade base` -> exit `0` (all 12 revisions reversed)
  - `alembic upgrade head` -> exit `0`
- **Offline PostgreSQL DDL generation + URL normalization** (`DATABASE_URL="postgres://postgres:fake_pw@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres"` -> `alembic upgrade head --sql`):
  - Context used `PostgresqlImpl`, normalized `postgres://` -> `postgresql+psycopg2://` without error, generated `1158` lines across all 12 revisions (`7e3c0ece8abe` -> `d2aca55c32fa`), exited `0`.

### NOT VERIFIED (No Local PostgreSQL 16 Server / Live Supabase Connection)
- **Live PostgreSQL 16 execution** of `alembic upgrade head`, `alembic check`, `alembic downgrade base`, and `pytest` against a running `postgres:16` server was **NOT verified locally** because no PostgreSQL server runs inside the local Windows workspace; it is configured to run in GitHub Actions `postgres-tests`.
- **Live Supabase connection / TLS handshake / Render deployment** was **NOT executed** (intentional per Stage 1 non-destructive scope).

---

## 9. Existing Test Results

- **Targeted readiness & safety test run** (`pytest backend/tests/test_database.py backend/tests/test_safety_guards.py -v`):
  - **10 passed, 0 failed, 2 warnings in 5.42s**.
- **Full backend test suite after final edit** (`pytest backend/tests/ -q`):
  - **144 passed, 0 failed, 0 skipped, 2 warnings in 13.02s** (Python `3.10.11` local venv).
  - Pre-existing warnings only: Starlette `httpx` deprecation warning in `fastapi/testclient.py` and `google.api_core` Python 3.10 notice.
  - All Phase 2–5 intelligence, suitability, yield, cultivation cost, financial optimizer, auth, market, order, and safety guard tests pass cleanly.

---

## 10. Any Remaining Issues / Caveats

1. **PostgreSQL Native `ENUM` Types on Full Downgrade (`downgrade base`)**:
   - Inspection of `backend/alembic/versions/` shows native SQLAlchemy `Enum(...)` types (`userrole`, `verificationtier`, `orderstatus`, `alerttype`, `paymentstatus`) in `7e3c0ece8abe_initial_schema.py`, `d7e6f5a4b3c2_add_orders.py`, `f9a8b7c6d5e4_add_notifications.py`, and `ff2d84f67abe_add_source_id_provenance_columns_and_.py` with no `DROP TYPE` calls in migration downgrades.
   - On PostgreSQL (unlike SQLite), dropping tables via `downgrade base` leaves enum types in the database unless dropped separately. In CI `postgres-tests`, this is isolated to the disposable `agrykey_roundtrip` database, whereas a re-`upgrade head` on the same DB after `downgrade base` could encounter `type "..." already exists`. Preserved existing migrations untouched per Stage 1 requirements.
2. **CI `postgres-tests` awaits first GitHub Actions push/PR run** on branch `feature/phases-2-5-intelligence` to confirm green live PostgreSQL 16 execution.
3. **Database contents migration (`agry-key-db` -> Supabase)** is Stage 2 (not part of Stage 1 compatibility work).

---

## 11. Exact Environment Variable Names Needed

### Render Service (`agry-key-api`)
- `DATABASE_URL` *(secret, set manually in Render Dashboard; `sync: false` in `render.yaml`)*
- `DATABASE_POOL_SIZE` = `"5"`
- `DATABASE_MAX_OVERFLOW` = `"5"`
- `DATABASE_POOL_TIMEOUT` = `"15"`
- `DATABASE_POOL_RECYCLE` = `"300"`
- `DATABASE_SSL_MODE` = `"require"`
- `ENVIRONMENT` = `"staging"` *(or `"production"` when cutting over)*
- `SECRET_KEY` *(secret, `generateValue: true`)*
- `DATA_GOV_IN_API_KEY`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER`, `TWILIO_VERIFY_SERVICE_SID`, `TEST_LOGIN_NUMBERS`, `TEST_LOGIN_CODE`, `DL_FORECAST_SERVICE_TOKEN`, `HUGGINGFACE_API_KEY` *(existing secret/config vars)*

### GitHub Actions CI (`.github/workflows/backend.yml` — self-contained, no external secrets needed)
- `ENVIRONMENT="test"`
- `SECRET_KEY` (CI-only dummy key defined in workflow)
- `DATABASE_URL` (SQLite path in `sqlite-tests`; local `postgres:16` URL in `postgres-tests`)
- `CI_TEST_DATABASE_URL` (used in `postgres-tests` pytest step; restricted by `conftest.py` to `localhost` / `127.0.0.1` / `postgres`)

### Local Development (`backend/.env` — never commit)
- `ENVIRONMENT="development"`
- `DATABASE_URL="sqlite:///./agry_key.db"` *(or local Postgres URL)*
- Optional overrides: `DATABASE_POOL_SIZE`, `DATABASE_MAX_OVERFLOW`, `DATABASE_POOL_TIMEOUT`, `DATABASE_POOL_RECYCLE`, `DATABASE_SSL_MODE`

---

## 12. Manual Supabase Setup Steps

1. Create a Supabase project in the same cloud region as Render (`Singapore` / `ap-southeast-1`, matching `region: singapore` in `render.yaml`).
2. Record the database password in a secure secrets manager (never in Git or `.env.example`).
3. Open **Connect -> Session Pooler** in the Supabase Dashboard (port `5432`, IPv4-compatible `aws-0-<region>.pooler.supabase.com`) — **do not** use direct IPv6-only `db.<ref>.supabase.co` from Render free tier, and **do not** use Transaction Pooler (`:6543`) because SQLAlchemy/Alembic DDL & session state rely on session semantics.
4. Format the connection string as:
   `postgresql+psycopg2://postgres.[PROJECT-REF]:[URL-ENCODED-PASSWORD]@aws-0-[REGION].pooler.supabase.com:5432/postgres?sslmode=require`
5. Before pointing Render production traffic at Supabase, run migrations once against Supabase (or let `startCommand` apply cleanly on an empty DB):
   `alembic upgrade head` (and verify `alembic current` shows `d2aca55c32fa`), then migrate/verify required data in Stage 2.

---

## 13. Manual Render Configuration Steps

1. Keep the legacy Render PostgreSQL instance `agry-key-db` active and unmodified until Supabase cutover is verified.
2. In Render Dashboard -> **`agry-key-api`** -> **Environment**:
   - Set `DATABASE_URL` to the Supabase Session Pooler IPv4 URI (`?sslmode=require`).
   - Confirm `DATABASE_POOL_SIZE=5`, `DATABASE_MAX_OVERFLOW=5`, `DATABASE_POOL_TIMEOUT=15`, `DATABASE_POOL_RECYCLE=300`, `DATABASE_SSL_MODE=require`, and `DATA_GOV_IN_API_KEY` are set.
3. Push `feature/phases-2-5-intelligence` (or target branch) to GitHub and verify both GitHub Actions jobs (`sqlite-tests` and `postgres-tests`) pass on `ubuntu-latest`.
4. Trigger/observe Render deploy and confirm:
   - Startup executes `alembic upgrade head` cleanly (`alembic_version` at `d2aca55c32fa`).
   - `GET /api/v1/health/liveness` returns healthy.
   - Deployed startup does **not** run `Base.metadata.create_all`.

---

## 14. Rollback Instructions

Because Stage 1 adds **zero Alembic migrations** and preserves `d2aca55c32fa` and `agry-key-db`:
1. **Runtime DB Rollback (Zero-Code)**: In Render Dashboard -> `agry-key-api` -> **Environment**, change `DATABASE_URL` back to `agry-key-db`'s Internal Database URL and redeploy. Both databases remain at schema revision `d2aca55c32fa`.
2. **Code Rollback**: If reverting the Stage 1 commit before Supabase cutover, `git revert <stage1-commit>` restores `render.yaml` (`fromDatabase: agry-key-db`), `database.py`, `alembic/env.py`, and `main.py` cleanly without touching any database schema or migration revisions.

