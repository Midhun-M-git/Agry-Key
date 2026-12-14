# Agry-Key functional completeness audit

**Scope:** Flutter routes, visible features, and FastAPI capabilities in this checkout.
**Audit date:** 2026-12-13. A route existing in code does not count as an end-to-end working feature.

## Complete feature inventory

| Area | User-visible functions | Current evidence / status |
|---|---|---|
| Access and account | Language and role selection, sign-in, registration, OTP, token refresh, profile edit, settings, theme, logout | Local OTP works for development; production OTP depends on SMS credentials. Signup and persistence need a complete device walkthrough. |
| Location and farm setup | GPS language/location confirmation, address search, farmer profile, farm onboarding, plot map, GPS boundary walk, acreage calculation, plot save, automatic plot analysis | Boundary validation and save APIs exist. Map-to-analysis routing now requires real coordinates and area. The complete onboarding/save/next-screen journey still needs device verification. |
| Home and farm knowledge | Dashboard, weather, alerts, notifications, crop recommendations, crop calendar, income estimates, soil health, scheme discovery | Real APIs and local caches exist. Local historical yields/costs/soil coverage are incomplete; forecasts must show gaps when evidence is insufficient. Offline refresh and low-end-device performance need measurement. |
| Advice and voice | AI assistant, farmer advisory, voice navigation, speech input/output, teach-AI harvest outcomes | Backend/advisory paths exist. Provider credentials, dialect quality, fallback behavior, and harvest-outcome sync need field testing. Training must use real recorded outcomes only. |
| Market intelligence | Mandi prices, price history, forecasts, fuel price, distance and trip-cost estimate | Local cache contains dated mandi data; current network access to Agmarknet failed in the last check. Two trading dates are not enough for seasonal forecasting. Fuel, distance, driver charges, and forecast inputs need provider/source and formula review. |
| Marketplace and sales | Farmer listings, buyer search/details, seller contact, quote request, orders, COD, online payment, tracking, order PDF, reviews, product verification | Order creation now precedes payment in the affected marketplace paths. Quote requests open an SMS draft and are not persisted. COD has a backend path; checkout now states that payment is due on delivery instead of implying payment was collected. Online Razorpay remains disabled until the Flutter SDK and provider credentials are configured. Tracking no longer fabricates a confirmed order; receipt PDF saves and opens. Review scores are unavailable until a real review store exists. |
| Community and services | Community posts/comments/likes, farmer directory, chat, experts, equipment rentals, veterinary contacts | Farmer directory uses actual profiles/listings and exposes masked phone numbers without treating them as callable contacts. Unverified static farmers, reviews, experts, equipment, and vet fixtures were removed. Those directories are empty until real verified records are ingested. Community moderation/privacy and multi-user flows need verification. |
| Schemes and support | Government schemes, helplines, experts, service screens | Scheme links need source and eligibility checks. Expert/equipment pages currently have no verified registry; absent data is shown as unavailable rather than filled with examples. |
| Platform reliability | Update checking, offline queue/cache, localization, map persistence, video lifecycle, Android packaging | Update metadata now comes from actual GitHub release data and requires a real APK asset. Offline behavior, background video pausing, localization coverage, Android permissions, and release installation still need device checks. |

## Changes made in this audit pass

- Fixed the `/plot-auto-analysis` route so it reads and validates real map query values rather than passing zero coordinates and zero area.
- Fixed marketplace order entry so it creates a server order before entering payment, instead of treating a product ID as an order ID.
- Removed invented prices, seller identities, farmer contact numbers, ratings, quality certificates, logistics promises, and crop details from the affected product screens.
- Replaced the false “quote sent” dialog with an SMS draft addressed to the real seller number; the buyer must send it in their messaging app.
- Removed the synthetic order fallback from tracking and show a retry/unavailable state when the server has no order.
- Changed the generated PDF to an order receipt, removed the hardcoded tax exemption and fabricated ledger seal, and made the app save and open the actual returned PDF.
- Removed seeded farmer, review, expert, equipment, and veterinary records from service responses. Review counts now come from delivered orders; no rating is claimed because the app has no review store.
- Replaced the disease-detection route that opened blockchain verification with a clear unavailable state. No image diagnosis model or API exists in this codebase.
- Removed the release updater's guessed APK URL and fallback version; it accepts only an APK asset published by the actual release.
- Made the dashboard header fit narrow screens at large text sizes, and show the farmer's saved location while weather is unavailable.
- Exposed GPS boundary-walk status, point count, distance, and poor-accuracy warnings on the map.
- Stabilized visibility detection in the widget tests and made the session-expiry test assert the actual localized login screen.

## Evidence and blockers

- The previous local data snapshot had 207 valid Agmarknet rows across two trading dates, 4,412 weather observations, and no stored production/cultivation-cost/soil-survey rows, validated price models, forecasts, or farmer harvest outcomes. Recheck the database before making current data claims.
- Live Agmarknet connectivity failed during the prior development check. A cached dated price is not a live quote.
- Crop income and route-profit estimates cannot be called reliable until local cost/yield data and realistic transport/driver charge data are ingested and evaluated.
- No production-grade disease-image model, online payment SDK flow, or stored buyer review system is connected.
- The verified service directories are presently empty. Publishing a verified label requires an authoritative registry and provenance.
- Verification on 2026-12-13: the full Flutter suite passed (140 tests); responsive layouts passed at 320/360/412 px and text scales 1.0/1.3/2.0; focused Dart analysis reported no issues across modified screens; backend service tests passed (9 tests).
- Device-only paths still need a real Android walkthrough: SMS OTP delivery, GPS accuracy and permissions, map tile networking, offline queue recovery, video lifecycle, file export, and production payment.

## Phase 2 evidence checkpoints

- Phase 1 Table 4.4 lists automated coverage for 11 of 14 verification cases (78.6%). Table 5.2 leaves the measured functional pass rate and recommendation precision and recall blank.
- A read-only check on 2026-12-14 found 38 market trend rows on one trading date and zero forecast model versions in `backend/agry_key.db`. That snapshot does not contain the harvest learning tables. The deployed database was outside this check.
- The proposed Phase 2 contribution is plot-specific yield feedback for Palakkad. Farmers log harvests offline, the API applies each observation once, and the evaluation compares the prediction saved before each harvest with the actual yield. Report sample counts and absolute error in kg/acre against a simple baseline. Treat farmer submissions as self-reported and keep independently checked outcomes for evaluation.
- Weather and income cards play muted videos while visible. Android devices reporting low memory or at most 2 GiB of RAM prioritize the income video and show the matching weather frame while it plays. The dashboard orders verified alternatives by expected net income. Offline crop choices and manual calculations are separate from forecasts. The connected emulator reported about 3.8 GiB of RAM. Frame times, peak memory, crashes and offline recovery still need measurement on a physical 1 GB phone.

## Completion standard

A function is complete only after the screen action, authenticated API call, persisted result, failure/offline behavior, and user-visible result work in an automated test or a device walkthrough. Advice that affects farmer income needs sufficient verified local data and independent accuracy evaluation. Missing provider data or model validation must stay visible as a gap. Passing tests cover only the paths exercised; they do not prove every provider or field workflow works in production.
