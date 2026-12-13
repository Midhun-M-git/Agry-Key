# M5.4.3 — Flutter–Backend Integration Audit (Read-Only)

- **Project:** Agry-Key  
- **Branch:** `feature/phase2-hybrid-crop-allocation`  
- **Backend Commit Audited:** `b10bb7223e7ccfd721e23edf135a7844570c6daf`  
- **Flutter Commits Audited:** `fe2bf6959032b5735d4b6ff3d951124aea81b478`, `2db3beb00a549761bf0848e2421a4095981de4dc`  
- **Audit Mode:** Strictly read-only (no application code, backend schemas, tests, or Git state modified)

---

## 1. Audited Endpoints & Contracts

| Endpoint | Backend Schema / Router | Flutter Service / DTO / Screen | Contract Status |
|---|---|---|---|
| `POST /api/v1/auth/refresh` | `routers/auth.py:245-282` (`RefreshTokenPayload` -> `TokenResponse`) | `TokenService._performRefresh()` (`token_service.dart:149-184`), `ApiService.requestWithAuth` (`api_service.dart:49-83`) | **Aligned** |
| `GET /api/v1/onboarding/farm` | `routers/onboarding.py:57-95` (`SavedFarmProfileResponse`, `SavedPlotResponse`, `SavedSoilHealthSummary`) | `DecisionService.getSavedFarmProfile()`, `SavedFarmProfile`, `Plot`, `SavedSoilHealthCard` (`farm.dart`), `FarmerOnboardingScreen`, `CropAdvisoryScreen` | **Aligned** (with 1 High workflow gap when re-saving non-plot units; see §3) |
| `POST /api/v1/onboarding/farm` | `routers/onboarding.py:210-335` (`FarmOnboardingRequest`, `PlotInputSchema`, `FarmOnboardingResponse`) | `DecisionService.saveFarmProfile()`, `FarmOnboardingRequestDto`, `FarmOnboardingResult`, `FarmerOnboardingScreen` | **Partial** (plots aligned; non-plot units dropped on re-save) |
| `POST /api/v1/decision/plan` | `routers/decision.py:23-62`, `schemas/decision.py` (`DecisionPlanRequest` -> `DecisionPlanResponse`) | `DecisionService.createDecisionPlan()`, `DecisionPlanRequest`, `DecisionPlanResponse` (`decision_plan.dart`), `CropAdvisoryScreen`, `DecisionResultsSection` | **Mostly Aligned** (2 Medium response-parsing omissions in `allocation` & `ranking`; see §3) |

---

## 2. Detailed Contract & Behavior Verification

### A. Authentication, JWT Refresh, Retry & Session Expiry
- `ApiService.requestWithAuth` (`api_service.dart:49-83`) attaches `Authorization: Bearer <token>`, uses configurable timeout (`defaultTimeout = 15s`, `decisionPlanningTimeout = 30s`), intercepts `401`, invokes single-flight `TokenService.refreshTokens()`, retries **once**, and calls `TokenService.logout()` + `onSessionExpired?.call()` if refresh or retry fails.
- `TokenService._performRefresh` sends `{"refresh_token": refreshToken}` to `/api/v1/auth/refresh`, matching `RefreshTokenPayload` and `TokenResponse` (`access_token`, `refresh_token`, `token_type`).
- `FarmerOnboardingScreen` and `CropAdvisoryScreen` catch `ApiException.isAuthenticationError`, clear `TokenService` + `savedFarmProfileProvider`, and redirect cleanly via `context.go('/login')`.
- **Gap (Low):** `ApiService.onSessionExpired` is not wired globally at app startup (`main.dart` / `app_router.dart`), so legacy screens outside the decision/onboarding flow do not auto-redirect on refresh failure.

