# Android emulator evaluation

## App-wide pass on 22 December 2026

An isolated Flutter entry point rendered all 65 registered paths with Malayalam localization on emulator-5554. It loaded route builders without the sign-in redirect, used an offline loopback URL and sent no account requests to production. Each route reached the expected path with no reported Flutter error during the sweep. The pass included farmer, buyer, community, maps, advice, weather, product, order and payment screens. It cannot establish that a transaction succeeds. Some screens require arguments, a saved farm or a signed-in user to show their full contents.

The public-service check used a separate package with Palakkad coordinates. The workstation received HTTP 503 from place search, an unavailable weather response, an empty schemes list and an empty marketplace product list. The liveness, community, Malayalam translation, district alert, fuel and banana price history endpoints responded successfully. An empty list alone does not establish an outage.

On Android the alternate search returned four Indian settlements for Palakkad. Confirm the selected place and map the farm boundary separately. A town coordinate cannot establish a field measurement. The weather screen rendered a seven-day forecast and the 20:00 observation. The schemes screen offered spoken guidance and the official myScheme search. No eligibility claim was made. The temporary route and public-service packages were removed after testing.

The session tests cover transient errors, an expired login, a successful token refresh, and a single retry for temporary gateway errors on reads. The gateway retry skips writes and responses carrying Retry-After. Test the signed-in journey separately with staging accounts, including a network interruption during a save and a return to the same farm after reconnection.

## Palakkad guest prices follow-up, 22 December 2026

The offline test below exposed the failure screen. The follow-up build of the same isolated package uses the release API at https://agry-key.onrender.com. One workstation request timed out after 80 seconds. Another returned 511 observations in 25.7 seconds, exceeding the former 10-second app timeout. The newest observations were dated 21 December. The emulator displayed dated reference quotes for Kollengode and Pattambi, then displayed the saved-price warning and records during pull-to-refresh.

The prices request allows up to 100 seconds. This accommodates slow starts but service latency still matters. Check that a refresh keeps the prior district's records out of view when switching districts. A successful district fetch saves validated observations for that state and district. The display fallback filters by crop, excludes observations older than seven days and always clears live status. With no connection and no local history a first-time user still needs a connection to see verified prices.

## First visit with Malayalam speech, 22 December 2026

Tested the separate `com.example.agrikey.firstqa` package on emulator-5554. No personal number, OTP or production account was used. The test build targets loopback with no price server. Android logged a Malayalam synthesis request and selected its embedded Malayalam voice. That verifies the request only. A listener still needs to judge pronunciation, pace and intelligibility.

| Journey | Observation |
|---|---|
| Open the app and select Malayalam, farmer and continue | The language changed, the tractor card selected the farmer role and login opened. Each step now has spoken guidance. |
| Deny microphone access | Android returned to login. The original fallback asked the farmer to type. The revised message points to the compass for guest prices. |
| Open guest prices, browse right and confirm with the check mark | Palakkad appeared without typing. The offline screen showed retry and no invented quote. Previewing districts does not change the saved farm. |
| Ask about stopping pests or selling at current prices | Parser tests keep these questions on the advice path. They do not establish that an online answer is correct. |

For field acceptance, give a new user the phone without explaining the controls. Ask them to find their district, hear a price or explain why it is missing, switch districts and ask about a crop. Record where they need help. Repeat with microphone access denied, screen reader enabled and mobile data off. Check real speech in local dialects with background noise. Use a test account for SMS and never record a person's number or code.

21 December 2026 · baseline a934811 · qa/farmer-emulator

The original installed app reported version code 200. A separate debug package used the merged source on emulator-5554 at 1080 × 2400. The QA package points to loopback, with no production account. No real OTP, payment, order, post, farm update or personal records were used.

## What was exercised

- Manual checks used the Android UI for language choice, role selection, mobile-number validation and guest prices. The initial Malayalam flow rejected empty input correctly. Guest prices initially had no district control, so no query was possible without a farm.
- After the change the English guest flow offered 14 Kerala districts. Selecting Palakkad with no server displayed Retry. A single-use local server then verified both district and state parameters. Retry displayed a dated synthetic row as REFERENCE even when its stale record carried an erroneous live flag. The temporary port mapping was removed.
- A temporary debug harness mounted screen builders directly with no real login. It visited each non-root route in English at normal size and Malayalam at 170% text size. The initial pass detected layout issues on role selection, OTP, farmer onboarding, Settings and theme selection. The repeat recorded 128 matching route destinations with no reported Flutter exceptions. Further language, speech lifecycle and price-label edits were covered by the subsequent Flutter suite. The final emulator install uses the normal app entry point.
- The final Flutter suite passed 260 tests. The eight entry-flow tests include 320 × 568 layouts at 200% text, manual language choice, district selection without changing farm state and stale price handling. Flutter analysis with repository CI flags reported 36 informational findings, no warnings or errors.

