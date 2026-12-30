# Checking farm price references

The market view checks AGMARKNET for the chosen district and crop. The plot conversation can use a dated validated district quote from the previous seven days. A failed check still lets the farmer compare buyer offers after deductions.

## Sources

- [Kerala I&PRD release 364118, 1 December 2026](https://pressrelease.kerala.gov.in/samsthnathalalist/eyJpdiI6IjJBcG1CWDQwd1d0bUtkWWIvdGVudkE9PSIsInZhbHVlIjoiK011S1d1MjhqdGFhR1B1aWExUWcydz09IiwibWFjIjoiZGQxNjY2ZTZjN2JmYzQzMTllZGZjNjBiY2RhNWMxMTI2YzEyNzQyNjQxMTExODRmNjc1MjQzY2VhODU2MDJjMSIsInRhZyI6IiJ9) states ₹31/kg for paddy procurement in the 2026–27 season. The Kerala card shows the state total once. Check registration, acceptance and grade with [Supplyco](https://www.supplycopaddy.in/).
- [PIB's 2026–27 Kharif table](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2260618&lang=2&reg=48) and [the commodity definitions](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2269182&lang=2&reg=48) identify the national MSP for common paddy at ₹2,441/quintal and groundnut in shell at ₹7,517/quintal. The app divides by 100 for rupees/kg. Support prices are conditional. They do not establish buyer demand or farmer income.
- [Kerala DES farm wholesale series 69](https://www.ecostat.kerala.gov.in/dataset/69) reports monthly taluk observations with a publication lag. The [paddy](https://www.ecostat.kerala.gov.in/dataset/69?search=Paddy+Local+High+Yielding&page=1&sort_by=date&sort_order=desc) and [groundnut](https://www.ecostat.kerala.gov.in/dataset/69?search=Groundnut+With+Husk&page=1&sort_by=date&sort_order=desc) filters retrieve distinct commodity forms. The bundled observations were retrieved on 30 December 2026.

## Refresh and interpretation

The backend endpoint `/api/v1/market/farm-references?crop=paddy` also accepts `groundnut`. It reads the latest 50 rows for the requested item, skips the potentially incomplete final month when paginated, and keeps the newest qualifying month in each district. Coverage can vary. A monthly observation expires after 12 calendar months. The service caches successful reads for 12 hours and retries empty reads after 30 seconds. Inspect the source and check for unit errors before refreshing either bundled JSON file from the corresponding endpoint. The phone keeps newer monthly observations across offline sessions.

The support table in `Frontend/lib/services/farm_reference.dart` has a conservative review cutoff on 1 July 2027 IST. Recheck government notices and update the table and dates together before then. The cutoff is an app review date. Local procurement windows vary.

The dashboard and voice fallback distinguish support prices from buyer bids. Monthly rows and support prices never enter daily quotes, forecasts, crop rankings or profit estimates. [Fafchamps and Minten's randomized study](https://doi.org/10.1093/wber/lhr056) motivates retaining buyer comparisons and measuring actual sale outcomes before claiming an income benefit.
