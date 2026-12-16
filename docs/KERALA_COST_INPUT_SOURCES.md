# Kerala cost inputs

Reviewed 14 December 2026. Use dated amounts in the units charged to the farmer. A source directory alone supplies no price.

| Input | Evidence to collect | Limits |
|---|---|---|
| Fertilizer | [Department of Fertilizers](https://www.fert.nic.in/), mFMS product, grade, pack size and dated invoice | [Rabi 2026–27 NBS schedule](https://static.pib.gov.in/WriteReadData/specificdocs/documents/2026/nov/doc_10443_20261111_15284101.pdf#page=11) covers October through March. A nutrient subsidy cannot be entered as a retail price. |
| Electricity | [KSERC](https://kserc.kerala.gov.in/) applicable order and the connection's KSEB bill, metering period, kWh, fixed fees, duty and adjustments | [KSEB order 1360/2015](https://old.kseb.in/index.php?catid=2&id=2815&lang=en&m=0&option=com_jdownloads&task=download.send) distinguishes food crops, cash crop plantations and predominant use on mixed holdings. Confirm the current classification before calculating charges. |
| Labour | Farmer's agreed wage and days, Kerala Labour Department schedule for the relevant occupation | [Ministry of Rural Development notification](https://www.pib.gov.in/PressReleaseIframePage.aspx?PRID=2279660&lang=2&reg=48) reports ₹401/day in Kerala under VB–G RAM G from 1 July 2026. Earlier MGNREGA observations are historical. Scheme rates cannot stand in for negotiated farm wages. |
| Diesel | Same district and day, official PPAC or oil marketing company observation, litres used or documented vehicle efficiency and trips | A metro quote cannot establish the price at a different district. |
| Water | Canal assessment or KWA bill for the actual connection and billing period | Groundwater depth, command area and a water bill alone cannot establish farm supply in m³. |
| Land | Dated lease and area, separately identified opportunity cost when supplied | [Kerala DES cultivation study](https://ecostat.kerala.gov.in/data-subset/354) describes aggregate Cost A. Keep separate from category amounts and C2. |
| Interest | Actual loan statement, principal, accrual period and eligibility for KCC concessions | No universal effective interest rate. |
| Insurance | Applicable PMFBY notification, insured crop, season, area, sum insured and receipt | Use the farmer's paid premium. |

## Cost record dates

The cost CSV accepts ISO dates in `effective_from` and `effective_to`. Both ends are inclusive in India. A legacy `effective_date` supplies the start when omitted. A blank end is open ended, so providers must supply the expiry for time limited offers. Record the actual collection timestamp in `fetched_at`. Missing timestamps are flagged. Only valid, active observations are selected. Farmer amounts take priority. The record dates do not fetch tariffs or verify the applicability of a bill.

Import new observations with their source and period. Do not roll expired records forward. Missing costs stay missing and an incomplete A2 breakdown stays partial.

## Kerala agricultural operations, statutory reference only

The [Labour Commissionerate final notification](https://lc.kerala.gov.in/sites/default/files/inline-files/document%20-%202026-02-13T170155.697-2-15.pdf) is Gazette 4272, G.O.(P) No. 109/2025/LBR dated 17 December 2025, S.R.O. No. 1384/2025. Pages 1–2 make the publication date, 19 December 2025, the effective date. Page 6 identifies the signatory as Shanavas S., Special Secretary to Government. The portal supplies scanned Gazette pages marked digitally signed. The schedule was read directly from the scan. No embedded PDF signature was available for cryptographic validation.

SHA-256 `f651944a551d7ba8a78641a8884a90516dbbd438f8b974d5095ff545cbc2cfb4`

| Schedule on page 2 | Statutory floor |
|---|---:|
| I.1 Hard work including digging and loading | INR 830/day |
| I.2 Light work including weeding and planting | INR 710/day |
| II.1 Tractor/Triller ploughing | INR 170/hour |
| II.2 Mechanised Sawing (English schedule wording) | INR 160/hour |

Section I uses an eight-hour day and preserves those rates in areas with shorter working days. Read its local-rate exceptions and the general conditions preserving higher wages and benefits. This import covers sections I and II only. The statewide entries carry `OFFICIAL_STATUTORY_FLOOR` and never fill missing negotiated costs. A farmer can supply `category=labour`, `amount`, `unit=INR/day` and positive `person_days_per_acre` for conversion. Hourly rates stay hourly.
