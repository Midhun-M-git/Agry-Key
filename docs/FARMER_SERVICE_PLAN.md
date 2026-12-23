# Agry-Key farmer service plan

## Purpose

Design for farmers who cannot read, write or type. Start with the saved field and available data. Speak the result in the farmer’s language, offer a large replay button, and explain the next action aloud. Keep a tap option when the microphone is unavailable. Respect mute. A farmer should be able to hear the crop choices and check the soil without completing a form. Test each journey with farmers who rely on speech, including people using a shared phone.

Help a farmer in Palakkad make the next decision for a particular plot, understand what evidence supports it and know what to check when the answer is uncertain. Start with three tasks. Use English and Malayalam with the same facts in speech and text.

| Farmer question | Service promise | Test for success |
|---|---|---|
| What can I plant this season? | Show the confirmed plot, water and soil gaps, regional planting windows and a separate financial comparison. | A farmer can identify the current crop, a possible alternative and whether its return has evidence. No estimates for a blocked crop. |
| What needs attention today? | Show the dated local condition, what is affected and one locally reviewed action. Offer text and manual location when permissions are declined. | Farmers recognize an expired warning and can find a useful next step without enabling voice. |
| Is this buyer offer worth taking? | Show dated market observations in comparable units alongside the farmer's own offer. Explain transport, deductions and missing expenses. | Farmers can distinguish mandi prices from a guaranteed selling price and check the arithmetic. |

These are pilot objectives. Complete buyer-offer comparison and reviewed daily actions still need validation and implementation where absent.

## Operator checks

From the backend directory, against an approved migrated test database, run:

    python -m app.cli ingestion-status
    python -m app.cli market-coverage --district Palakkad

The second command is read-only. It checks the catalog display and canonical market names against eligible Kerala crop observations, scoped to the named district. It does not call providers or read farmer records.

The scheduled worker reports `daily_crop_coverage` inside `freshness_and_drift`. Read `date_ist` before interpreting the counts. A delayed run can finish after midnight. Each priority district gets a count of distinct crop commodity names with eligible live observations for that Indian calendar day. Several markets, varieties or grades of one commodity count once. The district names follow the scheduler configuration and should be unique across the selected states.

A zero means no qualifying quote yet. Check the observation dates, reporting hours and provider errors before investigating an outage. The rolling freshness alert remains separate. A successful run can still have zero same-day coverage. Never use a successful job status as evidence for a farmer's selling price or expected profit.

- OBSERVED_TODAY means an accepted observation dated today in India. It does not imply that a quote is live, representative of every variety, or available at the farm gate.
- OLDER_ONLY means show the date and age, then check the source calendar, ingestion checkpoint and latest accepted record. Account for holidays and non-trading days.
- NO_MATCH means check district spelling, commodity mappings, source coverage and rejected records. Never silently borrow from another district.
- Inspect financial gate results separately. A recent price cannot validate yield, costs or a harvest forecast. Do not optimize for the number of positive recommendations.

## Kerala coverage check on 22 December 2026

