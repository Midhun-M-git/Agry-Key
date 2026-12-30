# Agry-Key field checks

Download [field-check.html](./field-check.html) and open it in a browser. The facilitator operates this page offline. Farmers use Agry-Key as usual. No login, new server or paid API is required. The page keeps work in memory until someone downloads a JSON file. Reloading discards unfinished work.

## Before a session

Arrange a local facilitator fluent in the farmer's own dialect. Invite farmers who use speech or pictures instead of reading, including people unfamiliar with smartphones. Avoid selecting only experienced users. Describe who will see the records and agree on a deletion date. Speak the following in the participant's own language, adapting it for each activity.

> We are testing the app. You can stop, skip any task or ask us to remove your records. We will keep coded task results. We will only check sales and costs if you agree separately. We won't record your voice. Your decision won't affect any services. May we proceed?

Record agreement only after a clear yes. Stop and clear if consent changes. Store downloads on a protected device, keep the code register separate and remove the relevant files and register entries on withdrawal. Keep records out of Git and cloud sync. Area, language group and earnings may identify someone in a small village. Do not release small-group data.

## Three rounds

Use the same random participant code and app build for quiet, ordinary farm noise and offline rounds. Rotate the order across participants. Prepare a test plot with dated facts, open it once, and check the phone's speech and read-aloud languages. For offline testing, enable airplane mode and disable Wi-Fi. Use safe ordinary background noise away from working equipment. Keep a record of unavailable language packs. Include failed attempts.

Read one prompt at a time. Avoid pointing, demonstrating controls or requiring written answers. Start timing after the prompt. Stop when the farmer explains the result or gives up. Score the result using what the farmer understood.

- For the crop task, the farmer identifies the plot-specific crop or next action and a real limitation. Recognizing insufficient evidence is valid when the plot lacks a reliable estimate.
- For the two fictional offers, the second buyer leaves ₹9,400, or ₹400 more. A wrong recommendation or misunderstood loss is unsafe.
- For the price task, the farmer distinguishes a dated reference from a verified quote for today. Verify crop, market, unit and date independently.

Record every speech attempt including misses. Only count a correct intent with correct amounts and units as understood. A picture-only success has zero speech attempts. Record any help as assisted, and any decision that would have caused harm as unsafe. Save one file per round. Never act on the exercise. Review unsafe decisions before wider rollout. Repeating the same tasks can produce practice effects. Test new versions with new participants too.

## Earnings check

1. Before harvest, obtain separate oral consent. Register one random code per plot, crop and season with a dated independent custodian. Include failures and losses. Record plot boundaries, area in acres, crop ID, cost basis and season in a protected register. In the crop's **Details**, use **Copy estimate for a harvest check**. The control requires a current eligible forecast with area and cost basis. Paste it into **Save a pre-harvest estimate** on the same device. Save the file that day and clear the clipboard. Keep the original with the custodian. A copied timestamp alone cannot prove when a record was made.
2. After final settlement, an independent reviewer checks the register and evidence before seeing the forecast amount. Match the whole plot and season. Reconcile all gross sales, actual input and labour costs, transport and buyer deductions to receipts, ledgers and independent buyer confirmations. Use the same scope as the estimate. A2 includes paid-out costs, A2+FL adds family labour and C2 also includes imputed fixed costs. Use accounted values only where independently supported. Enter transport and selling costs once under selling. Never subtract them again from an already net receipt. Zero sales require evidence of loss. If output is still unsold, home-consumed or unaccounted for, leave the season unmatched and document why.
3. Use **Independent harvest review** with the original plot-season code, a different reviewer code and a unique evidence packet code. Store documents outside this tool. Confirm independence, scope and records only if actually checked. No one should make a trade or commitment solely for this study.

## Review the results

Place only the exported JSON files in a private folder. From the repository root with Python 3.10 or later run

```sh
python backend/scripts/field_check.py "/path/to/private-folder"
```

The report separates speech attempts from unassisted task completion by app version, language, dialect group and condition. A missing speech denominator gives null. Earnings are gross sales minus production and selling costs for the same plot-season. Positive signed error means forecasts were high. Inspect exclusions, missed losses and absolute error alongside average net income. Resolve duplicate files against the originals. Never keep only the favourable attempt.

The script checks internal consistency. It cannot establish reviewer independence, authenticate receipts, detect every repeat enrolment or prove that the app caused an income change. These records are outside the training pipeline. No observations are automatically uploaded, treated as verified yield data or used for federated updates.

## Design references

The [World Bank LSMS agriculture programme](https://www.worldbank.org/en/programs/lsms/priority-themes/survey-methods/agriculture) informs plot-level measurement. [Microsoft Research on mobile interfaces for novice and low-literacy users](https://www.microsoft.com/en-us/research/publication/designing-mobile-interfaces-for-novice-and-low-literacy-users/) motivates testing oral and picture-based tasks. [IndicVoices](https://arxiv.org/abs/2403.01926) motivates testing spontaneous regional speech. Android's [recognizer](https://developer.android.com/reference/android/speech/SpeechRecognizer) depends on the installed service. The app requests on-device listening in offline mode and skips advisory and price API calls in those replies. System speech availability and network use depend on the phone. Use airplane mode to establish actual disconnected performance. The [official daily market dataset](https://data.gov.in/resource/variety-wise-daily-market-prices-data-commodity) can have reporting gaps.
