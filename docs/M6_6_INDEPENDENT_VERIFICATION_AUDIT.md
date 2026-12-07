# Agry-Key — Independent M6.6 Verification Audit

**Audit Date:** 2026-12-07  
**Branch:** `feature/phase2-hybrid-crop-allocation`  
**Mode:** Strictly Read-Only Audit (zero code edits, zero DB writes, zero migrations executed).

---

## Executive Summary & Classifications

| Audit Area | Classification | Key Evidence & Notes |
| :--- | :---: | :--- |
| **A1.1 Round-trip distance & fuel consumption** | **PASS** | `fuel_ingestor.py:86-90`: `round_trip_km = eff_dist * 2.0`; `fuel_litres = round_trip_km / vehicle_efficiency_km_per_litre`. |
| **A1.2 Operational trips (ceiling division) & partial load** | **PASS** | `fuel_ingestor.py:96-98`: `fractional_trips = eff_qty_t / vehicle_capacity_tonnes`; `num_trips = int(math.ceil(fractional_trips))`; `total_transport_cost = num_trips * cost_per_trip`. |
| **A1.3 Consistent per-tonne & per-ha denominators** | **PASS** | `fuel_ingestor.py:99-105`: `per_tonne = total_transport_cost / eff_qty_t`; `per_ha = total_transport_cost / cultivated_area_ha`. |
| **A1.4 `FuelPriceIndex` consistency & no double-counting** | **PASS** | `cultivation_cost_service.py:582-607` & `financial_decision_service.py:690-740` both route to `calculate_transport_cost` + `FuelPriceIndex` when vehicle params exist, and `transport_in_cultivation` prevents double-counting. |
| **A1.5 Missing/zero input handling (no fabricated defaults)** | **PASS** | `fuel_ingestor.py:55-84`: Returns `ZERO_PRODUCTION` for `0` tonnes and `UNAVAILABLE` with `missing_inputs` when distance, diesel, efficiency, or capacity is missing/invalid. |
| **A2. Agricultural Cost Matrix (`INR/ha`)** | **PARTIAL** | `cultivation_cost_service.py:625-705`: Cleanly separates `cultivation_categories` (`INR/ha`), `total_cultivation_cost_per_ha`, `transport_cost_per_ha`, and `total_cost_per_ha` without fabricating missing categories. However, `CultivationCostRecord` in `models/economics.py` does not yet store `season`, and **0 live rows** exist in Supabase `cultivation_cost_records` / `crop_costs`. |
| **A3. SoilGrids Nitrogen & Coordinate Validation** | **PASS** | `models/soil.py:86-87` & `soil_ingestor.py:30-42, 108-115`: Preserves `total_nitrogen_cg_per_kg` (`cg/kg`), keeps `nitrogen_kg_per_hectare = None`, rejects `(0, 0)` / out-of-range / NaN / Inf, never overwrites `FarmerSoilHealthCard`, migration `c2d3e4f5a6b7` applied to Supabase Postgres. |
| **A4. Yield Forecasting Pipeline & Leakage Prevention** | **PASS** *(Code)* / **NOT VERIFIED** *(Live)* | `yield_forecaster.py:85-100, 210-250`: Fold-specific `Pipeline` + `ColumnTransformer` fit strictly on each chronological training fold; joins causal weather (`HISTORICAL_DAILY` `<= cutoff`) and soil provenance; `YieldEstimationService` falls back cleanly (`DETERMINISTIC_BASELINE_FALLBACK`). **Cannot be live-validated** because `district_crop_productions` has `0` rows in Supabase. |
| **A5. Automated Test Suites** | **PASS** *(Mocked/Synthetic)* | Backend `250 passed` (focused M6 `13 passed`); Flutter `129 passed`. All M6 prediction/cost/soil DB tests use SQLite test fixtures or synthetic data — **not** live Supabase production data. |

---

## A1. Transport Cost Numerical Verification

