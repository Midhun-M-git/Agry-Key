# Agry-Key 

Unified Food Economy Intelligence Platform.

[![Build & Release Mobile App](https://github.com/Midhun-M-git/Agry-Key/actions/workflows/build-mobile-app.yml/badge.svg)](https://github.com/Midhun-M-git/Agry-Key/actions/workflows/build-mobile-app.yml)
[![Live Backend API](https://img.shields.io/badge/Render-Live%20API-green?logo=render)](https://agry-key.onrender.com/docs)
[![Download Latest APK](https://img.shields.io/badge/Android%20App-Download%20APK-brightgreen?logo=android)](https://github.com/Midhun-M-git/Agry-Key/releases/latest)

---

## System Architecture

```mermaid
graph TD
    Client[Flutter Mobile Application] -->|JWT Authenticated REST API| Gateway[FastAPI Central Gateway]
    Gateway --> DB[(PostgreSQL Database)]
    Gateway --> DL[Deep Learning Inference Microservice]
    DL --> Model[Crop Disease and Health Classification Models]
    Gateway --> Docs[FastAPI OpenAPI Interactive Documentation]
    
    subgraph DevOps & Automation
        CI[GitHub Actions CI/CD] --> Build[Automated Android APK Compiler]
        Build --> Release[Automated GitHub Release Distribution]
    end
```

---


>  **Instant Mobile Download**: [Click here to download the latest `agrikey-latest.apk`](https://github.com/Midhun-M-git/Agry-Key/releases/latest/download/agrikey-latest.apk) directly on your Android phone!

> [!NOTE]
> This `README.md` is a shared workspace for all engineering teams (Backend, Frontend, Database/Data Integration, and Field Survey Teams). Please maintain your respective section documentation cleanly.


---

## The Problem

Farmers and consumers lack real-time market knowledge — what to grow, when to grow it, and what it is actually worth right now on their land. While raw data exists across government portals, it remains inaccessible because it is complex, text-heavy, and difficult to navigate. Most agri-tech applications are equally hard to use, requiring complex forms and technical literacy that working farmers do not have time for.

---

## What Agry-Key Does

Agry-Key bridges this gap with a voice-first platform that speaks directly to producers in their regional language and local dialect — removing complex forms and technical barriers.

- **Pinpointed Regional Intelligence**: Pinpoint calculations down to the specific district/taluk level for input costs (fuel, fertilizer, labour, electricity, feed, transport) and produce prices.
- **Unified Food Portfolio**: Combines agriculture, livestock, poultry, dairy, and aquaculture under a single profile with cross-sector synergy calculations.
- **Zero-Touch Voice Experience**: Automatically detects location and speaks in the native language — zero typing or menu navigation required.
- **Verified Data & Anti-Fraud**: Direct integration with official primary sources and cryptographic verification for fertilizer prices and produce authenticity.

---

## Project Structure

- `backend/` — FastAPI backend server, dynamic regional plugin engine, and AI intelligence agents.
  - `backend/app/core/regions/` — **Pinpointed Regional Plugin Hierarchy** (`<state>/<district>/`).
- `frontend/` — Cross-platform mobile/web application (Frontend Team).
- `database/` — Database schema definitions, migrations, and live primary dataset ingestion (Database Team).

## Backend Database Setup

Local development uses SQLite by default, so no database server is required. The backend stores the database in `backend/agry_key.db` when `DATABASE_URL` is not set.

1. Copy `backend/.env.example` to `backend/.env`.
2. Set a local `SECRET_KEY` with at least 32 characters.
3. Keep this value for local SQLite development:

  ```env
  DATABASE_URL="sqlite:///./agry_key.db"
  ```

For staging or production, use PostgreSQL and set `DATABASE_URL` to the deployed database connection string. Both `postgresql://` and `postgres://` forms are accepted and normalized to the `psycopg2` driver:

```env
DATABASE_URL="postgresql://postgres:password@db-host:5432/agry_key"
```

Install backend dependencies, apply migrations, seed dummy data, and run tests from the backend directory:

```bash
python -m pip install -r requirements.txt
python -m alembic upgrade head
python -m scripts.seed_db
python -m pytest -q
```

Never commit `backend/.env` or database credentials. The repository `.gitignore` excludes `.env` files and local SQLite databases.

---

## Cloud Deployment (Backend Hosting)

### 1-Click Deployment on Render
The repository includes a ready-to-use [`render.yaml`](file:///Users/midhun/Documents/Agry-Key/render.yaml) blueprint:
1. Sign up / Log in to [Render](https://render.com).
2. Click **New +** > **Blueprint**.
3. Connect your GitHub repository (`Midhun-M-git/Agry-Key`).
4. Render automatically configures the FastAPI web service, installs dependencies, and deploys your backend with a free HTTPS URL (e.g. `https://agry-key-api.onrender.com`).

### Docker & Docker Compose
You can also run or deploy the full stack (FastAPI Backend + DL Microservice) via Docker:
```bash
docker compose up -d --build
```
The backend will be available at `http://localhost:8000` (API docs at `/docs`) and the DL microservice at `http://localhost:7860`.

---

## Automated Mobile App Compilation (GitHub Actions)

A GitHub Actions workflow is configured in [`.github/workflows/build-mobile-app.yml`](file:///Users/midhun/Documents/Agry-Key/.github/workflows/build-mobile-app.yml) to automatically compile the Flutter Android APK:

1. **Automatic Build**: Whenever code is pushed to `Frontend/**` on the `main` branch or a tag (`v*`) is pushed, GitHub Actions compiles the Android release APK.
2. **Manual Build with Custom Backend URL**:
   - Go to the **Actions** tab in your GitHub repository.
   - Select **Build & Release Mobile App (Android APK)**.
   - Click **Run workflow**.
   - (Optional) Provide your hosted `backend_url` (e.g. `https://agry-key-api.onrender.com`) and choose whether to publish a GitHub Release.
3. **Download the APK**:
   - Once the workflow completes, open the workflow run.
   - Download the **`AgriKey-Android-Release-APK`** artifact zip containing `app-release.apk`.
   - Install the APK directly on any Android smartphone!


## Contributing & Regional Plugins

Agry-Key uses a **zero-code-change plugin system** for region-specific datasets:

```
app/core/regions/
 <state>/
     <state>.py              ← State-level provider contract
     <district>/
         district.py         ← Mandi, economic & KVK source declarations
         slang.json          ← Local farming dialect vocabulary
         soil_survey.json    ← Fill-in-the-blanks ground soil test template
```

For detailed guidelines on contributing regional slang or soil survey datasets, see the **[Regional Developer Contribution Guide](file:///d:/Agry-key/backend/app/core/regions/CONTRIBUTING.md)**.

---

## Data Policy & Current Operational Status

### 1. Live & Real Today
- **Agmarknet Live Mandi Rates**: Real-time modal produce prices from Data.gov.in / Agmarknet APIs where mandis are reporting.
- **Open-Meteo Weather Forecasts**: Live temperature, rainfall, and wind forecasts via Open-Meteo API.
- **Farmer Data**: Real farmer-registered land parcels, livestock units, produce inventory, and buyer order transactions.

### 2. Empty / Sourced Benchmark Templates
- **Crop Suitability & Costs**: Empty CSV templates (`crop_suitability_template.csv` and `crop_costs_template.csv`). No rows invented. When benchmarks are missing, the Crop Income Planner fails closed: returns localized "unavailable", displays zero rupee amounts, and defaults to NO crop (especially tomato).
- **Government Schemes**: Sourced schemes default to `verification_status: "unverified"` and are strictly hidden in staging and production until manual verification checks are recorded.

### 3. Tester-Only in Staging
- **SMS Login Allowlist**: `TEST_LOGIN_NUMBERS` (comma-separated E.164) + `TEST_LOGIN_CODE`. Accepted only for listed tester numbers in staging; strictly rejected in production. All other numbers receive HTTP 503 `"SMS login not available yet."`.
- **Translations**: English and Malayalam are reviewed; Tamil, Hindi, and Telugu are labeled as "Unreviewed translation" and hidden in the language picker unless developer tester mode is enabled.
- **Demo Data Seeding**: Removed from startup lifespan entirely; CLI refuses when `is_deployed`.

### 4. Deployed Service Configuration (`render.yaml`)
- **`startCommand`**: `sh -c "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT"`
- **`healthCheckPath`**: `/api/v1/health/liveness`
- **`ENVIRONMENT`**: `staging`
- **`CORS_ORIGINS`**: Explicit domains only (`https://agry-key.onrender.com,https://agrykey.web.app`), never wildcard `*`.

---

## Project Roadmap

The complete project roadmap and active development issues across all teams are tracked on [GitHub Issues](https://github.com/Midhun-M-git/Agry-Key/issues).

---

## License

- **Open Source Community Use**: Licensed under the [GNU AGPLv3](LICENSE) for open-source and non-commercial community contributions.
- **Commercial & Monetary Use**: Any commercial deployment, monetization, or proprietary hosting requires a paid Commercial License from the author (Contact: `mmidhun781@gmail.com`).
