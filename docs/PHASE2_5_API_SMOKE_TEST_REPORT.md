# Agry-Key — Automated Phase 2–5 Backend API Smoke Testing & Verification Report

**Date:** December 3, 2026  
**Branch:** `feature/phases-2-5-intelligence`  
**HEAD Commit:** `0787165` (`feat(intelligence): add Phases 2.5-5 data pipeline, suitability, yield, cost, and financial decision engines`)  
**Alembic Revision:** `d2aca55c32fa (head)`  
**Test Environment:** Isolated disposable SQLite temp databases (`ENVIRONMENT=test`), zero writes to `agry_key.db`, `.env`, or production databases.

---

## 1. Files Inspected

- Application entrypoint & configuration: [main.py](file:///d:/Agry-key/backend/app/main.py), [database.py](file:///d:/Agry-key/backend/app/core/database.py), [config.py](file:///d:/Agry-key/backend/app/core/config.py), [health.py](file:///d:/Agry-key/backend/app/routers/health.py)
- Phase 5 Financial Engine: [financial.py (router)](file:///d:/Agry-key/backend/app/routers/financial.py), [financial.py (schemas)](file:///d:/Agry-key/backend/app/schemas/financial.py), [financial_decision_service.py](file:///d:/Agry-key/backend/app/services/financial_decision_service.py), [financial_crop_optimizer.py](file:///d:/Agry-key/backend/app/services/financial_crop_optimizer.py)
- Phase 3 & 4 Engines: [crops.py (router)](file:///d:/Agry-key/backend/app/routers/crops.py), [crops.py (schemas)](file:///d:/Agry-key/backend/app/schemas/crops.py), [agricultural_data_service.py](file:///d:/Agry-key/backend/app/services/agricultural_data_service.py), [crop_suitability_service.py](file:///d:/Agry-key/backend/app/services/crop_suitability_service.py), [yield_estimation_service.py](file:///d:/Agry-key/backend/app/services/yield_estimation_service.py), [cultivation_cost_service.py](file:///d:/Agry-key/backend/app/services/cultivation_cost_service.py)
- Phase 2 Forecasting & Market Modules: [market.py](file:///d:/Agry-key/backend/app/routers/market.py), [models.py](file:///d:/Agry-key/backend/app/routers/models.py), [forecasting.py](file:///d:/Agry-key/backend/app/models/forecasting.py), [price_forecaster.py](file:///d:/Agry-key/backend/app/intelligence/forecasting/price_forecaster.py), [backtesting.py](file:///d:/Agry-key/backend/app/intelligence/evaluation/backtesting.py), [model_metrics.py](file:///d:/Agry-key/backend/app/intelligence/evaluation/model_metrics.py)

---

## 2. Backend Startup & API Registration Results

Live Uvicorn process (`uvicorn app.main:app --host 127.0.0.1 --port <ephemeral>`) started against an isolated disposable SQLite database and probed over TCP HTTP before clean shutdown:

| Check | Result | Status |
| :--- | :--- | :--- |
| Uvicorn startup (`ENVIRONMENT=test`) | Started & accepted HTTP connections cleanly | **PASS** |
| `GET /` | HTTP `200` | **PASS** |
| `GET /api/v1/health` | HTTP `200`, `{"status": "ok"}` | **PASS** |
| `GET /api/v1/health/liveness` | HTTP `200`, `{"status": "alive"}` | **PASS** |
| `GET /api/v1/health/readiness` | HTTP `200`, `{"status": "ready"}` | **PASS** |
| `GET /docs` | HTTP `200` (Swagger UI loaded) | **PASS** |
| `GET /api/v1/openapi.json` | HTTP `200`, 106 paths / 126 operations | **PASS** |
| OpenAPI registration of `POST /api/v1/financial/compare-crops` | Present under `paths` + `CropComparisonRequest` / `CropComparisonResponse` / `CropFinancialEvaluationSchema` schemas | **PASS** |
| OpenAPI registration of `GET /api/v1/financial/forecast-evaluation` | Present under `paths` | **PASS** |
| OpenAPI duplicate `(method, path)` conflicts | `0` duplicate operation pairs (`dup_ops: []`) | **PASS** |

---

## 3. Endpoint-by-Endpoint HTTP Smoke Test Matrix

### Phase 2–4 Endpoints (Live HTTP Probes on Isolated Empty DB)

| Endpoint | HTTP Status | Key Verification | Overall Status |
| :--- | :--- | :--- | :--- |
| `GET /api/v1/crops/catalog` | `200` | Returned all 7 Kerala/Palakkad crops & source registry | **PASS** |
| `GET /api/v1/crops/suitability?district=Palakkad&crop=Banana&soil_type=ALLUVIAL&soil_ph=6.0` | `200` | Normalized suitability assessment + missing input indicators | **PASS** |
| `POST /api/v1/crops/estimate-yield` | `200` | Regional baseline × adjustment range in `tonnes/hectare` | **PASS** |
| `POST /api/v1/crops/estimate-cost` | `200` | 13-category `Decimal` breakdown with farmer precedence | **PASS** |
| `GET /api/v1/market/prices?district=Palakkad` | `200` | Valid response on empty DB (`[]` without fake prices) | **PASS** |
| `GET /api/v1/market/history?crop=Banana&district=Palakkad` | `200` | `status="unavailable"`, empty history without fabrication | **PASS** |
| `GET /api/v1/market/forecast?crop=Banana&district=Palakkad` | `200` | `status="unavailable"` when no promoted model exists | **PASS** |
| `GET /api/v1/models/status` | `200` | Returns registered model counts cleanly | **PASS** |
| `GET /api/v1/models/metrics` | `200` | Returns walk-forward evaluation metrics list | **PASS** |
| `GET /api/v1/models/predictions` | `200` | Returns prediction history list | **PASS** |
| `GET /api/v1/data-quality/status` | `200` | Dataset coverage & zero exposed secrets | **PASS** |

### Phase 5 Crop Comparison Scenarios (`POST /api/v1/financial/compare-crops`)

| Scenario | Expected Outcome | Observed Result | Status |
| :--- | :--- | :--- | :--- |
| 1. Valid 1-acre Palakkad Banana request | `200`, `complete_count=1`, `HIGH` confidence | `200`, `complete_count=1`, profit `₹269,472.00`, suitability `97.2/100` (`HIGHLY_SUITABLE`), `HIGH` confidence | **PASS** |
| 2. Missing market price (`Paddy`) | `200`, `incomplete_count=1`, `status="incomplete_data"` | `200`, `status="incomplete_data"`, `market_selling_price` listed in `missing_information`, not ranked | **PASS** |
| 3. Missing cultivation costs (`Banana`) | `200`, `incomplete_count=1`, `status="incomplete_data"` | `200`, `status="incomplete_data"`, all 13 categories + `itemized_cultivation_costs` in `missing_information` | **PASS** |
| 4. Unsupported crop (`Dragonfruit`) | `422` validation error | `422` (`Unsupported crop(s): Dragonfruit...`) | **PASS** |
| 5a. Invalid farm area (`0.0`) | `422` validation error | `422` | **PASS** |
| 5b. Invalid area unit (`"bigha"`) | `422` validation error | `422` | **PASS** |
| 6. Invalid soil pH (`15.5`) | `422` validation error | `422` | **PASS** |
| 7. Negative cost (`-500.0`) | `422` validation error | `422` | **PASS** |
| 8a. Invalid marketable yield (`120.0%`) | `422` validation error | `422` | **PASS** |
| 8b. Invalid marketable yield (`0.0%`) | `422` validation error | `422` | **PASS** |
| 9. Multi-crop (`Banana`, `Tapioca`, `Paddy`) | Complete crops ranked; `Paddy` excluded from winners | `200`, `complete_count=2` (`["Tapioca", "Banana"]`), `incomplete_count=1` (`["Paddy"]`) | **PASS** |

---

## 4. Synthetic Request & Redacted Response Example

**Request (`POST /api/v1/financial/compare-crops` — Scenario 1 synthetic 1-acre Palakkad Banana fixture):**
```json
{
  "state": "Kerala",
  "district": "Palakkad",
  "farm_area": 1.0,
  "area_unit": "acres",
  "season": "VIRIPPU",
  "crops": ["Banana"],
  "soil_info": {
    "soil_type": "ALLUVIAL",
    "soil_ph": 6.0,
    "nitrogen_kg_ha": 320.0,
    "phosphorus_kg_ha": 22.0,
    "potassium_kg_ha": 220.0,
    "organic_carbon_pct": 0.72,
    "drainage": "MODERATE"
  },
  "water_availability": {
    "irrigation_available": true,
    "rainfall_mm": 1550.0,
    "temperature_c": 27.5,
    "humidity_pct": 76.0
  },
  "farmer_costs_by_crop": {
    "Banana": [
      {"category": "land_preparation", "amount": 8000.0, "unit": "INR/acre"},
      {"category": "seeds_and_seedlings", "amount": 25000.0, "unit": "INR/acre"},
      {"category": "sowing_and_planting", "amount": 6000.0, "unit": "INR/acre"},
      {"category": "organic_fertilizers", "amount": 10000.0, "unit": "INR/acre"},
      {"category": "chemical_fertilizers", "amount": 15000.0, "unit": "INR/acre"},
      {"category": "irrigation_and_water", "amount": 7000.0, "unit": "INR/acre"},
      {"category": "labour", "amount": 40000.0, "unit": "INR/acre"},
      {"category": "pest_and_disease_management", "amount": 8000.0, "unit": "INR/acre"},
      {"category": "harvesting", "amount": 10000.0, "unit": "INR/acre"},
      {"category": "transportation", "amount": 6000.0, "unit": "INR/acre"}
    ]
  },
  "mandi_distance_km": 20.0,
  "marketable_yield_pct": 90.0,
  "additional_selling_cost_inr": 1500.0
}
```

**Observed Response Excerpt (`HTTP 200`):**
```json
{
  "state": "Kerala",
  "district": "Palakkad",
  "farm_area": {"acres": 1.0, "hectares": 0.4047},
  "complete_count": 1,
  "incomplete_count": 0,
  "recommended_option": {
    "crop_name": "Banana",
    "financial_rank": 1,
    "expected_net_profit_inr": 269472.0,
    "roi_percentage": 199.6,
    "suitability_score": 97.2,
    "confidence_level": "HIGH"
  },
  "ranked_crops": [
    {
      "crop_name": "Banana",
      "status": "complete",
      "suitability_score": 97.2,
      "suitability_grade": "HIGHLY_SUITABLE",
      "expected_yield_t_ha": 26.55,
      "expected_production_tonnes": 10.74,
      "marketable_yield_pct": 90.0,
      "marketable_production_in_price_unit": 96.66,
      "production_unit": "quintal",
      "expected_revenue_inr": 405972.0,
      "cultivation_investment_inr": 135000.0,
      "additional_selling_expenses_inr": 1500.0,
      "transport_included_in_cultivation": true,
      "total_costs_inr": 136500.0,
      "expected_net_profit_inr": 269472.0,
      "profit_per_acre_inr": 269472.0,
      "profit_per_hectare_inr": 665879.81,
      "roi_percentage": 199.6,
      "break_even_price_per_unit": 1412.17,
      "scenarios_status": "available",
      "confidence_level": "HIGH"
    }
  ]
}
```

---

## 5. Financial Calculation Audit (Known Synthetic Values vs Actual)

| Calculation | Expected Value | Actual Observed Value | Status |
| :--- | :--- | :--- | :--- |
| Gross production (`tonnes` / `quintals` / `kg`) | `10.74 t` = `107.40 Q` (`10,740 kg`) | `10.74 t`, `convert_tonnes_to_price_unit` verified for `quintal` (`×10`) and `kg` (`×1000`) | **PASS** |
| Marketable production (`107.40 Q × 90.0% / 100`) | `96.66 Q` | `96.66 Q` | **PASS** |
| Expected revenue (`96.66 Q × ₹4,200/Q`) | `₹405,972.00` | `₹405,972.00` | **PASS** |
| Cultivation investment (10 categories incl. ₹6,000 transport) | `₹135,000.00` | `₹135,000.00` | **PASS** |
| Additional selling expenses (no double-counted freight for 20 km!) | `₹1,500.00` | `₹1,500.00` (`transport_included_in_cultivation=true`) | **PASS** |
| Total costs (`135,000 + 1,500`) | `₹136,500.00` | `₹136,500.00` | **PASS** |
| Net profit (`405,972 − 136,500`) | `₹269,472.00` | `₹269,472.00` | **PASS** |
| Profit per acre / per hectare | `₹269,472.00` / `₹665,879.81` | `₹269,472.00` / `₹665,879.81` | **PASS** |
| ROI (`269,472 / 135,000 × 100`) | `199.6%` (`null` when inv = `0`) | `199.6%` (`null` verified in pytest) | **PASS** |
| Break-even price (`136,500 / 96.66`) | `₹1,412.17/Q` (`null` when prod = `0`) | `₹1,412.17/Q` | **PASS** |
| Non-mass unit guard (`piece`, `bunch`) | Refused (`unsupported_unit`) | Verified in pytest | **PASS** |

---

## 6. Forecast Evaluation Verification (`GET /api/v1/financial/forecast-evaluation`)

| Scenario | Observed Response | Status |
| :--- | :--- | :--- |
| 1. No forecast history | HTTP `200`, `status="unavailable"`, `sample_count=0` | **PASS** |
| 2. Forecasts without matching actuals (`commodity=Ginger`) | HTTP `200`, `status="unavailable"`, `sample_count=0` | **PASS** |
| 3. Two matured observations via `as_of_date` (`today - 9d`) | HTTP `200`, `status="insufficient_samples"`, `sample_count=2`, `sufficient_evidence=false` | **PASS** |
| 4 & 5 & 6 & 7. `>= 3` valid matured Banana observations + invalid causal row (`origin == target`) excluded + unmatched row excluded | HTTP `200`, `status="evaluated"`, `sample_count=3`, `sufficient_evidence=true`, `mae=100.0`, `rmse=100.0`, `mape=2.5042`, `smape=2.536`, `directional_accuracy=100.0`, `interval_coverage=100.0` | **PASS** |
| Zero actual price denominator (`actual_price=0.00`) | HTTP `200`, `mae=100.0`, `rmse=100.0`, `mape=null`, `smape=200.0` (no division crash) | **PASS** |
| DB immutability during `GET` evaluation | `MarketPriceTrend` row count unchanged (`pre == post`) | **PASS** |

---

## 7. Automated Pytest Suite Results (vs Baseline)

| Suite | Baseline Reported | Actual Run Result | Status |
| :--- | :--- | :--- | :--- |
| Phase 5 (`test_phase5_financial_decision_engine.py`) | `6 passed` | **6 passed** | **PASS** |
| Targeted Phase 2–5 (`test_phase5` + `test_phase3_crop_suitability_yield` + `test_phase4` + `test_phase2_forecasting`) | `6 + 10 + 7 + 5 = 28 passed` | **28 passed, 2 warnings in 6.18s** | **PASS** |
| Complete backend suite (`.\backend\.venv\Scripts\pytest.exe backend/tests/`) | `140 passed, 0 failed, 0 skipped, 2 warnings` | **140 passed, 0 failed, 0 skipped, 2 warnings in 12.25s** | **PASS** |

---

## 8. Defects Discovered & Minor Observations

- **Confirmed Phase 2–5 Functional / Math / Security Defects:** **0** found; no code edits or migrations were required.
- **Minor Pre-existing Observation:** FastAPI logs 4 `UserWarning: Duplicate Operation ID` warnings during OpenAPI schema generation for `@router.api_route(..., methods=["GET", "HEAD"])` in [health.py](file:///d:/Agry-key/backend/app/routers/health.py) and `root` in [main.py](file:///d:/Agry-key/backend/app/main.py). No route collisions exist (`dup_ops: []`).

---

## 9. Remaining Limitations & Readiness for Flutter Integration

- **Data Limitations in Local Dev DB (`agry_key.db`):**
  1. `market_price_trends` currently holds 1 date (`2026-12-03`) across 38 Palakkad records (`Banana`, `Cassava / Tapioca`, `Ginger (Green)`, vegetables) and lacks `Paddy`, `Coconut`, and `Groundnut` price observations.
  2. `cultivation_cost_records`, `crop_costs`, `crop_suitability`, and `weather_observations` hold `0` ingested rows; `forecast_model_versions` holds `0` models until `>= 6` historical market dates are accumulated.
  3. `Coconut` yield defaults to `insufficient_yield_unit_data` until standardized `tonnes/ha` or nut-weight conversions are imported.
- **Recommendation:** **Ready to proceed to Flutter integration**, ensuring the Flutter UI renders `status="incomplete_data"`, `scenarios_status="insufficient_historical_data"`, and `confidence_level` (`LOW`/`INSUFFICIENT`) transparently whenever regional market/cost history is sparse rather than assuming defaults.