Independently verified against `fuel_ingestor.py:28-135`:
- Inputs: `predicted_yield_t_per_ha = 3.0 t/ha`, `cultivated_area_ha = 2.0 ha`, `one_way_distance_km = 25.0 km`, `vehicle_efficiency_km_per_litre = 10.0 km/L`, `diesel_price_inr_per_litre = ₹90.00/L`, `vehicle_capacity_tonnes = 2.5 t`, `tolls_inr = ₹50.00`, `driver_charges_inr = ₹300.00`.
- `quantity_tonnes` = `3.0 * 2.0 = 6.0 t`
- `round_trip_km` = `25.0 * 2 = 50.0 km`
- `fuel_litres` = `50.0 / 10.0 = 5.0 L/trip`
- `fuel_cost_inr` = `5.0 * 90.0 = ₹450.00/trip`
- `cost_per_trip` = `450.0 + 50.0 + 300.0 = ₹800.00`
- `fractional_expected_trips` = `6.0 / 2.5 = 2.4`
- `number_of_trips` = `ceil(2.4) = 3` (partially loaded 3rd trip incurs full `₹800.00`)
- `total_transport_cost` = `3 * 800.00 = ₹2,400.00`
- `transport_cost_per_tonne` = `2400.00 / 6.0 = ₹400.00/t`
- `transport_cost_per_ha` = `2400.00 / 2.0 = ₹1,200.00/ha`

---

## A2. Cost Matrix Audit

- **Implemented in `cultivation_cost_service.py`:** 13 standardized categories (`land_preparation`, `seeds_and_seedlings`, `sowing_and_planting`, `organic_fertilizers`, `chemical_fertilizers`, `irrigation_and_water`, `labour`, `pest_and_disease_management`, `equipment_and_machinery`, `harvesting`, `packaging`, `transportation`, `miscellaneous`).
- **Remaining Gap:** `CultivationCostRecord` (`models/economics.py:164-183`) lacks a `season` column (`season` is passed at query/matrix time in `estimate_cost`), and live Supabase `cultivation_cost_records` has `0` rows. Tracked in **M6.7** / **M7.3** GitHub issues.

---

## A3. SoilGrids & Migration Verification

- **Target Database:** Supabase PostgreSQL (`aws-1-ap-northeast-1.pooler.supabase.com`).
- **Alembic Revision:** `c2d3e4f5a6b7 (head)` matches `alembic current`.
- **Reversibility:** `c2d3e4f5a6b7_m6_6_soil_total_nitrogen_column.py` cleanly drops `total_nitrogen_unit` and `total_nitrogen_cg_per_kg` in `downgrade()`.
- **Data State:** `soil_spatial_estimates` has `0` rows; existing `farmer_profiles` and `users` rows are intact.

---

## A4. Yield Forecasting Audit

- **No Leakage:** `load_yield_dataframe` (`yield_forecaster.py:114-208`) filters `WeatherObservation.observation_type == "HISTORICAL_DAILY"` and `observation_date <= cutoff`; `evaluate_yield_models` (`yield_forecaster.py:255-285`) splits `train_df` / `test_df` by `year_num < split_yr` **before** fitting `Pipeline([("pre", ColumnTransformer(...)), ("model", est)])`.
- **Production Status:** **NOT TRAINED / NOT DEPLOYED** — `district_crop_productions` in Supabase has `0` rows, so `YieldEstimationService` currently serves `DETERMINISTIC_BASELINE_FALLBACK`.

---

## A5. Test Verification

- Focused M6 suites (`test_m6_6_corrections.py`, `test_m6_ingestion_pipeline.py`, `test_m6_prediction_engine.py`, `test_m6_api_and_integration.py`): **`13 passed`** (SQLite test DB + synthetic/mocked datasets).
- Full backend `pytest -q`: **`250 passed, 3 warnings in 27.26s`**.
- Full Flutter `flutter test --no-pub`: **`129` passed (`All tests passed!`)**.
