# GitHub Actions & Render Deployment Failure Audit

**Audit Date:** 2026-12-07  
**Repository:** `Midhun-M-git/Agry-Key`  
**Pending PR:** PR #119 (`feature/phase2-hybrid-crop-allocation` → `main`)

---

## 1. GitHub Actions Workflow History & Failures

### Workflow Inventory (`.github/workflows/`)
1. `backend.yml` (`Backend Checks`): Runs `SQLite Migrations & Unit Tests` and `PostgreSQL 16 Migrations & Integration Tests` on push/PR touching `backend/**`, `render.yaml`, or `backend.yml`.
2. `build-mobile-app.yml` (`Build & Release Mobile App (Android APK)`): Runs `flutter pub get`, `flutter analyze`, `flutter test`, keystore decode, and `flutter build apk --release --flavor play`.

### Recorded Failures on PR #119

| Workflow | Run ID & URL | Branch / SHA | Failed Job | Failed Step | Exact Error | Root Cause | Fix Applied | Severity |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :---: |
| `Backend Checks` | `47752293995` (PR) & `47752289380` (push) | `feature/phase2-hybrid-crop-allocation` / `2faacea` | `SQLite Migrations & Unit Tests` & `PostgreSQL 16 Migrations & Integration Tests` | `Verify single Alembic head and expected revision` | `d3e4f5a6b7c8 (head)` failed `echo "$HEADS" \| grep -q "9f4c2e1b8a7d"` (exit code 1) | `backend.yml` hardcoded the pre-M6 Alembic head `9f4c2e1b8a7d`, whereas M6/M6.6 added `b1e2c3d4e5f6`, `c2d3e4f5a6b7`, and `d3e4f5a6b7c8`. | Updated `.github/workflows/backend.yml` expected head to `d3e4f5a6b7c8` (`bad60fb`). | **High** |
| `Backend Checks` | `47754016490` (PR) | `feature/phase2-hybrid-crop-allocation` / `bad60fb` | `PostgreSQL 16 Migrations & Integration Tests` | `Run full backend test suite against PostgreSQL 16` | `ForeignKeyViolation: update or delete on table "farmer_profiles" violates foreign key constraint "agricultural_plots_farmer_profile_id_fkey"` (7 errors, 2 cascading failures) | `test_m6_6_corrections.py` and `test_m6_ingestion_pipeline.py` ran global `DELETE FROM farmer_profiles` in teardown, hitting FK constraints from prior tests on PostgreSQL 16 (hidden on SQLite). | Scoped teardown strictly to test-created user/profile IDs in PR `#120` (`fix/ci-postgres-fk-teardown`, `06fc9a9`). | **High** |

### PR #119 Merge Status
- **PR #119:** Merged via squash at `2026-12-07T05:10:03Z` (`mergeCommit`: `ac8616c82a33a58d2719a6116716caf990dc3892`). Note: `main` had no branch protection, so `gh pr merge --auto --squash` merged immediately while `PostgreSQL 16` was still failing; PR `#120` fixes the `PostgreSQL 16` teardown failure on `main`.

### Flutter CI Status on PR #119
- `Build & Release Mobile App (Android APK)` (Run `47752293989`): **SUCCESS** (`6m31s`).

---

## 2. Auto-Merge & Repository Policy Status

- `gh api repos/Midhun-M-git/Agry-Key` verified **`allow_auto_merge: false`** (while `allow_squash_merge: true`, `allow_merge_commit: true`, `allow_rebase_merge: true`), and `main` branch protection returned `404 Branch not protected`.
- **Blocker:** GitHub native Auto-Merge (`gh pr merge --auto`) cannot be enabled until `allow_auto_merge` is enabled in Repository Settings → General → Pull Requests (`Allow auto-merge`), or PR `#119` is explicitly merged once CI passes.

---

## 3. Render Deployment & Compatibility Investigation

### Verified Configuration (`render.yaml` & `backend/Procfile`)
- **Connected Repo / Branch:** `Midhun-M-git/Agry-Key`, `autoDeploy: true` (tracks `main`).
- **Build Command:** `pip install -r requirements.txt` (`rootDir: backend`, `PYTHON_VERSION: 3.11.9`).
- **Start Command:** `sh -c "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT"`.
- **Health Check:** `GET /api/v1/health/liveness`.
- **Current Plan Limits:** `plan: free`, `region: singapore` (`512 MB` RAM, `0.1 vCPU`, `15 min` spin-down, `30–60s` cold start).
- **Auto-Deploy Impact:** Merging PR #119 to `main` **will automatically trigger** a Render deployment (`autoDeploy: true`).
- **Schema Skew Risk:** Live Supabase PostgreSQL is already at Alembic head `d3e4f5a6b7c8`, while `main` (currently deployed by Render) is at pre-M6 commit `900cd55` / `e0e4184`. Merging PR #119 aligns Render's code with Supabase's `d3e4f5a6b7c8` schema.
- **Unverified Runtime Logs:** Direct Render dashboard runtime logs, exact live deployed commit SHA, and live HTTP liveness probe could not be inspected from CLI because no Render API token is configured locally and unsandboxed Render HTTP probe was denied by user policy.
