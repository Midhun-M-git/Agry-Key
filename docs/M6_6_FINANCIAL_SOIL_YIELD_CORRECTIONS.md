# M6.6 — Critical Financial, Soil and Yield Model Corrections

**Date:** 2026-12-07  
**Branch:** `feature/phase2-hybrid-crop-allocation`  

---

## 1. Defects Corrected

1. **Transport Cost Per-Acre Scaling & Authoritative Fuel-Indexed Calculation (Critical):**
   - Previously, `cultivation_cost_service.py` assigned a full round-trip `total_trip_cost_inr` as `per_acre_inr`, multiplying a fixed vehicle trip cost by `area_acres`, and `financial_decision_service.py` used `FinancialCropOptimizer.calculate_freight_cost` without `FuelPriceIndex`.
   - Fixed `calculate_transport_cost` in `fuel_ingestor.py` to compute trip-based logistics from `quantity_tonnes = predicted_yield_t_per_ha * cultivated_area_ha`, `round_trip_km = one_way_distance_km * 2`, `fuel_litres = round_trip_km / vehicle_efficiency_km_per_litre`, `fuel_cost_inr = fuel_litres * diesel_price_inr_per_litre`, `number_of_trips = ceil(quantity_tonnes / vehicle_capacity_tonnes)`, `total_transport_cost = number_of_trips * cost_per_trip`, `transport_cost_per_tonne`, and `transport_cost_per_ha`.
   - Removed fabricated vehicle efficiency/capacity defaults: missing or invalid distance, fuel rate, efficiency, or capacity returns `status: "UNAVAILABLE"` with explicit `missing_inputs`; zero production returns `status: "ZERO_PRODUCTION"` with `0.0` cost.
   - Wired `calculate_transport_cost` + `FuelPriceIndex` into both `cultivation_cost_service.py` (computing `transport_cost_per_ha_inr`) and `financial_decision_service.py` (using `marketable_tonnes` when `transport_in_cultivation` is False, preventing double-counting).

2. **Agricultural Cost Matrix (`INR/ha`):**
   - Added `cost_matrix` output to `CultivationCostService.estimate_cost(...)` with `cultivation_categories` normalized in `INR/ha` (preserving `crop`, `district`, `season`, `cost_category`, `amount`, `unit`, `effective_date`, `source`, `status`), `total_cultivation_cost_per_ha`, `transport_cost_per_ha` (separately identifiable), and `total_cost_per_ha`. Missing categories remain missing and are never fabricated as `0`.

3. **SoilGrids Total Nitrogen & Coordinate Validation (Critical):**
   - Removed the unsupported `* 0.2` conversion of SoilGrids Total Nitrogen (`cg/kg`) into `nitrogen_kg_per_hectare`.
   - Added `total_nitrogen_cg_per_kg` and `total_nitrogen_unit` columns to `soil_spatial_estimates` (Alembic revision `c2d3e4f5a6b7`), leaving `nitrogen_kg_per_hectare = None` for SoilGrids so it is never equated to ICAR SHC plant-available nitrogen.
   - Added `is_valid_coordinates()` rejecting invalid bounds and `(0.0, 0.0)` fallback coordinates, and standardized source classifications: `FARMER_LABORATORY`, `DISTRICT_SURVEY_ESTIMATE`, and `SOILGRIDS_SPATIAL_ESTIMATE`.

4. **Supervised Yield Model Pipeline & Integration:**
   - Updated `YieldForecaster` (`yield_forecaster.py`) to use fold-specific `sklearn.pipeline.Pipeline` + `ColumnTransformer` (`SimpleImputer`, `StandardScaler`, `OneHotEncoder(handle_unknown="ignore")`) fit strictly on each chronological training fold (zero validation leakage).
   - Joined soil provenance/properties and causal historical weather windows (`7/30/60/90d` rainfall, temperature mean/anomaly, ET0, soil moisture strictly `<= publication_date` / season cutoff).
   - Connected `yield_forecaster.predict_crop_yield(...)` to `YieldEstimationService.estimate_crop_yield(...)`, preserving the deterministic estimator as fallback (`DETERMINISTIC_BASELINE_FALLBACK`) and only selecting ML predictions (`ML_VALIDATED`) when sufficient training data exists and walk-forward validation strictly beats the baseline (`RMSE < baseline_rmse` and `MAE <= baseline_mae`).

---

## 2. Files Modified & Created

- `backend/app/intelligence/ingestion/fuel_ingestor.py`
- `backend/app/services/cultivation_cost_service.py`
- `backend/app/services/financial_decision_service.py`
- `backend/app/models/soil.py`
- `backend/alembic/versions/c2d3e4f5a6b7_m6_6_soil_total_nitrogen_column.py` *(new migration, applied to Supabase `c2d3e4f5a6b7`)*
- `backend/app/intelligence/ingestion/soil_ingestor.py`
- `backend/app/intelligence/forecasting/yield_forecaster.py`
- `backend/app/services/yield_estimation_service.py`
- `backend/tests/test_m6_ingestion_pipeline.py`
- `backend/tests/test_m6_api_and_integration.py`
- `backend/tests/test_m6_6_corrections.py` *(new regression suite)*

---

## 3. Worked Transport Cost Example (with Units)

- `predicted_yield_t_per_ha = 3.0 t/ha`, `cultivated_area_ha = 2.0 ha` → `quantity_tonnes = 6.0 t`
- `one_way_distance_km = 25.0 km` → `round_trip_km = 50.0 km`
- `vehicle_efficiency_km_per_litre = 10.0 km/L` → `fuel_litres = 5.0 L/trip`
- `diesel_price_inr_per_litre = ₹90.00/L` → `fuel_cost_inr = ₹450.00/trip`
- `tolls_inr = ₹50.00`, `driver_charges_inr = ₹300.00` → `cost_per_trip = ₹800.00`
- `vehicle_capacity_tonnes = 2.5 t` → `fractional_expected_trips = 2.4`, `number_of_trips = ceil(2.4) = 3`
- `total_transport_cost = 3 * ₹800.00 = ₹2,400.00`
- `transport_cost_per_tonne = ₹2,400.00 / 6.0 t = ₹400.00/t`
- `transport_cost_per_ha = ₹2,400.00 / 2.0 ha = ₹1,200.00/ha`

---

## 4. Test Results & Remaining Limitations

- **Flutter Suite:** `flutter test --no-pub` → `129` tests passed (`All tests passed!`).
- **Backend Suite:** `.\.venv\Scripts\python.exe -m pytest -q` → `250 passed, 3 warnings in 25.50s`.
- **Remaining Limitations:** Live Supabase PostgreSQL still has `0` historical production/market/fuel rows; ML yield and price models will remain in `INSUFFICIENT_DATA` / `DETERMINISTIC_BASELINE_FALLBACK` until real multi-year historical datasets are ingested.
