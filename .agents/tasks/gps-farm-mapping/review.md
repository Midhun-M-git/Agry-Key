# GPS Farm Mapping – Code Review

**Commits reviewed:** b601fed, 8d95ebf, e8fdb9b, 7d17cc3 (HEAD~3..HEAD, with b601fed as the base; backend changes are in b601fed which precedes the diff base but were read directly from source)

---

## Checklist Results

### 1. Endpoint returns HTTP 200 (not 4xx) when dataset is missing

**PASS.** `auto_analyse_plot` (onboarding.py:797) wraps every inference step (soil, crops, weather zone, water source, market prices) in a try/except. Missing data appends to `data_gaps` and the function always reaches the final `return PlotAutoAnalyseResponse(...)`. The only 4xx paths are:
- `422` for coordinates outside `[-90,90] / [-180,180]` (Pydantic field validators in schema)
- `422` for the exact point `(0.0, 0.0)` ("Null Island" guard, line 812-813)

Both are coordinate validation, consistent with "only 4xx for invalid coordinates."

### 2. No new farmer input fields

**PASS.** `PlotAutoAnalysisScreen` contains no `TextField`, `TextFormField`, `DropdownButton`, `Slider`, `Checkbox`, `Switch`, or `Radio` widgets. The screen is display-only with a single "Confirm & Save Plot" action button.

### 3. Buyer flow not broken

**PASS.** In `location_setup_screen.dart` (line 367), the buyer branch executes first:
```dart
if (ref.read(userProvider).userOccupation == "Buyer") {
  Navigator.pushReplacement(...BuyerDashboardScreen()...);
} else {
  // GPS-first check
}
```
The GPS-first navigation is in the `else` branch; Buyer users never reach it.

### 4. Existing test coverage not removed

**PASS.** `test_auth_geo_onboarding.py` retains 5 test functions; `test_farm_mapping.py` retains 5 test functions. The commit message records these tests passing ("10 passed in 7.22s" / "all passed"). Flutter tests `test/farm_mapping_test.dart` and `test/farmer_onboarding_test.dart` both pass (15/15 per commit log).

### 5. No hardcoded fake data beyond approved geographic inference rules

**PASS.** All hardcoded values are geographic inferences:
- Soil type: `LATERITE` for Kerala/Karnataka/Goa lat < 11.5, `LOAMY` otherwise (acceptable)
- Crops: `["Rice","Coconut","Banana"]` for Kerala, `["Rice","Sugarcane","Maize"]` for Karnataka (accepted fallback when `crop_suitability_service` returns no results)
- Weather zone: state-level classification (`Tropical wet`, `Semi-arid`, etc.) from known climatology
- Water source: Kerala lon < 76.5 → IRRIGATED, else RAINFED (coastal vs inland geography)

All other states have missing values reported via `data_gaps`, not hardcoded.

### 6. `_confirmAndSave` preserves the non-`saveDirectlyToBackend` path

**PASS.** The `else` branch (lines ~987–1006 in farm_map_measurement_screen.dart) calls `Navigator.pop(context, FarmMapMeasurementResult(...))` with the identical payload as the original code. The new `if (widget.saveDirectlyToBackend)` block pushes `PlotAutoAnalysisScreen` and then pops; the `else` block is unchanged behaviour.

---

## Schema / API Contract

Request and response field names are aligned across backend and Flutter:

| Backend (`PlotAutoAnalyseRequest`) | Flutter (`autoAnalysePlot` body) |
|---|---|
| `centroid_lat` | `'centroid_lat'` |
| `centroid_lon` | `'centroid_lon'` |
| `area_acres` | `'area_acres'` |
| `district` | `'district'` |
| `state` | `'state'` |

| Backend (`PlotAutoAnalyseResponse`) | Flutter (`PlotAutoAnalyseResult.fromJson`) |
|---|---|
| `soil_type` | `'soil_type'` |
| `water_source` | `'water_source'` |
| `top_crops` | `'top_crops'` |
| `weather_zone` | `'weather_zone'` |
| `data_gaps` | `'data_gaps'` |

`DataGapItem` fields (`field`, `reason`) match in both layers.

---

## Route Ordering

`/plots/auto-analyse` (POST, two path segments) is registered after `/plots/{plot_id}/recalculate` (POST, three segments). No ambiguity: Starlette cannot match a two-segment path against a three-segment pattern. No routing conflict.

---

## GoRoute Placeholder

The `/plot-auto-analysis` GoRoute in `app_router.dart` constructs `PlotAutoAnalysisScreen` with `centroidLat: 0, centroidLon: 0`. No existing app code navigates to this route via `context.go`; it is only reached via `Navigator.push` from `FarmMapMeasurementScreen` with real coordinates. If a deep link or redirection sends a user to this named route, the screen will show the error/unavailable card (the backend rejects `(0,0)` with 422), but the Confirm button remains functional. This is a cosmetic degradation on an unreachable code path, not a correctness or safety failure.

---

## Notes (not blockers)

- The new `saveDirectlyToBackend=true` navigation path and `PlotAutoAnalysisScreen` have no dedicated Flutter widget or unit tests. The existing test suites pass, so existing coverage is intact, but the new path is untested. The task does not require new tests to be added.
- `run_daily_ingestion.py` fix (treating `backfill_district_history` return as `List[IngestionRun]` rather than a single object) is a correct bug fix unrelated to the GPS feature.

---

**Verdict: APPROVED** — All task-specified checks pass. No correctness, security, or data failures on reachable paths.