### B. Farm Profile GET/POST, Multi-Plot Handling & Area Completeness
- `SavedFarmProfile.fromJson` (`farm.dart:262-316`) accurately parses `farmer_profile_id`, `state`, `district`, `sub_district`, `village`, `latitude`, `longitude`, dynamic `voice_preference`, `plots[]`, `total_acreage`, `total_area_ha`, `farm_area_complete`, `warnings[]`, `default_soil_type`, `default_water_source`, `irrigation_available_inferred`, `latest_soil_health_card`, and `unit_counts`.
- Nullable `acreage`, `area_ha`, `total_acreage`, `total_area_ha`, `ph_level`, and `organic_carbon_percent` are preserved as `null` with zero fabricated defaults (`acreage ?? 1.0`, `phLevel ?? 6.5`, `organicCarbon ?? 0.6` removed).
- `SavedSoilHealthCard.fromJson` parses ISO-8601 timestamps with timezone offsets (`DateTime.tryParse`).
- `FarmerOnboardingScreen` supports adding/removing multiple plots, requires finite positive `acreage`, non-empty `soil_type` & `water_source`, surfaces `401`/`403`/`404`/`409`/`422` cleanly, and uses `Navigator.canPop` / `context.go('/dashboard')`.
- `CropAdvisoryScreen` detects `farmAreaComplete == false` and requires explicit user `farm_area` + `area_unit` input instead of using a partial sum.

### C. Water, Budget & Request Serialization (`DecisionPlanRequest`)
- Exact `snake_case` serialization with `farmer_profile_id` strictly omitted (`decision_plan.dart:332-360`).
- Dates (`observation_date`) formatted strictly as `YYYY-MM-DD`.
- `water.irrigation_available` is tri-state (`null` = Unknown, `true` = Yes, `false` = No) in both `WaterPlanInput` and `CropAdvisoryScreen` (`SegmentedButton<bool?>`); never inferred from `water_source`.
- Per-hectare / depth water units (`m3/ha`, `mm`) require explicit `water_area_scope` (`per_total_farm_ha` or `per_cultivated_ha`); `m3` uses `total_farm`; absent `available_water` leaves scope `unspecified`.
- `budget` is omitted completely when disabled (`_enableBudget == false`) — never coerced to `0`; `INR/ha` requires explicit `budget_area_scope` (`per_total_farm_ha` or `per_cultivated_ha`).
- `crop_bounds` validates `min <= max` and membership in `crops` before submission.

### D. Decision Response Parsing, M3 vs M4 Separation & UI Coverage
- HTTP `200` domain statuses (`OPTIMAL`, `FEASIBLE`, `INFEASIBLE`, `UNBOUNDED`, `TIME_LIMIT`, `INSUFFICIENT_DATA`, `SOLVER_ERROR`) are returned without throwing `ApiException` and rendered in `DecisionResultsSection._buildStatusBanner()`.
- M3 `total_score`, `evidence_coverage_pct`, `evidence_quality`, and `criterion_scores[]` are kept strictly separate from M4 `objective_value_inr`, `crop_allocations[]`, `expected_total_net_return_inr`, and `total_cultivation_cost_inr`.
- `conditional_ranked_crops` and `ranking.excluded_crops` are rendered in separate sections with `qualification_warnings` and `exclusion_reasons`.
- `enforced_constraints`, `omitted_constraints`, `independent_validation` (`is_valid`, `checks`, `violations`), `scenario_return_summary` (with non-probability disclaimer), `allocation.sensitivity_analysis`, `missing_inputs`, `warnings`, `disclaimers`, and `input_provenance` are parsed and rendered.
- Buyer routes (`/buyer-dashboard`, `BuyerDashboardScreen`), AI voice (`_VoiceInterviewDialog`, `VoiceCompanionBar`, `TTSService`), and localization (`AppLocalizations`, `localeProvider`) remain intact.

---

## 3. Exact Mismatches & Findings

