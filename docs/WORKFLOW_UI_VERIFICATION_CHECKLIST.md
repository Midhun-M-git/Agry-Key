# App verification and accuracy

14 December 2026 | fix/agronomic-correctness-and-provenance

A check mark covers only the evidence in the row. Live probes used the configured development PostgreSQL database. Test suites used isolated data.

## Verification checklist

| Check | Result | Evidence |
|---|---|---|
| Flutter widgets and unit tests | [x] SUCCESS | 153 passed. Verified the planting picker remains accessible on a saved confirmed plot during a simulated server timeout. Includes saved location, onboarding, layouts, translations, mapping, decision screens and missing soil values. |
| Planting cycle | [x] SUCCESS | Tested preview isolation, legacy storage, per-plot completion, explicit speech parsing and picker confirmation. |
| Map zoom and marking | [x] SUCCESS in widget test | Zoom reached 23, a corner was placed at the centre and zoom returned to 22. Above 19, the same imagery is magnified. Field accuracy remains unverified. |
| Conversation | [x] SUCCESS in automated tests | Verified a Malayalam response, follow-up history, clear chat and backend message limits. |
| Live hands-free conversation | [ ] UNVERIFIED | Emulator opened the welcome screen. Microphone recognition, speaker timing and live model replies need a signed-in device. |
| Soil and market lookups | [x] SUCCESS for sample requests | The ISRIC point query returned all five properties at 10.78, 76.20. The Thrissur provider spelling returned 58 rows dated 14 December 2026. The sample still lacked an official diesel quote. |
| Live planting through harvest | [ ] UNVERIFIED | Check microphone recognition, offline harvest sync and fresh recommendations on a test farm. |
| Flutter analysis | [ ] WARNINGS | No errors with CI flags. 14 warnings and 154 information messages remain. |
| Backend suite | [x] SUCCESS for executed cases | 414 passed, zero failed, four skipped on local SQLite. Includes regional eligibility, allocation, economics, cost basis, typed outcomes, crop coverage and dated cost selection. |
| Skipped backend cases | [ ] PENDING | Three Docker startup tests require a dedicated local PostgreSQL instance. One field evaluation requires chronological, verified harvest outcomes. |
| Migration | [x] SUCCESS | One head 9fa21c40e7b3. SQLite upgrade, check, downgrade to d8479c02aa13, upgrade and recheck succeeded. Development PostgreSQL upgraded and Alembic found no drift. |
| Workflow configuration | [x] SUCCESS for syntax | Three YAML files parsed. PR validation uses a debug APK without release secrets. Play and GitHub builds use the configured backend. The ingestion worker dry run listed four priority districts. |
| Hosted workflows, signed releases and production ingestion | [ ] PENDING | Require a GitHub run and repository secrets. The ingestion schedule is disabled. |
| Crop and soil provenance | [x] SUCCESS for probes | Official EARAS data imported twice. The second run inserted zero and recognized 3,048 duplicates. ISRIC WCS returned all five properties at the sample point. The point query now runs first and WCS covers missing fields. |
| Current district market evidence | [x] SUCCESS for three districts | Palakkad, Ernakulam and Coimbatore returned current eligible commodities. Thrissur had none. No adjacent district substitution. |
| Android debug build and emulator | [x] SUCCESS | GitHub flavor built in 62.3 seconds. Installed with data preserved on emulator-5554. Android reported a cold start of 4,711 ms. UI inspection found the dashboard and income labels. The startup log sample contained no fatal exception or overflow matches. |
| On-device operation | [ ] PENDING | Physical device GPS, permissions, OTP, offline recovery, low-memory playback, app updates and export still need a walkthrough. |
| Marketplace and other services | [ ] PENDING | Online payment, order fulfilment, reviews, chat, directories, voice providers and disease diagnosis have no end-to-end sign-off. See [feature inventory](FUNCTIONAL_COMPLETENESS_AUDIT.md). |
| Income advice | [ ] BLOCKED | The Palakkad reference point lacked an official current local fuel quote. There were no district cultivation costs, registered price models or verified field outcomes in this database. |

### Test contract changes

The original run had 22 failures. The financial test database now supplies eligible test quotes, dated observations and vehicle inputs for scenarios requiring freight. A separate negative test demonstrates synthetic records remain excluded. The location tests check district isolation and read soil and geography from the response context when a plan is withheld. The old budget scenario expected positive recommendations without validated forecasts. It now verifies withholding with and without a budget. Positive auto-recommendation ranking with real verified forecasts remains unverified. The suite does not establish field accuracy.

## Historical accuracy chart

Palakkad, annual district productivity from [Kerala DES EARAS dataset 28](https://www.ecostat.kerala.gov.in/dataset/28). For each year starting in 2014-15 through 2023-24 with an accepted observation in both that year and the immediately preceding year, use the preceding year's yield as the prediction. Average absolute differences in tonnes per hectare. Lower is better. This is a retrospective baseline from one edition. Publication timing, district aggregates and missing years prevent interpreting it as a live farm forecast.

| Crop | Year pairs | Mean absolute error (t/ha) | Latest accepted year |
|---|---:|---:|---|
| Paddy | 5 | 0.143 | 2022-23 |
| Ginger | 9 | 0.473 | 2022-23 |
| Banana | 9 | 1.229 | 2023-24 |
| Tapioca | 8 | 6.242 | 2023-24 |

Recommendation precision, recall, field yield error and future price error remain unmeasured. Evaluate against predictions recorded before independent harvest or price observations.

## Source and operating notes

- Run `python -m scripts.import_earas` from backend for a preview. Add `--apply` to import. The 18 August 2025 edition was dated by its DES catalogue update. Of 21,560 rows, 17,631 fell outside the four selected metric crops, 645 lacked valid values, 217 had inconsistent productivity and 19 had ambiguous keys. Annual observations are historical. Palakkad paddy in 2023-24 failed reconciliation.
- [District cropping intensity](https://www.ecostat.kerala.gov.in/dataset/80) is a historical gross/net area ratio. It cannot determine a particular crop's cycles. The bundled 2023-24 snapshot includes the source URL and export hash.
- Agmarknet refresh added 276 records. The database now contains 480 valid and three flagged records. Open-Meteo added eight weather records. Current market coverage can change during the day and the provider page may be incomplete.
- Soil data: ISRIC — World Soil Information, SoilGrids v2.0 (CC BY 4.0). [ISRIC access documentation](https://docs.isric.org/globaldata/soilgrids/). WCS pixels are spatial estimates at 250 m. Total nitrogen stays in cg/kg. Neither the grid nor the first taluk is a farm laboratory result.
- India-WRIS and CGWB connections failed certificate validation, the Minor Irrigation Census connection failed and KSDI timed out. Dated May readings require a station identifier and source. Block sustainability, irrigation source and plot supply remain separate. No assumed farm water volume was entered.
- [Cost sources and limitations](KERALA_COST_INPUT_SOURCES.md) and [draft permission requests](KERALA_DATA_ACCESS_REQUESTS.md).
- Keep one API and PostgreSQL for now. Run the ingestion worker independently with the API scheduler disabled. Yield prediction currently fits models during requests. Move training and validation to the worker before scaling inference. Publish model version, region, evaluation dates, units and errors together. Measure latency and memory before choosing dedicated inference hosting.
