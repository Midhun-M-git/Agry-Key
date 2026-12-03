# data.gov.in Historical Date & Kerala/Palakkad Diagnostic Report

**Diagnostic Date:** 2026-12-03  
**Resource ID Tested:** `9ef84268-d588-465a-a308-a864a43d0070`  
**Endpoint:** `https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070?api-key=[REDACTED]&format=json`  
**Mode:** Strictly Read-Only (zero database writes, zero `.env` edits, zero production code changes).  

---

## 1. Outcome Classification

This investigation establishes a combined finding (**Outcomes B, C, and D**):

- **Primary Finding — Outcome B (Only the latest snapshot is accessible):** Resource `9ef84268-d588-465a-a308-a864a43d0070` serves **only the current day's snapshot (`03/12/2026`)**. It does **not** retain or expose historical dates (`02/12/2026`, `01/12/2026`).
- **Spelling Finding — Outcome C (State & district filter mismatch):** In `data.gov.in`, Kerala is stored as **`"Keralam"`** (not `"Kerala"`), and Palakkad is stored as **`"Palakad"`** (one `k`, not `"Palakkad"`). Filtering by `"Kerala"` or `"Palakkad"` therefore returned `0`, while filtering by `"Keralam"` returned `196–215` records and `"Palakad"` returned **`38` genuine records**, all dated `03/12/2026`.
- **Filter Quirk — Outcome D (Date filter requires `.keyword`):** Passing `filters[arrival_date]=02/12/2026` or `01/12/2026` without `.keyword` silently matched `/12/2026` tokens and returned `6,879` records actually dated `03/12/2026`. Using exact keyword matching (`filters[arrival_date.keyword]`) accurately returned `6,879` for `03/12/2026` and `0` for `02/12/2026` and `01/12/2026`.

---

## 2. Date Filtering Tests (All Keys Redacted)

| Query Tested (`limit=100, offset=0`) | HTTP Status | Elapsed (s) | API `total` | Returned Count | Distinct States (in page) | Distinct Districts (in page) | Distinct `arrival_date`s Observed |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `filters[arrival_date]=03/12/2026` | 200 | 1.143 | 6879 | 100 | 8 | 21 | `03/12/2026` |
| `filters[arrival_date.keyword]=03/12/2026` | 200 | 1.039 | 6879 | 100 | 8 | 21 | `03/12/2026` |
| `filters[arrival_date]=02/12/2026` | 200 | 0.744 | **6879** *(filter ignored)* | 100 | 8 | 21 | **`03/12/2026`** *(mismatched)* |
| `filters[arrival_date.keyword]=02/12/2026` | 200 | 0.416 | **0** | 0 | 0 | 0 | `[]` |
| `filters[arrival_date]=01/12/2026` | 200 | 0.808 | **6879** *(filter ignored)* | 100 | 8 | 21 | **`03/12/2026`** *(mismatched)* |
| `filters[arrival_date.keyword]=01/12/2026` | 200 | 0.936 | **0** | 0 | 0 | 0 | `[]` |

**Diagnosis:** Always use `filters[arrival_date.keyword]` (and `.keyword` for string fields) when exact matching on `data.gov.in` OpenSearch resources; un-keyworded `filters[arrival_date]` splits on `/` and matches `03/12/2026` even when querying `01/12/2026` or `02/12/2026`.

---

## 3. Kerala vs `Keralam` State & District Findings

### State Filter Probes (`limit=100, offset=0`)
| Query Tested | HTTP Status | Elapsed (s) | API `total` | Returned Count | Districts Sampled | Dates Observed |
| :--- | :---: | :---: | :---: | :---: | :--- | :--- |
| `filters[state]=Kerala` | 200 | 1.196 | 0 | 0 | `[]` | `[]` |
| `filters[state.keyword]=Kerala` | 200 | 0.441 | 0 | 0 | `[]` | `[]` |
| `filters[state]=Keralam` | 200 | 2.789 | 215 | 100 | Alappuzha, Ernakulam, Kasargod, Kottayam, Kozhikode(Calicut), **Palakad**, Thirssur, Thiruvananthapuram, Wayanad | `03/12/2026` |
| `filters[state.keyword]=Keralam` | 200 | 0.535 | 215 | 100 | Same 9 districts (`Palakad`, `Thirssur`, `Kasargod`, etc.) | `03/12/2026` |

### Combined `Keralam` + Date Tests
- `filters[state.keyword]=Keralam&filters[arrival_date]=03/12/2026` $\rightarrow$ HTTP 200, `total: 215`, `count: 100`.
- `filters[state.keyword]=Keralam&filters[arrival_date]=02/12/2026` & `01/12/2026` $\rightarrow$ returned `total: 215` (all `03/12/2026`) due to the un-keyworded `arrival_date` quirk above.
- **Palakad Exact Date Checks (`filters[district.keyword]=Palakad` + `filters[arrival_date.keyword]`):**
  - `03/12/2026`: HTTP 200, **`total: 38`, `count: 38`**
  - `02/12/2026`: HTTP 200, **`total: 0`, `count: 0`**
  - `01/12/2026`: HTTP 200, **`total: 0`, `count: 0`**

