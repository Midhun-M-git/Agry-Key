# Federated learning for farm sales

In Home, choose a confirmed plot in the farm district. Below Record harvest, open **Learn with nearby farms**. Participation starts off. The speaker reads the sharing notice. Tap **I agree to share model updates** on the phone that will contribute. To stop, open the same panel and tap **Stop sharing**.

Record today's actual outcome after costs for the planted crop there. Record extra sales under **Why and other options** on the income card. Tap a selected result again to undo it that day. The phone starts training on the next Indian calendar day. Use **Sync now** for a manual attempt. Automatic attempts run on dashboard sync, network recovery or app resume under the existing Android battery and network checks. Successful automatic checks are spaced six hours apart within the day.

## What the model does

The phone trains separate models for paddy, banana, ginger, groundnut, tapioca, banana leaves, stems, straw and rice–fish sales. Each predicts a seasonal signal from self-reported gains versus losses or missing buyers. The model never estimates an amount in rupees. Repeated participation, selection bias and noisy responses mean these are prompts to check a buyer, not evidence of actual earnings.

The app uses both available district signals to break ties between extra income ideas after field constraints and local feedback. It compares crop signals at estimated harvest time only after the financial, risk and crowding checks tie and all candidates have coverage. A weak signal prompts a second buyer check. Neither an absent model nor a low signal can veto a feasible crop. Existing price, yield and water checks are independent.

## Training and privacy

- Consent, cache and examples are scoped to the account, farm profile and district on this phone. The phone trains on up to 64 recent post-consent outcomes per product from the past 365 days. It excludes today's editable entries. A gain label is flipped with probability 0.2, once per stored example, and reused on retries. The original choice stays local to this feature.
- Each product has three logistic regression weights for an intercept and annual sine and cosine features. Three local full-batch gradient steps use a learning rate of 0.2 and L2 penalty of 0.05. The phone clips the update vector to length 0.35. These parameters are engineering defaults and need field validation.
- Authenticated GET and POST use /api/v1/learning/federated and protocol sales-v1. A POST carries the profile ID, pool, consent, product identifiers, base versions and weight changes. The server derives the district from the authenticated profile. PostgreSQL serializes concurrent writes per pool. The existing OnlineModel table holds the published model, running sum and participating profile IDs. There is no new database migration or paid service.
- Every 20 distinct confirmed farm profiles for a product complete one equal-farm [FedAvg](https://proceedings.mlr.press/v54/mcmahan17a.html) round. Each coefficient stays within ±2. Version conflicts trigger a fresh download and retraining. After publication, the next round opens the following Indian calendar day. Unfinished rounds expire logically after 30 days and published weights after 90 days. The next contribution persists the reset. A new round can reuse previous examples and farms.
- The server receives individual updates over authenticated transport. This is ordinary federated averaging. It does not provide cryptographic secure aggregation or a formal end-to-end differential privacy guarantee. Updates can disclose information, especially in small datasets. Never log request bodies. Stopping removes this phone's training copy and stops future submissions. It cannot undo updates already transmitted. Separately submitted harvest weights, local income history and voluntary planting percentages keep their existing behavior.

## Verification

Run python -m pytest -q tests/test_federated.py in backend and flutter test test/federated_sales_test.dart in Frontend. In local or staging tests, check that a nineteenth distinct participant cannot publish a model, a twentieth publishes once, duplicate submissions do not count twice, and a phone with an old version refreshes before training. Never insert synthetic results into live district models.