The [Kerala DES EARAS export](https://www.ecostat.kerala.gov.in/dataset/28) dated 18 August 2025 supplied 12,388 reconciled annual records across 20 crops and 14 districts in a disposable SQLite run. The district history query returned 276 district and crop pairs. The latest year varies by crop. Keep plantain separate from banana and exclude counts of nuts from tonne-based comparisons. Run `python -m scripts.import_earas` from backend to preview the current edition. The existing scheduled production job imports eligible records when EARAS is enabled and no local production CSV takes priority.

The [Kerala DES Cost A export](https://www.ecostat.kerala.gov.in/dataset/66) supplies the 2022–23 state reference in `backend/app/data/kerala_historical_cost_a.json`. The snapshot contains all 18 crop names for that year, with seasonal rows kept separate. The file records the original CSV hash. When updating, review the year, units, crop names and seasons together with the spoken wording and tests. The app rounds the per-hectare amount converted to one acre to the nearest hundred rupees. For several seasons the speaker gives the low and high amounts. Keep this optional history separate from plot budgets and current cost inputs.

The [scheduled run](https://github.com/Midhun-M-git/Agry-Key/actions/runs/50912033878) skipped historical market and cultivation cost CSV imports. Its district soil cache missed Thrissur and Ernakulam. Check exact plot coordinates independently. A missing district sample says nothing about every farm in the district.

## Give the farmer a useful first choice

When a verified financial comparison is unavailable, the dashboard can still put a seasonal option first. It uses the Kerala catalog for paddy, banana, groundnut, tapioca and ginger. Exclude the planted crop, blocked locations, unsuitable planting months, failed crop checks, budget conflicts and known irrigation mismatches. Check plot area and available soil and temperature limits. A missing pH calls for a soil check before planting. It never counts as a positive soil match.

Among remaining options, prefer a documented soil texture match, then an optimal pH match, then seven forecast days within the crop temperature range. Use a shorter typical time to harvest to break remaining ties. This is a field suitability screen. It cannot establish which crop will earn the most. Keep the water and drainage conditions audible in the first answer. The grower can ask for the next crop without typing.

Saved suggestions require an unexpired plot snapshot under 24 hours old, a matching check date, a matching planting month or the explicit year-round banana window and a recent temperature reading. Never borrow another field's measurements. Verify the Flutter profile subset against the backend catalog whenever regional limits or typical durations change.

## When soil data is missing

For a saved plot, the dashboard checks available soil data automatically. If information is missing, the voice companion explains the gap. Tap the speaker to hear it again. Tap the microphone and say “check my soil” or “മണ്ണ് പരിശോധിക്കൂ”, or tap the circular arrow to check again. Farmers can continue listening to seasonal crop ideas without entering measurements.

If the farmer wants a helper to record an existing lab report, open soil details and expand the optional report section. Confirm the plot with the farmer. Copy the lab name, date and pH from the report. Enter organic carbon and clay only when the report gives percentages. Leave missing measurements blank. Return to the dashboard to refresh advice.

The comparison uses a plot-specific lab report dated within the past 365 days. The lab values are farmer-entered and kept separate from spatial estimates. A report for another plot must never replace the selected plot’s measurements. If the soil map has no value for this location, do not substitute a neighbouring pixel.

Two public reference points in the Palakkad area illustrated this difference in a local provider check. One lacked pH, clay and organic carbon. The other supplied all seven agronomic inputs and admitted three crops to screening. These checks used no farmer records and do not establish crop profitability. A test with a synthetic lab report filled only the three soil gaps. Weather, price, yield and costs still require their own evidence.

The API stores optional clay percentage in migration `c9b0d1e2f3a4`. Upgrade the backend schema before serving requests with the new code. Existing reports retain a null clay value.

## Weather information farmers can check

Use the day at the farm for forecast labels. Show the time of the weather reading and keep rain chance separate from the expected amount. A missing value must never become zero rain. The app accepts readings up to three hours old and allows 15 minutes of clock difference into the future. These limits are engineering choices. They do not tell us how accurate a forecast is.

Keep the issue time, forecast day, lead time, provider and area for each forecast before the outcome is known. Use an approved source of independent local observations to check the forecasts. Match the time period and rainfall definition before scoring. Count missing observations separately.

Compare temperature errors in degrees Celsius and rainfall errors in millimetres by district, season and lead time. For rain probabilities, compare predicted chances with observed frequencies for the same event and period. Track missed heavy rain and false warnings separately. Publish sample counts and compare against a simple local baseline before claiming an accuracy improvement. Never extrapolate a week of weather into a whole crop season.

## How to check a projected profit advantage

For the same plot and planting request, compare the original crop with alternatives that pass the evidence and budget checks. Show a difference only when both have the same known typical cycle length, forecast target date and cost basis. A missing difference means no comparison was made. Zero means the estimates matched to the displayed precision. Keep each supported estimate available even when the difference is missing.

In English and Malayalam, ask a farmer to identify the cultivation investment, time to harvest and what could happen in a weaker season. Include a case with a positive expected return and a possible loss. Check whether the farmer understands that losses could exceed the scenario shown. Record misunderstandings before changing the ranking.

With consent, save the forecast as issued before planting. At harvest, compare it with actual sales less recorded costs on the same plot and basis. Report median absolute error in rupees per acre, the fraction of projected gains that became losses, and the share with missing follow-up. Group by crop, season and district. A single harvest cannot establish what another crop would have earned on that plot.

## Release evidence to collect

1. Choose a small expert-reviewed list of crops and markets before measuring coverage. Record the fraction with eligible dated evidence by district and trading day. Keep the missing cases in the denominator.
2. Replay identical workloads in isolated PostgreSQL staging before and after changes. Use 1, 10, 50 and 100 simultaneous clients, separating cold starts, warm reads and provider timeouts. Measure p50 and p95 latency, errors, memory, database pool waits and rejected or stale data. Suggested initial targets for warm market reads are p95 below one second and fewer than 1% server errors. These are targets without measured production results.
3. Test dropped connections, delayed responses, interrupted saves, access denial and account changes. Require zero cross-account disclosures, misleading live labels or duplicate orders in the regression cases.
4. Use the consent and review process in RESEARCH_PROTOCOL.md. Compare unaided completion, correct interpretation and time to the first useful answer against the previous release. Report language and connectivity differences. Do not infer impact from downloads or test counts.
5. Fix the most frequent verified failure before expanding coverage. Use aggregate counts without phone numbers, exact coordinates or raw conversations. Keep operational monitoring separate from voluntary research.