### Exact `Keralam` District Counts Observed (`filters[state.keyword]=Keralam`, offsets 0, 100, 200)
`196` records retrieved across 3 pages (all dated `03/12/2026`):
- `Ernakulam`: 70
- `Palakad`: 36 (38 via direct `filters[district.keyword]=Palakad` after intraday update)
- `Kottayam`: 30
- `Kozhikode(Calicut)`: 27
- `Thiruvananthapuram`: 20
- `Alappuzha`: 9
- `Kannur`: 2
- `Thirssur`: 2

---

## 4. Unfiltered Dataset Coverage Scan

Paginated unfiltered `GET` (`limit=1000`, `offset=0..6000`):
- **Pages fetched before API pagination cutoff:** 7 requests (`offset=0..5000` returned 1,000 records each; `offset=6000` & `6500` returned `count: 0` with `total` shifting intraday to `4000`/`4375`, indicating an OpenSearch ~6,000 offset limit and/or live intraday refresh).
- **Total records examined:** `6,000` (out of `6,879` initially reported).
- **Distinct `arrival_date`s across all 6,000 records:** **`03/12/2026` ONLY** (`min = 03/12/2026`, `max = 03/12/2026`, `6,000 / 6,000` records).
- **Records per state (out of 6,000 examined):**
  - Tamil Nadu: 4,809 | Keralam: 198 | Uttar Pradesh: 164 | Andhra Pradesh: 120 | Punjab: 107 | Himachal Pradesh: 76 | Haryana: 75 | Telangana: 63 | Assam: 51 | Maharashtra: 47 | Odisha: 41 | Madhya Pradesh: 39 | Uttarakhand: 30 | Rajasthan: 25 | West Bengal: 22 | Bihar: 20 | Karnataka: 20 | Andaman and Nicobar: 19 | Chandigarh: 19 | Gujarat: 17 | Jammu and Kashmir: 16 | Meghalaya: 13 | Nagaland: 6 | Tripura: 3.

---

## 5. Verified `Palakad` District Records (`03/12/2026` — All 38 Records)

Found via `filters[district.keyword]=Palakad` (`02/12/2026` = 0, `01/12/2026` = 0). Markets present: **Kollengode Market** (36), **Alenellur VFPCK Market** (1), **Agali VFPCK Market** (1). Explicit `price_unit` and `arrival_quantity` keys are absent in the raw API payload.

