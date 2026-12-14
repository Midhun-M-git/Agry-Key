# Agry-Key Data Sources Specification

## 1. Purpose
Documents all authorized agricultural market, meteorological, soil, and cultivation-cost data sources configured for Agry-Key, starting with **Palakkad District, Kerala, India**.

---

## 2. Market Price Sources

### 2.1 AGMARKNET / data.gov.in Variety-Wise Daily Market Prices
- **Dataset:** https://data.gov.in/resource/variety-wise-daily-market-prices-data-commodity
- **API Endpoint Pattern:** `https://api.data.gov.in/resource/{DATA_GOV_IN_RESOURCE_ID}?api-key={DATA_GOV_IN_API_KEY}&format=json&limit=...&offset=0`
- **Auth & Config:** `DATA_GOV_IN_API_KEY` and `DATA_GOV_IN_RESOURCE_ID` (default `9ef84268-d588-465a-a308-a864a43d0070`) in `app.core.config.Settings`. Secrets are redacted from all logs, exceptions, raw error records, and monitoring endpoints.
- **Adapter Registry (`dataset_adapters.py`):** Field-alias normalization (`commodity`/`Commodity`, `market`/`Market`, `modal_price`/`Modal_Price`, etc.) plus future adapter placeholders (`daily_mandi_arrivals`, `district_crop_production`, `crop_yield_stats`).
- **Priority Markets:** Palakkad APMC, Alathur Mandi, Wadakkanchery / Thrissur APMC, Pollachi APMC (neighboring cross-border reference, never mislabeled as Palakkad).
- **Extracted Fields:** `state`, `district`, `market` (`mandi_name`), `commodity` (`commodity_name`), `variety`, `grade`, `arrival_date`, `min_price`, `max_price`, `modal_price`, `arrival_quantity`, `price_unit`, `official_source`, `fetched_at`.
- **Fallback Policy:** When `DATA_GOV_IN_API_KEY` is missing or the API is unreachable, archival reference records (`is_live=False`) are labeled `STALE` or `HISTORICAL`—never `LIVE` or `is_fresh=True`.

---

## 3. Meteorological Sources

### 3.1 Open-Meteo Historical Weather API
- **Reference:** https://open-meteo.com/en/docs/historical-weather-api
- **Endpoint:** `https://archive-api.open-meteo.com/v1/archive`
- **Variables Collected:**
  - `precipitation_sum` (Daily rainfall, mm)
  - `temperature_2m_max`, `temperature_2m_min`, `temperature_2m_mean` (°C)
  - `relative_humidity_2m_mean` (%)
  - `wind_speed_10m_max` (km/h)
  - `shortwave_radiation_sum` (Solar radiation, MJ/m²)
  - `et0_fao_evapotranspiration` (Reference evapotranspiration, mm)
  - `soil_moisture_0_to_7cm_mean` (m³/m³, where available)
- **Data Quality:** Stored as `HISTORICAL` with `spatial_precision` (`FARM_COORDINATES` or `DISTRICT_CENTROID`).

### 3.2 Open-Meteo Short-Range Forecast API
- **Endpoint:** `https://api.open-meteo.com/v1/forecast`
- **Purpose:** Current operational observations and 7-day daily forecasts only. Never extrapolated into 6-month daily weather claims.

---

## 4. Soil & Agronomic Sources

- **District Soil Surveys (`backend/app/core/regions/<state>/<district>/soil_survey.json`):**
  - Palakkad includes 6 taluks (Alathur, Chittur, Palakkad, Ottapalam, Mannarkkad, Pattambi) attributed to Kerala Agricultural University (KAU) & Department of Soil Survey and Soil Conservation.
- **Farmer Soil Health Cards (`farmer_soil_health_cards`):**
  - Lab-tested pH, organic carbon, N/P/K status linked to `farmer_profile_id` and `plot_id` (`FARMER_PROVIDED`). Missing lab metrics remain explicitly `None`.

---

## 5. Cultivation Cost Sources

- **Tables:** `cultivation_cost_records` (append-only historical cost records) & `crop_costs` (per-acre benchmark CSV loader).
- The [Kerala cost input guide](KERALA_COST_INPUT_SOURCES.md) covers dated labour notifications, electricity classifications, fertilizer, diesel, water, rent, credit and insurance. Historical MGNREGA and current VB–G RAM G scheme wages are separate from negotiated agricultural labour costs.
- Cost windows include both `effective_from` and `effective_to`. For legacy observations, `effective_date` supplies the start.
- **Honesty Policy:** Hardcoded Python lists in legacy scripts are not labeled `LIVE` unless dynamically parsed from official feeds. Missing costs remain `UNAVAILABLE`.

---

## 6. Data Limitations
- `data.gov.in` requires an active API key and enforces rate limits (429 responses handled via exponential backoff).
- Open-Meteo historical archive may lag the current date by ~2–5 days; short-range forecast covers recent/upcoming days.
- District centroid weather reduces spatial precision compared to GPS farm coordinates and is explicitly tagged `DISTRICT_CENTROID`.

