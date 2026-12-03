# Agry-Key — Phase 4: Cultivation Cost Estimation Engine Report

**Date:** December 3, 2026  
**Branch:** `version-2-trial`  
**Alembic Revision:** `d2aca55c32fa (head)` (no new migrations created)  
**Test Suite Result:** `134 passed, 2 warnings in 11.77s` (`0 failed`, `0 skipped`)

---

## 1. Repository Audit & Reused Components

- Audited existing database models in [economics.py](file:///d:/Agry-key/backend/app/models/economics.py) (`CropCost`, `CultivationCostRecord`, `TransportCostIndex`, `FertilizerPriceIndex`, `FuelPriceIndex`, `LabourRateIndex`, `ElectricityTariffIndex`), [cost_ingestor.py](file:///d:/Agry-key/backend/app/intelligence/ingestion/cost_ingestor.py), [financial_crop_optimizer.py](file:///d:/Agry-key/backend/app/services/financial_crop_optimizer.py), and Phase 3 crop catalog/schemas/router.
- **Reused directly without duplication or schema changes:**
  - `CultivationCostRecord` & `CropCost` SQLAlchemy models (empty in local dev until verified CSVs/observations are ingested)
  - `TransportCostIndex` & `FinancialCropOptimizer.calculate_freight_cost()` (freight rate `₹0.35/Q/km + ₹30/Q` handling)
  - `agricultural_data_service.get_crop_profile()` for the 7 Kerala/Palakkad crop categories (`Paddy`, `Banana`, `Coconut`, `Groundnut`, `Vegetables`, `Tapioca`, `Ginger`)
  - `normalize_state_name`, `normalize_district_name`, `DataQuality`, `ValidationStatus`
  - Existing [financial_crop_optimizer.py](file:///d:/Agry-key/backend/app/services/financial_crop_optimizer.py) and `/api/v1/advisory/crop-recommendations` left completely intact.

---

## 2. Architecture & Files Changed

### Created
- [cultivation_cost_service.py](file:///d:/Agry-key/backend/app/services/cultivation_cost_service.py) — Modular 13-category `Decimal` cost estimation service supporting `INR/acre`, `INR/hectare`, and `TOTAL_INR`, strict farmer-input precedence, DB benchmark lookup, optional freight & Scale-of-Finance estimation, and 4-way provenance partitioning.
- [test_phase4_cultivation_cost.py](file:///d:/Agry-key/backend/tests/test_phase4_cultivation_cost.py) — 7 comprehensive tests verifying unit conversions, 13-category aggregation, all 7 crops, farmer precedence over DB benchmarks, multi-area scaling, transport index/freight handling, confidence tiers, and API validation.

### Modified
- [crops.py (schemas)](file:///d:/Agry-key/backend/app/schemas/crops.py) — Added `FarmerCostItemInput`, `CultivationCostRequest`, `CostCategoryItemSchema`, `CultivationAreaSchema`, and `CultivationCostResponse`.
- [crops.py (router)](file:///d:/Agry-key/backend/app/routers/crops.py) — Added `POST /api/v1/crops/estimate-cost` with HTTP `422` validation on invalid units, categories, or missing area for `TOTAL_INR`.

---

## 3. Cultivation Cost Categories & Algorithm

Covers all 13 standardized categories:
1. `land_preparation`
2. `seeds_and_seedlings`
3. `sowing_and_planting`
4. `organic_fertilizers`
5. `chemical_fertilizers`
6. `irrigation_and_water`
7. `labour`
8. `pest_and_disease_management`
9. `equipment_and_machinery`
10. `harvesting`
11. `packaging`
12. `transportation`
13. `miscellaneous`

### Provenance Precedence Cascade
For each category `c`:
1. **Farmer-provided actuals (`FARMER_PROVIDED`):** Takes strict precedence and is never overwritten by DB benchmarks or estimates. Supports `INR/acre`, `INR/hectare`, and `TOTAL_INR` (divided by `area_acres` using `Decimal` arithmetic).
2. **Official Database Benchmarks (`OFFICIAL_BENCHMARK`):** Queries `CultivationCostRecord` (recording `source`, `effective_date`, `geographic_applicability`, `crop`, `cost_category`, `unit`, `reference_period`) first, then `CropCost` (`seed`, `fertilizer`, `labor`, `irrigation`), and `TransportCostIndex` (when `expected_yield_t_ha` is supplied).
3. **Estimated Costs (`ESTIMATED`):**
   - For `transportation`, applies `FinancialCropOptimizer.calculate_freight_cost()` only if both `mandi_distance_km` and `expected_yield_t_ha` are supplied and no farmer/DB cost exists.
   - For missing categories, **default mode (`allow_scale_of_finance_estimates=False`) keeps them in `missing_expense_categories` without inventing category prices**, while surfacing the official Kerala SLTC/NABARD aggregate benchmark separately (`official_scale_of_finance_reference`). When explicitly enabled (`allow_scale_of_finance_estimates=True`), splits the crop's SLTC Kerala Scale of Finance benchmark using DES Kerala structural weights and labels every derived item `ESTIMATED` (`LOW` confidence).
4. **Unit Conversions & Aggregation:** Uses exact `Decimal` constants (`1 ha = 2.4710538 acres`, `1 acre = 0.40468564 ha`), summing observed/estimated categories into `total_cost_per_acre_inr`, `total_cost_per_hectare_inr`, and `total_investment_inr` (honoring native hectare precision when `area_ha` is entered).

### Confidence Classification
- **`HIGH`**: `>= 10` verified categories (`FARMER_PROVIDED` + `OFFICIAL_BENCHMARK`)
- **`MEDIUM`**: `4-9` verified categories
- **`LOW`**: `1-3` verified categories, indicative `ESTIMATED` categories, or aggregate SLTC reference only
- **`INSUFFICIENT`**: Unsupported crop with `0` verified/estimated inputs and no official SLTC profile

---

## 4. Data Sources & Official Benchmarks

| Source | Official Reference | Geographic Applicability | Publication / Reference Period | Usage |
| :--- | :--- | :--- | :--- | :--- |
| **SLTC Kerala / NABARD KCC Scale of Finance** (Kerala State Co-operative Bank) | `https://kerala.bank.in` | Kerala Statewide (`INR/acre`) | 2025–2026 seasonal/annual cycle | Verified aggregate per-acre benchmarks (`Paddy` ₹45k–65k, std ₹55k; `Banana` ₹2.1L–3.2L, std ₹3.0L; `Coconut` ₹80k–1.0L, std ₹90k; `Groundnut` ₹27.5k–38.5k, std ₹33k; `Vegetables` ₹1.83L–3.0L, std ₹2.0L; `Tapioca` ₹75k–1.0L, std ₹89k; `Ginger` ₹1.1L–2.25L, std ₹2.25L) |
| **DES Kerala — *Report on the Cost of Cultivation of Important Crops in Kerala*** | `https://ecostat.kerala.gov.in` | Kerala state & districts | Annual EARAS series | Operational Cost A framework & structural cost shares (human labour ~40–60% combined across operations, fertilizers/manures ~10–20%) |
| **Kerala Agricultural University (KAU) — *Package of Practices*** | `https://kau.in` | Kerala agro-climatic zones | 15th Ed. / current | Input practice alignment (lime/organic/plant protection norms) |
| **Verified DB Cost Tables** (`cultivation_cost_records`, `crop_costs`, `transport_cost_index`) | Internal SQLAlchemy DB | State & district specific | Observation `effective_date` / `last_updated` | Exact category-level historical benchmarks when ingested |

---

## 5. Assumptions and Limitations

1. Local DB `cultivation_cost_records` and `crop_costs` tables currently hold `0` ingested rows; until DES Kerala item-wise bulletins or verified local surveys are loaded via [cost_ingestor.py](file:///d:/Agry-key/backend/app/intelligence/ingestion/cost_ingestor.py) or farmers enter values, category-level rows report `MISSING` by default (`aggregate_benchmark_only`) unless `allow_scale_of_finance_estimates=True` is opted in.
2. SLTC Kerala Scale of Finance provides state-level credit limits rather than Palakkad taluk-level actual market bills; local wage rates (e.g., harvesting/weeding labour) and leased-land rent (Cost B/C) can vary substantially.
3. Optional SLTC-to-13-category disaggregation (`DES_STRUCTURAL_SHARES`) is an indicative planning heuristic marked `ESTIMATED` (`LOW` confidence), never presented as audited historical category observations.
4. `TOTAL_INR` farmer cost inputs require `area_acres` or `area_ha` > 0 to derive per-acre/hectare rates (returns HTTP `422` otherwise).

---

## 6. Test Results

- **Targeted Phase 4 tests (`.\backend\.venv\Scripts\pytest.exe backend/tests/test_phase4_cultivation_cost.py`):** **7 passed, 2 warnings in 4.22s**.
- **Complete backend test suite (`.\backend\.venv\Scripts\pytest.exe backend/tests/`):** **134 passed, 2 warnings in 11.77s** (`0 failed`, `0 skipped`).
- **Alembic check:** `d2aca55c32fa (head)`.
- **Restrictions verified:** Zero Flutter files modified, zero `.env` changes, zero market ingestion modifications, `FinancialCropOptimizer` preserved.