## Scope of the screen sweep

A route match is a screen-rendering check. Some screens opened without their usual arguments or account data. It does not certify the content, translations, nested actions, roles, server behavior or end-to-end workflows. The root alias displays the language screen.

/add-product, /ai-assistant, /alerts, /all-services, /blockchain-verify, /browse-products, /buyer, /buyer-ai-assistant, /buyer-dashboard, /buyer-details, /buyer-orders, /buyer-profile, /chat, /chat-farmer, /community, /create-listing, /create-post, /crop-advisory, /crop-calendar, /crop-details, /dashboard, /disease-detection, /edit-profile, /equipment, /experts, /farm-mapping, /farmer-advisory, /farmer-onboarding, /farmer-orders, /farmer-products, /farmer-profile, /farmer-upload, /find-farmers, /government-schemes, /invoice, /language, /location-setup, /login, /market, /marketplace, /my-orders, /notifications, /order-management, /order-success, /order-tracking, /otp, /payment, /place-order, /plot-auto-analysis, /post-details, /product-details, /profile, /profile-setup, /profit-intelligence, /ratings-reviews, /register, /request-quote, /role-selection, /schemes, /settings, /soil-health, /theme-selection, /track-order, /weather

## Market refresh and recovery on emulator-5554

The English guest flow selected Palakkad and received four synthetic quotes from a temporary loopback server. The screen showed Nendran Grade A dated 21 December as LIVE and Grade B dated 20 December as REFERENCE. It omitted the future-dated Grade C and rejected Grade D. Both displayed rows included the test source, market, date and unit.

Disconnecting the port mapping and pulling to refresh cleared both quotes and displayed Retry. Reconnecting and tapping Retry restored the two eligible quotes for Palakkad. The port mapping was removed and the QA app returned to login. This checks app behavior against controlled data. It does not measure provider uptime, real market prices or farm profitability.

## Connected local backend evaluation

The Android QA package used a local FastAPI process, disposable SQLite database, mock OTP provider and synthetic market rows. The English farmer flow ran through the following steps on emulator-5554. No production account or SMS delivery was used.

| Journey | Observed result |
|---|---|
| Guest market | Palakkad showed two grades with different dates and freshness labels. Switching to Thrissur showed only the Thrissur row. |
| Authentication | OTP request and verification returned HTTP 200. The location screen offered English and Malayalam. Logout returned to login. |
| Location | Language detection returned 404 and reverse geocoding returned 503. A location fallback let the farmer continue. Provider reliability remains unverified. |
| Map and analysis | Four corners gave 4.077 acres in the local preview and 4.051 acres after server measurement. Plot analysis showed missing soil, water and climate evidence. A subsequent change labels the local preview as estimated. |
| Crop planning | The recommendation endpoint returned 200. Paddy, Banana and Groundnut appeared as seasonal possibilities. Incomplete evidence withheld financial comparisons. Recording Banana returned 200 and left Paddy and Groundnut as alternatives. Paddy details included the planting window, checks and source. |
| Market trip | Missing vehicle and driver inputs blocked calculation. With example mileage and driver charge, the total included fuel and driver cost. The screen disclosed excluded loading and tolls. A subsequent change clears field errors on correction. |

The trip and weather screens displayed provider labels and values. This exercise did not independently validate those observations or the route. Seasonal advice and investment returns still need expert and field evaluation. The original mixed-card regression and its limits are documented in RESEARCH_PROTOCOL.md.

The final local suites passed 570 backend tests and 266 Flutter tests. Four backend tests skipped, three for PostgreSQL and one for chronological field data. The SQLite upgrade, single Alembic head and schema comparison passed. No schema migration was added. Tests cover English and Malayalam voice responses to changed assumptions using fixed financial scenarios. Audio recognition, financial outcomes and a full signed-in Malayalam journey remain unverified. The connected walkthrough preceded the final voice, map notice and form validation edits. Those edits received automated coverage.

## Remaining checks before wider release

1. Use a dedicated staging tenant for OTP delivery, farmer and buyer account recovery, plot sync, soil upload, crop plans, chat, orders, refunds and payment sandbox reconciliation. Verify account isolation and reconnect after interrupted saves.
2. Test camera, microphone, Malayalam speech, permission refusal and GPS walking measurements on physical phones. Include older low-memory Android devices and slow connections. Measure startup and frame timing in profile mode before making performance claims.
3. Settings now opens the theme picker and the root app uses the selected theme. A widget test checks the saved preference and return to Settings. Check contrast on screens with custom colors. Review translations with local speakers and test whether farmers can distinguish calendar-only suggestions from supported financial estimates.
4. Compare task completion, comprehension, crashes and time to the first useful answer with the prior release. A market ranking cannot be inferred from automated tests.