### Finding 1 — **HIGH:** Re-onboarding via `FarmerOnboardingScreen` drops existing `LivestockUnit` / `PoultryUnit` / `AquacultureUnit` rows (or triggers `409`)
- **Backend behavior:** `GET /api/v1/onboarding/farm` (`SavedFarmProfileResponse` in `backend/app/schemas/onboarding.py:93-115`) returns only `unit_counts` (`{"plots": ..., "livestock_units": ..., "poultry_units": ..., "aquaculture_units": ...}`), not the saved livestock/poultry/aquaculture objects. Meanwhile `POST /api/v1/onboarding/farm` (`_sync_units_for_profile` in `backend/app/routers/onboarding.py:173-207`) syncs `req.livestock`, `req.poultry`, and `req.aquaculture` against all existing rows in DB and deletes any omitted unreferenced units (or returns `409 Conflict` if `LivestockRecord` / `PoultryRecord` / `AquacultureRecord` references them).
- **Flutter behavior:** `FarmerOnboardingScreen._prefillFromSavedProfile()` (`farmer_onboarding_screen.dart:166-190`) only prefills `plots`. When a farmer who previously onboarded livestock, poultry, or aquaculture opens `FarmerOnboardingScreen` to edit a plot and submits `Save & Continue`, `FarmOnboardingRequestDto` sends `livestock: []`, `poultry: []`, `aquaculture: []` — silently deleting those units or failing with `409`.
- **Impact:** Data loss of secondary farm units or blocked plot updates on re-onboarding.

### Finding 2 — **MEDIUM:** M4 `allocation.excluded_crops` and `allocation.conditional_crops_separated` are not parsed or rendered
- **Backend schema:** `FarmAllocationResponse` (`backend/app/intelligence/decision/allocation_models.py:270-271`) emits `excluded_crops: List[ExcludedAllocationCrop]` (`MISSING_FINANCIAL_RETURN`, `MISSING_COST`, `MISSING_VERIFIED_WATER`, `INCOMPATIBLE_UNIT`, `INFEASIBLE`, `INSUFFICIENT_DATA`) and `conditional_crops_separated: List[ExcludedAllocationCrop]`.
- **Flutter DTO/UI:** `FarmAllocationResponse` (`decision_plan.dart:960-1047`) omits `excluded_crops` and `conditional_crops_separated`. If a crop is agronomically feasible in M3 (`primary_ranked_crops`) but excluded from M4 optimization due to `MISSING_COST` or `MISSING_FINANCIAL_RETURN`, the user sees no M4 exclusion explanation.

### Finding 3 — **MEDIUM:** `CropRankingResponse.weight_configuration` and M3 weight-sensitivity analysis (`ranking.sensitivity_analysis`) are not parsed or rendered
- **Backend schema:** `CropRankingResponse` (`backend/app/intelligence/decision/ranking_models.py:297, 311`) includes `weight_configuration` (`is_provisional`, `provisional_notice`) and M3 `sensitivity_analysis` (`rank_stability_label`, `top_rank_stability_ratio`, `methodology_note`).
- **Flutter DTO/UI:** `CropRankingResponse` (`decision_plan.dart:747-783`) omits both fields; `DecisionResultsSection` renders M4 allocation sensitivity but not M3 weight-sensitivity stability or provisional MCDA weight notices.

### Finding 4 — **LOW:** Client-side `maxLength: 50` missing on `FarmerOnboardingScreen` plot text inputs
- **Backend schema:** `PlotInputSchema` (`backend/app/schemas/onboarding.py:11-14`) enforces `max_length=50` on `plot_name`, `soil_type`, and `water_source`.
- **Flutter UI:** `FarmerOnboardingScreen` does not set `maxLength: 50` on those `TextField`s (backend `422` is handled cleanly via `ApiException`, but client-side hints prevent unnecessary round-trips).

### Finding 5 — **LOW:** Global `ApiService.onSessionExpired` is unset & `farmer_costs_by_crop` / `farmer_prices_by_crop` lack UI form editors
- `ApiService.onSessionExpired` is only handled locally in `FarmerOnboardingScreen` and `CropAdvisoryScreen`; wiring it globally at app/router root protects legacy screens too.
- `FarmerCostItemInput` and `FarmerPriceOverrideInput` DTOs exist in `decision_plan.dart`, but `CropAdvisoryScreen` does not yet expose UI rows for entering custom per-crop cost/price overrides.

---

## 4. Test Evidence Observed

