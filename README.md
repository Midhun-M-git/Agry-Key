# Agry-Key

**Unified food economy and agriculture intelligence platform**

Agry-Key combines a Flutter mobile application, a FastAPI backend, and a deep-learning microservice to help producers access regional market prices, weather forecasts, farm-planning information, and crop-health intelligence.

[![Build & Release Mobile App](https://github.com/Midhun-M-git/Agry-Key/actions/workflows/build-mobile-app.yml/badge.svg)](https://github.com/Midhun-M-git/Agry-Key/actions/workflows/build-mobile-app.yml)
[![Live Backend API](https://img.shields.io/badge/Render-Live%20API-green?logo=render)](https://agry-key.onrender.com/docs)
[![Download Latest APK](https://img.shields.io/badge/Android-App%20Download-brightgreen?logo=android)](https://github.com/Midhun-M-git/Agry-Key/releases/latest)

## Features

- **Regional market intelligence** — mandi prices and localized economic inputs.
- **Voice-first experience** — regional-language interactions designed to reduce form and menu navigation.
- **Unified farm portfolio** — agriculture, livestock, poultry, dairy, and aquaculture information in one profile.
- **Weather information** — temperature, rainfall, and wind forecasts through Open-Meteo.
- **GPS-first farm mapping** — location setup starts a map centered on the user's coordinates, with plot boundaries validated and saved from the mobile app.
- **Plot auto-analysis** — mapped plot coordinates produce soil, water, crop-suitability, and weather-zone insights with explicit data gaps.
- **Crop cost and profit intelligence** — estimates cultivation costs and returns, checks budget fit, and ranks crop recommendations using available price, yield, and cost evidence.
- **Data verification controls** — explicit handling for sourced, empty, and unverified datasets.
- **API documentation** — interactive Swagger and ReDoc interfaces for backend APIs.

## Live flow animation

This looping animation follows the mobile flow from plot mapping to cost-aware crop recommendations. The center panel walks through the prediction algorithm: suitability and yield, itemized costs and market price, revenue and profit calculations, evidence checks, and risk/budget ranking. Phone screens are illustrative; actual results depend on available data and farmer inputs.

<p align="center">
  <img src="docs/assets/gps-plot-analysis-flow.gif" alt="Animated farm workflow with GPS plot mapping, profit prediction algorithm, and crop recommendations" width="100%">
</p>

## Architecture

This overview shows the main components and their integrations. Optional or externally hosted services may need separate configuration.

```mermaid
flowchart LR
    Farmer[Farmer or producer] --> App[Flutter mobile app]
    App -->|Capture or confirm location| Location[Location setup]
    Location -->|Valid GPS coordinates| Map[Farm map measurement]
    Map -->|Validate plot polygon| API[FastAPI backend]
    Map -->|POST mapped plot boundary| API
    Map -->|POST plot centroid and area| Analyse[Plot auto-analysis screen]
    Analyse -->|POST /api/v1/onboarding/plots/auto-analyse| API
    Farmer --> Profit[Profit Intelligence screen]
    Profit -->|Season, risk tolerance, optional budget| ProfitAPI[POST /api/v1/profit/predict]
    ProfitAPI --> API
    API --> DB[(SQLite locally / PostgreSQL when configured)]
    API --> Geo[Geographic location resolution]
    API --> Soil[Soil survey and crop datasets]
    API --> Climate[Weather zone data]
    API --> Economics[Regional yield, prices and cultivation costs]
    API --> Market[Market data providers]
    API --> Weather[Open-Meteo]
    API --> DL[Price forecasting microservice]
    DL --> Forecast[Forecast response]
    Forecast --> API
    API --> Analyse
    Analyse -->|Soil, water, crops, weather and data gaps| App
    API -->|Estimated costs, profit, budget fit and crop recommendations| Profit
    API -->|Saved plot and canonical measurements| App
    App --> Farmer

    subgraph Delivery[Build and release]
      Source[GitHub source changes] --> Actions[GitHub Actions]
      Actions --> APK[Android APK artifact]
      APK --> Release[GitHub Release]
    end
```

### Typical user request flow

```mermaid
sequenceDiagram
    actor User as Farmer / user
    participant App as Flutter app
    participant Location as Location setup
    participant Map as Farm map
    participant Analyse as Plot auto-analysis
    participant Profit as Profit Intelligence
    participant API as FastAPI backend
    participant Data as Database or data provider
    participant Forecast as DL microservice

    User->>App: Select feature or submit request
    alt GPS-first farm setup
        App->>Location: Open location setup
        Location->>App: Capture valid GPS coordinates
        App->>Map: Open map at the GPS coordinate
        User->>Map: Trace or place plot boundary
        Map->>API: POST /plots/validate
        API-->>Map: Return canonical area and geometry
        Map->>API: POST /plots/mapped
        API-->>App: Return canonical area and saved plot
        App->>Analyse: Open analysis with centroid and measured area
        Analyse->>API: POST /plots/auto-analyse
        API->>Data: Resolve available soil, crop, water and climate data
        Data-->>API: Return datasets or explicit data gaps
        API-->>Analyse: Return analysis and missing-data reasons
        Analyse-->>User: Show plot results or unavailable values
        User->>Profit: Select season, risk tolerance and optional budget
        Profit->>API: POST /api/v1/profit/predict
        API->>Data: Get crop yield, market prices and cultivation costs
        Data-->>API: Return available estimates and evidence coverage
        API-->>Profit: Return cost, profit, budget fit and ranked recommendations
        Profit-->>User: Compare suitable crop options and confidence
    else Request needs stored data
        API->>Data: Read or update relevant records
        Data-->>API: Return records or result
    else Request needs an external data source
        API->>Data: Fetch available source data
        Data-->>API: Return available data
    else Request needs a forecast
        API->>Forecast: Request prediction
        Forecast-->>API: Return forecast result
    end
    API-->>App: Return response with availability/status
    App-->>User: Display result
```

### Profit prediction algorithm

The `POST /api/v1/profit/predict` pipeline resolves the saved farm and environmental context, then evaluates each eligible crop using Agry-Key's suitability, yield, cultivation-cost, and market-price services. The prediction is evidence-gated: missing cost categories are not treated as zero, and incomplete or low-confidence projections are not promoted as reliable recommendations.

```mermaid
flowchart TD
    Request[Farm area, location, season, risk tolerance and optional budget] --> Context[Resolve soil, weather and farm context]
    Context --> Crops[Select supported crop candidates]
    Crops --> Suitability[Assess crop suitability]
    Suitability --> Yield[Estimate yield range and total production]
    Yield --> Costs[Estimate itemized cultivation costs; retain unknown categories]
    Costs --> Price[Resolve observed market price or permitted validated forecast]
    Price --> Marketable[Convert units and apply marketable-yield percentage]
    Marketable --> Revenue[Expected revenue = marketable production x expected price]
    Costs --> TotalCosts[Total costs = cultivation investment + selling expenses]
    Revenue --> Profit[Net profit = revenue - total costs; ROI = net profit / total costs]
    TotalCosts --> Profit
    Profit --> Evidence{Complete projection, all costs accounted for, and HIGH or MEDIUM confidence?}
    Evidence -->|Yes| Rank[Rank by expected net profit and derive risk / budget recommendations]
    Evidence -->|No| Partial[Show as incomplete or directional; do not promote as a reliable winner]
    Rank --> Scenarios{Validated forecast interval or at least 3 historical price dates?}
    Scenarios -->|Yes| Range[Calculate conservative, expected and optimistic scenarios]
    Scenarios -->|No| Omit[Leave scenario ranges unavailable]
    Range --> Result[Return ranked crops, costs, profit, ROI and evidence status]
    Omit --> Result
    Partial --> Result
```

Recommendation categories include best expected profit, risk-adjusted option, lowest investment, and budget-compatible option when reliable evidence supports them. Risk-adjusted ranking uses the conservative scenario for low risk tolerance, expected profit for high tolerance, and a conservative/expected blend otherwise. Incomplete projections remain visible with caveats; missing data is not fabricated.

Implementation: [`profit_intelligence_service.py`](backend/app/services/profit_intelligence_service.py) orchestrates the pipeline and recommendation rules; [`financial_decision_service.py`](backend/app/services/financial_decision_service.py) evaluates crop-level inputs, financial formulas, confidence, and scenario ranges.

### Data trust and availability flow

```mermaid
flowchart TD
    Start[Feature requests data] --> Source{Is a source or dataset configured?}
    Source -->|No| Missing[Report unavailable; do not invent values]
    Source -->|Yes| Verify{Is the data verified for this environment?}
    Verify -->|No| Restrict[Keep restricted or label as unverified]
    Verify -->|Yes| Use[Use data and indicate its source/status]
    Missing --> Result[Return a transparent result]
    Restrict --> Result
    Use --> Result
```

### Android build and release flow

```mermaid
flowchart LR
    Change[Change under Frontend/ or manual workflow run] --> Workflow[GitHub Actions workflow]
    Workflow --> Build[Build Android release APK]
    Build --> Success{Build succeeds?}
    Success -->|No| Logs[Inspect workflow logs]
    Success -->|Yes| Artifact[Publish workflow artifact]
    Artifact --> Publish{Release requested?}
    Publish -->|Yes| GHRelease[Publish GitHub Release]
    Publish -->|No| Download[Download artifact from workflow run]
    GHRelease --> Download
```

## Project Status

Agry-Key is under active development. Live, sourced, and prototype capabilities are not equivalent. Review feature status before relying on data or deploying a capability.

| Area | Status |
|---|---|
| Flutter mobile application | Implemented; Android builds available |
| GPS-first farm mapping | Implemented; location setup opens a coordinates-centered map |
| Plot boundary validation and saving | Implemented through the onboarding API |
| Plot auto-analysis | Implemented for soil, water, crop suitability, weather zone, and data gaps |
| Profit Intelligence | Implemented; predicts costs and returns and ranks crop recommendations with budget and evidence status |
| FastAPI backend | Implemented; deployed service available |
| SQLite local database | Supported |
| PostgreSQL database | Supported through `DATABASE_URL` |
| Live mandi and weather sources | Connected where providers report or expose data |
| DL price forecasting microservice | Available as a separate service |
| Regional language translation | English and Malayalam reviewed; other languages require review |
| Government schemes | Hidden until verification checks are recorded |
| Demo database seeding | CLI-only; prohibited in deployed environments |

## Project Structure

```text
Agry-Key/
├── backend/          FastAPI gateway, regional plugins, database models, and agents
├── Frontend/         Flutter mobile application
├── dl_microservice/  Agricultural price forecasting service
├── database/         Database schemas and data integration resources
├── docs/             Additional project documentation
├── .github/          GitHub Actions workflows
├── Dockerfile        Backend container image
└── docker-compose.yml Full local stack definition
```

Key paths:

- [`backend/app/core/regions/`](backend/app/core/regions/) — regional plugin hierarchy.
- [`Frontend/`](Frontend/) — Flutter application.
- [`dl_microservice/`](dl_microservice/) — forecasting service.
- [`render.yaml`](render.yaml) — Render deployment blueprint.
- [Regional developer contribution guide](backend/app/core/regions/CONTRIBUTING.md)

## Quick Start

### Prerequisites

- **Full Docker stack:** Docker Engine or Docker Desktop with Docker Compose.
- **Backend only:** Python 3.10 or newer.
- **Mobile app:** Flutter SDK and an Android emulator or device.
- **Production database:** PostgreSQL.

### Run the full stack with Docker

From the repository root:

```bash
docker compose up -d --build
```

Services:

- Backend: `http://localhost:8000`
- API docs: `http://localhost:8000/docs`
- DL microservice: `http://localhost:7860`

Stop the stack with `docker compose down`.

### Run the backend locally

```bash
cd backend
cp .env.example .env
python -m pip install -r requirements.txt
python -m alembic upgrade head
python -m scripts.seed_db
python -m uvicorn app.main:app --reload
```

The API is available at `http://localhost:8000`; interactive docs are at `/docs`.

## Configuration

Copy `backend/.env.example` to `backend/.env` and set values appropriate for your environment. Check the example file for the authoritative variable list.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Database connection. SQLite is the local default when unset. |
| `SECRET_KEY` | Application signing secret; use at least 32 random characters locally. |
| `ENVIRONMENT` | Runtime environment, such as development, staging, or production. |
| `CORS_ORIGINS` | Comma-separated allowed origins. Do not use `*` in production. |
| `TEST_LOGIN_NUMBERS` | Staging-only allowlist for test SMS login numbers. |
| `TEST_LOGIN_CODE` | Staging-only test login code. |
| `DL_SERVICE_TOKEN` | Token used to authenticate requests to the forecasting service, if enabled. |

Local SQLite example:

```env
DATABASE_URL="sqlite:///./agry_key.db"
SECRET_KEY="replace-with-a-random-secret-of-at-least-32-characters"
```

PostgreSQL example:

```env
DATABASE_URL="postgresql://postgres:password@db-host:5432/agry_key"
```

Both `postgresql://` and `postgres://` connection forms are accepted.

> Never commit `.env` files, API keys, database credentials, or service tokens. Use deployment secrets for hosted environments.

## Database and Backend Tests

From the `backend/` directory, install dependencies, apply migrations, optionally seed development data, and run tests:

```bash
python -m pip install -r requirements.txt
python -m alembic upgrade head
python -m scripts.seed_db
python -m pytest -q
```

Local development defaults to SQLite and stores the database at `backend/agry_key.db` when `DATABASE_URL` is unset. Use PostgreSQL for staging or production.

## Mobile App

The Flutter app is in [`Frontend/`](Frontend/). From the repository root:

```bash
cd Frontend
flutter pub get
flutter run
```

See [`Frontend/README.md`](Frontend/README.md) for platform setup, tests, and build instructions.

### GPS-first farm mapping

After location setup, users with a valid GPS position are taken directly to the farm map with the map centered on their coordinates. The app can then:

1. Place or trace the plot boundary.
2. Validate the polygon and calculate area in acres, cents, hectares, square metres, and perimeter.
3. Save the mapped plot with GPS and measurement provenance.
4. Open plot analysis using the plot centroid and measured area.

The plot analysis endpoint is `POST /api/v1/onboarding/plots/auto-analyse`. It accepts the centroid coordinates, area, district, and state, and returns:

- Soil type
- Water source
- Top suitable crops
- Weather zone
- Data gaps with explanations when a value cannot be verified

The analysis is informational and transparently reports missing data. It does not fabricate a value for an unavailable field.

### Android APK

The latest APK is available from [GitHub Releases](https://github.com/Midhun-M-git/Agry-Key/releases/latest).

The [mobile build workflow](.github/workflows/build-mobile-app.yml) can build an APK automatically or be run manually. Download the artifact from the completed workflow run, or download a published release from GitHub Releases.

## DL Microservice

The forecasting service is in [`dl_microservice/`](dl_microservice/). Example request:

```bash
curl -X POST http://localhost:7860/api/predict \
  -H "Authorization: Bearer <DL_SERVICE_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"district":"Palakkad","commodity":"Paddy"}'
```

See [`dl_microservice/README.md`](dl_microservice/README.md) for service-specific details.

## Cloud Deployment

The repository includes a [`render.yaml`](render.yaml) deployment blueprint.

1. Sign in to [Render](https://render.com).
2. Select **New → Blueprint**.
3. Connect `Midhun-M-git/Agry-Key`.
4. Review the services and configure required environment variables/secrets.
5. Deploy and verify the configured health check.

The current deployment configuration uses `/api/v1/health/liveness` as its health-check path. Confirm the blueprint and environment settings before deploying changes.

## Data Policy

- **Live data:** Agmarknet and Open-Meteo may provide current market and weather information where providers report or expose it.
- **Farmer records:** Treat registered land parcels, livestock, inventory, and transactions according to the applicable privacy and verification policy.
- **Benchmark templates:** Crop suitability and cost CSVs may be empty; do not invent benchmark values.
- **Government schemes:** Keep schemes hidden until manual verification status is recorded.
- **Translations:** English and Malayalam are reviewed; unreviewed languages should remain hidden unless tester mode is enabled.
- **SMS login:** Test numbers and codes are limited to staging.
- **Demo seeding:** Demo data is not seeded during normal application startup.

## Regional Plugins

Regional datasets use a plugin-based structure:

```text
backend/app/core/regions/
└── <state>/
    ├── <state>.py
    └── <district>/
        ├── district.py
        ├── slang.json
        └── soil_survey.json
```

For details, read the [Regional Developer Contribution Guide](backend/app/core/regions/CONTRIBUTING.md).

## Contributing

Contributions are welcome across backend, frontend, database, regional data, and documentation work.

Before opening a pull request:

1. Make a focused change on a branch.
2. Add or update tests when behavior changes.
3. Run the relevant backend, Flutter, or Docker checks.
4. Do not commit secrets or local database files.
5. Describe the change and the checks you ran.

The roadmap and active work are tracked in [GitHub Issues](https://github.com/Midhun-M-git/Agry-Key/issues).

## License

- **Open-source community use:** Licensed under [GNU AGPLv3](LICENSE) for open-source and non-commercial community contributions.
- **Commercial use:** Commercial deployment, monetization, or proprietary hosting requires a paid commercial license from the author.

For commercial licensing, contact `mmidhun781@gmail.com`.