| # | Market | Commodity | Variety | Grade | Arrival Date | Min Price | Modal Price | Max Price |
|---|---|---|---|---|---|---:|---:|---:|
| 1 | Kollengode Market | Cucumbar(Kheera) | Cucumbar | FAQ | 03/12/2026 | 2000 | 2200 | 2400 |
| 2 | Kollengode Market | Drumstick | Drumstick | FAQ | 03/12/2026 | 8000 | 8200 | 8400 |
| 3 | Kollengode Market | Little gourd(Kundru) | Other | FAQ | 03/12/2026 | 4600 | 4800 | 5000 |
| 4 | Kollengode Market | Snakeguard | Snakeguard | FAQ | 03/12/2026 | 2200 | 2400 | 2600 |
| 5 | Kollengode Market | Banana | Nendra Bale | Grade B | 03/12/2026 | 5000 | 5200 | 5400 |
| 6 | Alenellur  VFPCK Market | Banana | Nendra Bale | Grade A | 03/12/2026 | 3000 | 3200 | 3400 |
| 7 | Kollengode Market | Colacasia | Other | FAQ | 03/12/2026 | 5000 | 5200 | 5400 |
| 8 | Kollengode Market | Bitter gourd | Bitter Gourd | FAQ | 03/12/2026 | 3000 | 3200 | 3400 |
| 9 | Kollengode Market | Cabbage | Cabbage | FAQ | 03/12/2026 | 2200 | 2400 | 2600 |
| 10 | Kollengode Market | Green Chilli | Green Chilly | FAQ | 03/12/2026 | 5600 | 5800 | 6000 |
| 11 | Kollengode Market | Onion | Small | FAQ | 03/12/2026 | 7600 | 7800 | 8000 |
| 12 | Kollengode Market | Pumpkin | Pumpkin | FAQ | 03/12/2026 | 1500 | 1700 | 1900 |
| 13 | Kollengode Market | Cluster beans | Cluster Beans | FAQ | 03/12/2026 | 2600 | 2800 | 3000 |
| 14 | Kollengode Market | Cowpea(Veg) | Cowpea (Veg) | FAQ | 03/12/2026 | 3600 | 3800 | 4000 |
| 15 | Kollengode Market | French Beans(Frasbean) | Other | FAQ | 03/12/2026 | 5600 | 5800 | 6000 |
| 16 | Kollengode Market | Amaranthus | Amaranthus | FAQ | 03/12/2026 | 2000 | 2200 | 2400 |
| 17 | Kollengode Market | Potato | Potato | FAQ | 03/12/2026 | 3600 | 3800 | 4000 |
| 18 | Kollengode Market | Pineapple | Pine Apple | Grade B | 03/12/2026 | 4600 | 4800 | 5000 |
| 19 | Kollengode Market | Carrot | Carrot | FAQ | 03/12/2026 | 4600 | 4800 | 5000 |
| 20 | Kollengode Market | Cauliflower | Cauliflower | FAQ | 03/12/2026 | 2600 | 2800 | 3000 |
| 21 | Kollengode Market | Elephant Yam(Suran)/Amorphophallus | Amorphophallus | FAQ | 03/12/2026 | 3500 | 3700 | 3900 |
| 22 | Kollengode Market | Ginger(Green) | Green Ginger | FAQ | 03/12/2026 | 8000 | 8200 | 8400 |
| 23 | Kollengode Market | Bottle gourd | Bottle Gourd | FAQ | 03/12/2026 | 2000 | 2200 | 2400 |
| 24 | Kollengode Market | Bhindi(Ladies Finger) | Bhindi | FAQ | 03/12/2026 | 2500 | 2700 | 2900 |
| 25 | Kollengode Market | Onion | Big | FAQ | 03/12/2026 | 4600 | 4800 | 5000 |
| 26 | Kollengode Market | Sweet Potato | Sweet Potato | FAQ | 03/12/2026 | 3600 | 3800 | 4000 |
| 27 | Kollengode Market | Tapioca | Tapioca | FAQ | 03/12/2026 | 2500 | 2700 | 2900 |
| 28 | Kollengode Market | Banana | Palayamthodan | Grade B | 03/12/2026 | 3600 | 3800 | 4000 |
| 29 | Kollengode Market | Brinjal | Brinjal | FAQ | 03/12/2026 | 2500 | 2700 | 3000 |
| 30 | Kollengode Market | Ashgourd | Ashgourd | FAQ | 03/12/2026 | 2000 | 2200 | 2400 |
| 31 | Kollengode Market | Garlic | Garlic | FAQ | 03/12/2026 | 16000 | 18000 | 20000 |
| 32 | Kollengode Market | Green Avare(W) | Green Avare (W) | FAQ | 03/12/2026 | 5600 | 5800 | 6000 |
| 33 | Kollengode Market | Beetroot | Beetroot | FAQ | 03/12/2026 | 3000 | 3200 | 3400 |
| 34 | Kollengode Market | Lemon | Other | FAQ | 03/12/2026 | 4600 | 4800 | 5000 |
| 35 | Kollengode Market | Mango(Raw-Ripe) | Mango - Raw-Ripe | FAQ | 03/12/2026 | 7600 | 7800 | 8000 |
| 36 | Kollengode Market | Tomato | Tomato | FAQ | 03/12/2026 | 2600 | 2800 | 3000 |
| 37 | Kollengode Market | Banana | Poovan | Grade B | 03/12/2026 | 5000 | 5200 | 5400 |
| 38 | Agali VFPCK Market | Banana | Nendra Bale | Grade A | 03/12/2026 | 2800 | 3000 | 3150 |

---

## 6. Limitations & Recommended Next Step

### Limitations Observed
1. **Single-Day Rolling Window:** Resource `9ef84268-d588-465a-a308-a864a43d0070` overwrites/replaces daily snapshots rather than retaining past days (`01/12/2026`, `02/12/2026` returned `0` records).
2. **Non-Standard Spelling in API:** State is `"Keralam"` (not `"Kerala"`), and districts include `"Palakad"`, `"Thirssur"`, `"Kasargod"`, `"Kozhikode(Calicut)"`.
3. **Pagination Cap:** Unfiltered `offset >= 6000` returned `0` records despite `total=6879`; state/district-scoped filtering (`Keralam` / `Palakad`) avoids hitting the 6,000-offset ceiling.
4. **Filter Syntax Caveat:** Un-keyworded `filters[arrival_date]` ignores exact date matching; `.keyword` filters are required for exact matches.

### Recommended Next Step (Upon Your Approval)
1. **Update normalizer & client filter aliases (small targeted fix):** Map `"Keralam" -> "Kerala"` and `"Palakad" -> "Palakkad"` in `normalizer.py` on ingest, and allow querying `data.gov.in` with `filters[state.keyword]=Keralam` / `filters[district.keyword]=Palakad`.
2. **Build Genuine History via Two Complementary Paths:**
   - **Daily Automated Capture:** Schedule `ingest-data-gov --state Keralam` daily (via Render Cron Job / Task Scheduler) using Agry-Key's append-only `market_price_trends` storage so every day accumulates permanently.
   - **Historical Seed Backfill from Official Archive Dataset:** Identify and configure an official historical/archival AGMARKNET dataset resource on `data.gov.in` (or official Kerala State Agricultural Prices / Directorate of Economics & Statistics CSV archive) to backfill past months/years for Phase 2 forecasting (`SARIMA`/`ETS`/`XGBoost`), since `9ef84268-d588-465a-a308-a864a43d0070` holds today's snapshot only.