- **Flutter test run (`Set-Location d:\Agry-key\Frontend; flutter test --no-pub`):** **117 passed, 0 failed**.
  - Existing suites passing: `alerts_screen_test.dart`, `distribution_manifest_test.dart`, `language_switching_test.dart`, `responsive_layout_test.dart` (including `CropAdvisoryScreen` across `320x640`, `360x800`, `412x915` at `1.0x`, `1.3x`, `2.0x` text scales), `voice_navigation_test.dart`, `widget_test.dart`.
  - M5.4.2 suites passing (using `MockClient` and `_FakeDecisionService`):
    - `decision_dtos_test.dart`: nullable acreage/pH/OC, incomplete farm area, SHC timezone `datetime`, tri-state irrigation, absent budget omission, `snake_case`, no `farmer_profile_id`, separate M3 vs M4 metrics.
    - `decision_api_service_test.dart`: `200 GET`/`POST`, `401` + single-flight refresh + 1 retry, failed refresh logout + `onSessionExpired`, `403`/`404`/`409`/`422` Pydantic detail parsing, `TimeoutException`, HTTP `200` `INFEASIBLE`.
    - `decision_widgets_test.dart`: `404` onboarding prompt, `farmAreaComplete == false` explicit area prompt, loading indicator, `OPTIMAL`/`INFEASIBLE`/`INSUFFICIENT_DATA`/`SOLVER_ERROR` states, multi-plot add/remove, validation failure, `409` conflict banner.
- **Backend test suite (latest prior run at `b10bb722`):** **236 passed, 0 failed**.

---

## 5. Unverified Areas

1. **Live End-to-End HTTP Execution (Flutter -> Running FastAPI Server):** Flutter tests used mocked HTTP (`MockClient`) and `_FakeDecisionService`. End-to-end network execution from the Flutter app/emulator (`--dart-define=BACKEND_URL=...`) against the live FastAPI + PostgreSQL/SQLite backend (including real OTP login -> `GET /onboarding/farm` -> `POST /onboarding/farm` -> `POST /decision/plan`) has **not** been executed yet.
2. **Real Device Voice STT & Android Network Cleartext/TLS:** Not tested in headless `flutter test`.

---

## 6. Recommended Correction Sequence (Before Live Smoke Testing)

1. **Fix Finding 1 (High):** Either extend `SavedFarmProfileResponse` (`GET /api/v1/onboarding/farm`) with saved `livestock`, `poultry`, and `aquaculture` lists so `FarmerOnboardingScreen` prefills and preserves them on re-save, OR make `POST /api/v1/onboarding/farm` / `FarmerOnboardingScreen` support plot-only updates without wiping existing non-plot units when the user didn't edit them.
2. **Fix Finding 2 & 3 (Medium):** Add `ExcludedAllocationCrop` (`allocation.excluded_crops`, `allocation.conditional_crops_separated`), `CropRankingResponse.weight_configuration`, and M3 `ranking.sensitivity_analysis` to `decision_plan.dart` and render them in `DecisionResultsSection`.
3. **Fix Finding 4 & 5 (Low):** Add `maxLength: 50` on onboarding plot text fields, wire `ApiService.onSessionExpired` globally in `main.dart`/`app_router.dart`, and optionally add per-crop cost/price override editors in `CropAdvisoryScreen`.
4. **Live Smoke Test:** Run FastAPI locally (`uvicorn app.main:app`) and test the real Flutter flow with `--dart-define=BACKEND_URL=http://10.0.2.2:8000` (or `http://127.0.0.1:8000`).

---

## 7. Final Readiness Assessment

- **Overall Readiness:** **Conditionally Ready for Controlled Integration Testing** — core authentication, token refresh, `GET /onboarding/farm`, `POST /decision/plan`, tri-state water/budget scopes, missing-data preservation, and all 7 solver-status renderings are contract-aligned and backed by 117 passing Flutter tests.
- **Blocking Defect Before Production Onboarding Updates:** **Finding 1 (High)** must be resolved before farmers with saved livestock, poultry, or aquaculture units use `FarmerOnboardingScreen` to edit plots, to avoid unintentional deletion or `409` conflicts on non-plot units.
