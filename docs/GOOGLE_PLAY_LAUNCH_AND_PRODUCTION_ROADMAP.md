# Agry-Key — Google Play Store Launch & Production Readiness Roadmap

**Strategic Update Date:** 2026-12-07  
**Primary Objective:** Launch a reliable, production-ready Agry-Key Android application on the **Google Play Store**, removing the strict ₹0/month ceiling in favor of cost-effective, justified paid upgrades where technically required (only purchased/upgraded with explicit user approval).

---

## 1. Completed Governance & CI Milestones

- **PR #120 Reviewed & Merged (`b1dfe5d`):** Verified all 4 required GitHub checks (`SQLite Migrations & Unit Tests` and `PostgreSQL 16 Migrations & Integration Tests` across PR and push runs) passed (`SUCCESS`), confirmed teardown changes remained scoped to test-created user/profile IDs (`+919900112233` and `+919999888877`), and squash-merged into `main`.
- **Branch Protection Enabled on `main`:** Configured `Midhun-M-git/Agry-Key` with `allow_auto_merge: true` and `main` branch protection (`strict: true`, required contexts `["SQLite Migrations & Unit Tests", "PostgreSQL 16 Migrations & Integration Tests"]`, `allow_force_pushes: false`, `allow_deletions: false`, `enforce_admins: false`).

---

## 2. Google Play Store Readiness Audit (Flutter Android)

Inspected `Frontend/android/app/build.gradle.kts`, `Frontend/android/app/src/main/AndroidManifest.xml`, `Frontend/pubspec.yaml`, and `.github/workflows/build-mobile-app.yml`:

| Requirement | Current State | Status | Required Action |
| :--- | :--- | :---: | :--- |
| **Application ID** | `applicationId = "com.example.agrikey"` (`build.gradle.kts:20`) | **BLOCKER (HOLD)** | Google Play rejects `com.example.*`. **Not changed blindly:** no Play Console registration evidence or Play Console API credentials exist in the repo/environment. Confirm whether an app entry already exists in Google Play Console before changing `applicationId` / `namespace`. |
| **Release Bundle Format (`.aab`)** | Added `flutter build appbundle --release --flavor play --android-skip-build-dependency-validation --dart-define=DISTRIBUTION=play` and artifact upload (`AgriKey-Android-Play-AAB`) in `.github/workflows/build-mobile-app.yml` | **ADDED IN CI** | Verified via GitHub Actions PR workflow (local Windows machine lacks JDK 17 / Android SDK 36). Do not publish to Play Store yet. |
| **Release Signing** | `agrikey-release.jks` via GitHub Secrets (`ANDROID_KEYSTORE_BASE64`, debug fallback prohibited) | **READY** | Enable Play App Signing in Google Play Console and upload `.aab` signed with the upload key. |
| **Java / Kotlin Target** | Java 17 / JVM 17 | **READY** | Configured in `build.gradle.kts` and CI workflow. |
| **Permissions (`AndroidManifest.xml`)** | `INTERNET`, `ACCESS_NETWORK_STATE`, `ACCESS_FINE_LOCATION`, `ACCESS_COARSE_LOCATION`, `CAMERA`, `RECORD_AUDIO` | **REVIEW** | Document Data Safety & justification for Location, Camera (crop disease), and Microphone (voice interview) in Play Console. |
| **Privacy Policy & Account Deletion** | Not verified in Play Console | **REQUIRED** | Publish public Privacy Policy URL and in-app/web account deletion path (mandatory Play Store policy). |
| **Target SDK & Version** | `flutter.targetSdkVersion`, `flutter.compileSdkVersion`, `version: 1.0.0+1` | **VERIFY** | Confirm CI Flutter SDK `targetSdkVersion >= 35` (Android 15) for current Play Store policy. |

---

## 3. Render & Supabase Production Readiness Audit

