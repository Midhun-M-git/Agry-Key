# Agry-Key — Phase 3: Crop Suitability and Regional Yield Estimation Report

**Date:** December 3, 2026  
**Branch:** `version-2-trial`  
**Alembic Revision:** `d2aca55c32fa (head)` (no new migrations created)  
**Test Suite Result:** `127 passed, 2 warnings in 11.83s` (`0 failed`, `0 skipped`)

---

## 1. Repository Audit

Inspection of `backend/app`, `backend/data`, `backend/alembic/versions`, and `Frontend/lib/services` established:
- **Existing SQLAlchemy models:**
  - [economics.py](file:///d:/Agry-key/backend/app/models/economics.py): `CropSuitability`, `CropCost`, `MarketPriceTrend`, `CultivationCostRecord` (`crop_suitability` and `crop_costs` CSV templates in `backend/app/data/` remain header-only).
  - [soil.py](file:///d:/Agry-key/backend/app/models/soil.py): `DistrictSoilSurvey`, `FarmerSoilHealthCard`.
  - [climate.py](file:///d:/Agry-key/backend/app/models/climate.py): `WeatherObservation`, `HistoricalClimateData`.
  - [farm.py](file:///d:/Agry-key/backend/app/models/farm.py): `AgriculturalPlot`.
- **Existing Regional & Data Loaders:**
  - [__init__.py](file:///d:/Agry-key/backend/app/core/regions/__init__.py) (`district_registry`) auto-loads [palakkad/soil_survey.json](file:///d:/Agry-key/backend/app/core/regions/kerala/palakkad/soil_survey.json) covering 6 Palakkad taluks (`Alathur`, `Chittur`, `Palakkad`, `Ottapalam`, `Mannarkkad`, `Pattambi`) and [palakkad/district.py](file:///d:/Agry-key/backend/app/core/regions/kerala/palakkad/district.py).
  - [crop_data_loader.py](file:///d:/Agry-key/backend/app/services/crop_data_loader.py) loads verified CSVs without inventing rows.
- **Existing Financial Optimizer & Flutter Contracts:**
  - [financial_crop_optimizer.py](file:///d:/Agry-key/backend/app/services/financial_crop_optimizer.py) powers `POST /api/v1/advisory/crop-recommendations` consumed by Flutter's [ai_service.dart](file:///d:/Agry-key/Frontend/lib/services/ai_service.dart). It already requires explicit inputs or populated DB rows and preserves `"Scenario, not a guarantee."`.
  - Flutter also integrates `/api/v1/soil/recommendations` and `/api/v1/soil/report` via [soil_service.dart](file:///d:/Agry-key/Frontend/lib/services/soil_service.dart).
  - Both existing interfaces and Flutter code were preserved untouched.

---

## 2. Existing Components Reused

- `Base` / `SessionLocal` / `get_db` (`app/core/database.py`)
- `CropSuitability`, `CropCost`, `DistrictSoilSurvey`, `FarmerSoilHealthCard`, `WeatherObservation` ORM models (zero schema changes)
- `district_registry.get_soil_survey()` (`app/core/regions`) for explicit opt-in regional soil estimates
- `DataQuality`, `ValidationStatus`, `COMMODITY_ALIASES` (`app/intelligence/constants.py`)
- `normalize_state_name`, `normalize_district_name` (`app/intelligence/processing/normalizer.py`)
- `FinancialCropOptimizer` & `crop_advisory` routes preserved unchanged for downstream financial decision compatibility.

---

## 3. Files Created and Modified

### Created
- [agricultural_data_service.py](file:///d:/Agry-key/backend/app/services/agricultural_data_service.py) — Official source registry, ICAR Soil Health Card critical thresholds, documented Kerala/Palakkad agronomic crop catalog (`Paddy`, `Banana`, `Coconut`, `Groundnut`, `Vegetables`, `Tapioca`, `Ginger`), and provenance-tracked context resolver.
- [crop_suitability_service.py](file:///d:/Agry-key/backend/app/services/crop_suitability_service.py) — Modular rule-based 7-factor suitability engine with configurable weights and strict missing-data handling.
- [yield_estimation_service.py](file:///d:/Agry-key/backend/app/services/yield_estimation_service.py) — Separate baseline × adjustment yield estimation engine in `tonnes/hectare` and total `tonnes`.
- [crops.py (schemas)](file:///d:/Agry-key/backend/app/schemas/crops.py) — Pydantic request/response models and bounds validation (`0 <= soil_ph <= 14`, `area_ha > 0`, `0 <= humidity_pct <= 100`, etc.).
- [crops.py (router)](file:///d:/Agry-key/backend/app/routers/crops.py) — `/api/v1/crops/*` endpoints.
- [test_phase3_crop_suitability_yield.py](file:///d:/Agry-key/backend/tests/test_phase3_crop_suitability_yield.py) — 10 test suites using clearly identified synthetic Palakkad fixtures.

### Modified
- [main.py](file:///d:/Agry-key/backend/app/main.py) — Mounted `crops.router` under `/api/v1`.

---

## 4. Suitability Algorithm and Weights

`CropSuitabilityService` evaluates 7 normalized agronomic factors (`0.0` to `100.0`):

| Factor | Default Weight | Scoring Logic |
| :--- | :--- | :--- |
| `soil_type` | `0.20` | `100` preferred soil, `72` tolerable soil, `30` suboptimal |
| `soil_ph` | `0.15` | `100` within optimal pH range; piecewise linear decay through tolerable pH (`55-100`) and down to `10` outside tolerable |
| `nutrients` | `0.15` | Evaluates available N, P, K, and Organic Carbon against ICAR SHC thresholds (`OC: 0.50-0.75%`, `N: 280-560 kg/ha`, `P: 10-25 kg/ha`, `K: 120-280 kg/ha`) and crop demand (`HIGH`/`MEDIUM`/`LOW`). Partial tests blend missing sub-nutrients at `40.0` so partial tests cannot score `100`. |
| `water_availability` | `0.20` | Combines irrigation availability vs crop irrigation dependence (`0.5`) and soil drainage compatibility (`0.5`, e.g., waterlogging sensitivity for Ginger/Groundnut vs submergence tolerance for Paddy). |
| `rainfall` | `0.10` | Piecewise linear fit against crop-cycle rainfall bounds (`rainfall_optimal_mm`, `rainfall_tolerable_mm`), with drainage penalty when excess rain meets well-drained sensitive crops. |
| `temperature` | `0.10` | Piecewise linear fit against `temp_optimal_c`/`temp_tolerable_c`, plus humidity stress check (`humidity_pct` disease/evapotranspiration note). |
| `season` | `0.10` | `100` primary Kerala season (`VIRIPPU` / `MUNDAKAN` / `PUNCHA` etc.), `68` secondary season, `30` off-season. |

- **Configurable weights:** `SuitabilityWeights` validates non-negative values and positive sum before normalizing to sum `1.0`.
- **Missing data rule:** Unobserved factors receive `MISSING_FACTOR_SCORE = 40.0` (`is_missing=True`), appear explicitly in `missing_inputs`, never receive `100`, and scale down `evidence_coverage_pct` and `confidence_level` (`HIGH`, `MEDIUM`, `LOW`, `INSUFFICIENT`).
- **Suitability grades:** `HIGHLY_SUITABLE` (`>=80`), `SUITABLE` (`>=65`), `MODERATELY_SUITABLE` (`>=50`), `MARGINAL` (`>=35`), `UNSUITABLE` (`<35`).

---

## 5. Yield Estimation Methodology

`YieldEstimationService` estimates productivity independently of suitability percentages:

$$\text{Expected Yield (t/ha)} = \text{Regional Baseline Yield} \times \prod_{f} m_f$$

1. **Baseline Priority:**
   - Verified database `CropCost.expected_yield_quintals_per_acre` converted to `tonnes/hectare` (`× 0.24710538`) when populated for the state/district.
   - Otherwise, official documented DES Kerala / KAU Package of Practices / ICAR ranges (`baseline_yield_min_t_ha`, `point`, `max` in `tonnes/hectare`).
2. **Evidence-Based Adjustment Multipliers ($m_f$):**
   - Only observed factors (`is_missing == False`) modify yield via conservative bounded linear mappings (`soil_type: 0.82-1.00`, `soil_ph: 0.80-1.00`, `nutrients: 0.85-1.05`, `water_availability: 0.70-1.05`, `rainfall: 0.80-1.00`, `temperature: 0.80-1.00`, `season: 0.78-1.00`).
   - Missing inputs use a neutral `1.00x` multiplier (`is_observed=False`) and lower yield confidence. Combined product is bounded to `[0.45, 1.12]`.
3. **Insufficient / Unit-Mismatched Cases:**
   - **Coconut:** Official DES Kerala statistics report `7,000-10,000 nuts/ha/yr` rather than standardized `tonnes/ha`. Rather than inventing a variety nut-weight conversion, the endpoint returns `status="insufficient_yield_unit_data"`, `expected_yield_range=null`, `confidence_level="LOW"`, and explains the unit limitation.
   - **Vegetables / Groundnut / Ginger:** Marked `yield_data_sufficiency="PARTIAL"` (`Vegetables` composite range `10-25 t/ha`; `Groundnut` KAU/KVK trial `1.1-1.4 t/ha`; `Ginger` KAU PoP `12-15 t/ha`), capping yield confidence at `MEDIUM` even under full field inputs.
   - **Unsupported crops:** Fail closed (`status="insufficient_data"`, `confidence_level="INSUFFICIENT"`).
4. **Production Output:** Computes `expected_yield_range` (`min`, `expected`, `max` in `tonnes/hectare`) and `total_expected_production` (`tonnes`) whenever `area_ha` or `area_acres` is provided.

---

## 6. Data Sources and References

| Source Name | Official URL | Availability & Coverage | Date Range / Cadence | Licensing / Attribution | Algorithm Component |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Kerala Agricultural University (KAU) — *Package of Practices Recommendations: Crops* | https://kau.in | Public PoP guidelines; Kerala / Palakkad crops & liming rules | 15th Ed. / current KAU PoP | **CC BY-SA 4.0**; mandatory KAU citation | `crop_suitability_service`, `yield_estimation_service` |
| Dept. of Economics & Statistics, Kerala (DES / EARAS) | https://ecostat.kerala.gov.in & https://dataportal.kerala.gov.in/ | District Area, Production & Productivity (Palakkad paddy ~2.5-3.5 t/ha, tapioca ~40-45 t/ha, banana ~20-30 t/ha, coconut 7k-10k nuts/ha) | Annual fiscal series | Govt. of Kerala Crown/State copyright; DES attribution required; commercial bulk redistribution restricted | `yield_estimation_service`, `agricultural_data_service` |
| ICAR Soil Health Card (SHC) Portal | https://soilhealth.dac.gov.in | Standard STL critical limits (OC, N, P, K) across India incl. Pattambi STL | Current national STL standard | Govt. of India / ICAR / DAC&FW attribution | `crop_suitability_service` |
| Indian Council of Agricultural Research (ICAR) | https://icar.org.in | Regional rice & crop productivity benchmarks | Multi-year publications | ICAR research attribution | `crop_suitability_service`, `yield_estimation_service` |
| India Meteorological Department (IMD) | https://mausam.imd.gov.in & https://dsp.imdpune.gov.in | Palakkad climate normals (SW ~1,572 mm, NE ~355-428 mm; summer peaks ~35-41.8°C) | LPA 1971-2020 / 1991-2020 | IMD / MoES attribution; bulk DSP subject to portal terms | `crop_suitability_service`, `yield_estimation_service` |
| KAU & Dept. of Soil Survey & Soil Conservation — Palakkad Survey (`soil_survey.json`) | https://kau.in | Bundled JSON covering 6 Palakkad taluks | Updated `2026-03-25` | Labeled `ESTIMATED` baseline only (explicit opt-in) | `agricultural_data_service` |

---

## 7. Assumptions and Limitations

1. Rule-based scoring weights and linear yield adjustment bounds are domain-grounded heuristics, not empirically fitted district regression coefficients; yield outputs are labeled `"Evidence-based agronomic estimate, not a guaranteed harvest outcome."`
2. Palakkad sub-regions differ markedly (e.g., Chittur rain-shadow vs Pattambi/Alathur vs Mannarkkad/Attappady hills); farmers should rely on Soil Health Card lab tests rather than regional taluk defaults when available.
3. Coconut DES productivity (`nuts/ha`) and composite `Vegetables` (`10-25 t/ha`) require crop-specific variety/weight observations before precise farm tonnage or financial projections.
4. District historical `WeatherObservation` and `CropCost` / `CropSuitability` DB tables currently have 0 rows until official datasets are imported cleanly in subsequent steps.

---

## 8. API Documentation

### `GET /api/v1/crops/catalog`
Returns supported regional crops, agronomic envelopes, baseline sufficiency status, and `OFFICIAL_DATA_SOURCES`.

### `GET /api/v1/crops/suitability`
- **Query Params:** `state` (`Kerala`), `district` (`Palakkad`), `taluk`, `season`, `soil_type`, `soil_ph` (`0-14`), `nitrogen_kg_ha`, `phosphorus_kg_ha`, `potassium_kg_ha`, `organic_carbon_pct`, `drainage`, `irrigation_available`, `water_source`, `rainfall_mm`, `temperature_c`, `humidity_pct`, `area_ha`, `area_acres`, `crop`, `farmer_profile_id`, `use_regional_soil_estimate` (`bool`, default `false`).
- **Response (`CropSuitabilityResponse`):** Ranked list of `assessments` containing `crop_name`, `suitability_score`, `suitability_grade`, `confidence_level`, `evidence_coverage_pct`, `factor_scores`, `missing_inputs`, `positive_factors`, `negative_factors`, `explanation`, and `evidence_sources`.

### `POST /api/v1/crops/estimate-yield`
- **Body (`YieldEstimationRequest`):** `crop_name` (required) plus optional location, `area_ha`/`area_acres`, soil/nutrient/water/climate/season inputs, `farmer_profile_id`, and `use_regional_soil_estimate`. Invalid numeric ranges return HTTP `422`.
- **Response (`YieldEstimationResponse`):** `crop_name`, `status`, `suitability_score`, `baseline_yield_per_ha`, `expected_yield_range` (`min`, `expected`, `max`), `yield_unit="tonnes/hectare"`, `total_expected_production` (`tonnes`), `adjustment_factors`, `combined_adjustment_multiplier`, `confidence_level`, `evidence_sources`, `missing_inputs`, `limiting_factors`, `explanation`, and `disclaimer`.

---

## 9. Test Results

- **Targeted Phase 3 tests (`backend/tests/test_phase3_crop_suitability_yield.py`):** **10 passed** (soil types, pH/acidity guidance, ICAR SHC nutrients & partial tests, water/drainage compatibility, Virippu/Mundakan/Puncha seasons, missing-input handling, weight validation, yield adjustments/DB override/Coconut & unknown crop limits, confidence scaling, and `/api/v1/crops/*` API validation).
- **Complete backend test suite (`.\backend\.venv\Scripts\pytest.exe backend/tests/`):** **127 passed, 2 warnings in 11.83s** (`0 failed`, `0 skipped`).
- **Alembic check:** `d2aca55c32fa (head)`.

---

## 10. Remaining Work (Post-Phase 3 Review)

1. Import verified historical weather (`WeatherObservation` / IMD/Open-Meteo) and KAU/DES Palakkad crop-cost datasets to upgrade Phase 3/4 precision from regional literature bounds to district empirical observations.
2. Integrate optional species-level vegetable profiles (e.g., Cowpea, Brinjal, Bhindi, Bitter Gourd matching the 38 Palakkad mandi commodities) and Coconut nut-weight conversion parameters if official KAU variety standards are added.
3. Proceed to Phase 4 (Cultivation Cost Estimation & downstream `FinancialCropOptimizer` wiring) and later Flutter UI integration after user review.