### 3.1 Supabase PostgreSQL (`aws-1-ap-northeast-1.pooler.supabase.com`) — Verified Read-Only
- **Schema & Migration Safety:** `alembic_version` is at `d3e4f5a6b7c8 (head)`, matching CI (`backend.yml`).
- **Capacity & Pooling:** Database size is **14 MB** (of 500 MB Free limit); `max_connections: 60`, `active_connections: 8`. Backend (`render.yaml`) configures `DATABASE_POOL_SIZE=5`, `DATABASE_MAX_OVERFLOW=5`, `DATABASE_POOL_TIMEOUT=15`, `DATABASE_POOL_RECYCLE=300`, `DATABASE_SSL_MODE=require`.
- **Security (RLS):** **49 tables with RLS enabled**, **0 tables with RLS disabled**.
- **Backups & Recovery Gap:** Supabase Free tier includes **no automated daily backups**, **no Point-in-Time Recovery (PITR)**, and **pauses after 7 days of inactivity**.

### 3.2 Render Web Service (`render.yaml`) — Repo Config Verified / Live Runtime Unverified
- **Verified Configuration (`render.yaml`):** `plan: free`, `region: singapore`, `rootDir: backend`, `PYTHON_VERSION: 3.11.9`, `ENVIRONMENT: staging`, `autoDeploy: true`, `healthCheckPath: /api/v1/health/liveness`, `startCommand: sh -c "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT"`.
- **Operational Gaps on Free Tier:** `512 MB` RAM, `0.1 CPU`, 15-minute inactivity spin-down (30–60s cold starts), and no persistent local disk.
- **Unverified Live State (Dashboard Check Required):** Live deployed commit SHA on `agry-key.onrender.com`, runtime logs, and live HTTP liveness status could not be verified from CLI because no Render API token is configured locally and external HTTP probing was not permitted. Inspect the Render dashboard directly to confirm the live commit matches `main`.

---

## 4. Cost Comparison: Render Paid Compute & Supabase Pro (Approval Required Before Spend)

| Service & Tier | Monthly Cost | Compute / Storage Specs | Backups & Reliability | Recommendation |
| :--- | :--- | :--- | :--- | :--- |
| **Render Free** *(current)* | **$0/mo** | `0.1 CPU`, `512 MB` RAM | Spins down after 15 min idle (30–60s cold start) | Dev/testing only; unsuitable for Play Store launch |
| **Render Starter** | **$7/mo** | `0.5 CPU`, `512 MB` RAM | Always-on (zero cold starts), prorated to the second | **Recommended for Play Store launch** |
| **Render Standard** | **$25/mo** | `1 CPU`, `2 GB` RAM | Always-on, higher concurrency / ML & MILP headroom | Upgrade only if `512 MB` RAM or `0.5 CPU` bottlenecks under load |
| **Supabase Free** *(current)* | **$0/mo** | `500 MB` DB | **No automated backups**, **7-day inactivity pause** | Risk of data loss & downtime; not production-safe |
| **Supabase Pro** | **$25/mo** *(base)* | `8 GB` DB, `250 GB` egress, `100k` MAUs, `$10` compute credit | **No 7-day pause**, **automated daily backups (7-day retention)** | **Recommended for production** |
| **Supabase PITR Add-on** *(optional)* | **+$100/mo** *(7-day)* | Point-in-Time Recovery (14-day ~$200/mo, 28-day ~$400/mo) | Rollback to any second | Defer until transaction volume justifies sub-daily RPO |

> **Governance Rule:** Do **not** purchase, upgrade, or trigger paid deployments without explicit user approval.  
> **Estimated Minimum Production Baseline (if approved):** Render Starter (`$7/mo`) + Supabase Pro (`$25/mo`) = **`$32/mo`**.

---

## 5. Next Recommended Actions (In Order)

1. **Confirm Google Play Console Status:** Verify in Play Console whether an app package is already registered; then replace `com.example.agrikey` with the final production `applicationId`.
2. **Verify Render Live Deployment:** Check the Render dashboard for `agry-key` to confirm the live commit SHA, `/api/v1/health/liveness` status, and recent runtime logs.
3. **Approve Infrastructure Upgrades (When Ready):** Approve Render Starter (`$7/mo`) and Supabase Pro (`$25/mo`) before public Play Store launch.
4. **Deferred Scope (Preserving M1–M6):** Optional AI chat (`POST /api/v1/ai/chat`) and large caching changes remain intentionally unstarted until core Play release & production readiness are signed off.
