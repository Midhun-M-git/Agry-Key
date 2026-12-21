# Crop comparison in Palakkad, Kerala

Protocol and scoped review, 19 December 2026. No participants, ethics clearance, field outcomes or local expert sign-off are assumed. The pilot is a proposed study population, not a geographic restriction on existing users.

## Question and hypotheses

Among adult farmers planning a crop in Palakkad district, does showing separate financial and seasonal sections with reasons for withholding estimates improve recognition of what the evidence supports, relative to the previous dashboard?

H1 is a higher proportion correctly identifying both the supported crop and the lack of financial evidence for a seasonal candidate in a mixed case. H2 is fewer unsupported profit claims in a case requiring abstention. H3 is better selection of an appropriate next check. Measure task time and abandonment as possible costs. No income endpoint.

## What previous work establishes

| Source and class | Method and relevant result |
|---|---|
| [Kisan Suvidha, Ministry of Agriculture, Web and App Services for Farmers](https://www.pib.gov.in/newsite/PrintRelease.aspx?lang=2&reg=48&relid=147763), official product description, 2016 | Lists weather, dealers, prices, crop protection and expert advice. Historical feature description only. |
| [AgriCentral](https://play.google.com/store/apps/details?id=com.globalagricentral&hl=en), developer product listing | Describes market comparison and crop support. No controlled comparison of understanding in the listing. |
| [Enhancing crop recommendation systems with explainable artificial intelligence: a study on agricultural decision-making](https://doi.org/10.1007/s00521-023-09391-2), peer-reviewed journal paper, Neural Computing and Applications 36 (2024) | XAI-CROP compares tree, ensemble and Bayesian methods. Reports predictive errors on its dataset. Those errors do not measure farmers’ comprehension. |
| [AgroXAI: Explainable AI-Driven Crop Recommendation System for Agriculture 4.0](https://doi.org/10.1109/BigData62323.2024.10825771), IEEE Big Data conference paper, 2024, pp. 7208–7217, [author manuscript](https://arxiv.org/abs/2412.16196) | Uses weather and soil, local and global explanations including SHAP and LIME, and counterfactual regional alternatives. Explaining multiple options has clear precedent. |
| [Meta-analysis of the impacts of digital information interventions on agricultural development](https://doi.org/10.1016/j.gfs.2025.100866), peer-reviewed synthesis, Global Food Security 45 (2025) | Pools evidence on inputs, yield and income. Reports positive average effects on fertilizer adoption, yield and income with limited geographic coverage. Cannot isolate this interface. |
| [The impact of digital agricultural extension service: Experimental evidence from rice farmers in India](https://precisiondev.org/wp-content/uploads/2025/02/Odisha_RCT_02052025.pdf), field evaluation, February 2025 manuscript | Randomized rollout among 13,675 Odisha rice farmers across five districts, surveys and remote sensing. Survey results include knowledge and adoption improvements and modest yield gains, varying with shocks. Journal status unverified for this version. |
| [FAO/IIASA GAEZ](https://www.fao.org/gaez/en/), global data framework | Models suitability and productivity using climate, soil and land inputs. A potential broad consistency check only. |

These sources leave a narrower question open about understanding financial abstention alongside seasonal options in bilingual Kerala workflows. This is a targeted review, with no systematic search or worldwide priority claim.

## Evidence and implementation audit

At baseline 6e026e1 the auto-recommend request carries plot, area, current crop and risk preference. The regional catalog and farm telemetry screen planting month, region, available pH and temperature. Missing context and evidence can stop the request before ranking. Feasibility checks water and other constraints. MCDA uses preference-dependent weights. The API separates seasonal ideas from primary-ranked alternatives and gives per-crop financial blockers. Budget can exclude a passing crop. A single supported result can therefore be legitimate.

The original mixed widget test failed to find Ginger alongside verified Banana. CropOptions skipped seasonal iteration whenever it had financial cards. Advisory invoked it only for empty alternatives. Dashboard also had a separate multiple-option path and treated a selected suggestion like an already planted crop. None establishes the cause for a particular farm. Reproduce with synthetic fixtures only.

Trace each catalog ID through telemetry.excluded or seasonal_candidates, then seasonal_crop_ideas and crop_financial_gate_results, then recommended_alternatives in risk order. Review blocking_evidence and explanation for water, costs, forecast, budget and coverage. Current-crop aliases are removed at presentation. No private candidate logs. Compare whole-plot INR per cycle, never annualize unlike periods. Distinguish observed wholesale prices, forecast target dates and privately entered assumptions. Reconcile category costs and extra selling costs, counting included transport once. Withhold uncertain intervals without validation.

- Existing server code has a configurable [data.gov.in mandi](https://www.data.gov.in/resource/current-daily-price-various-commodities-various-markets-mandi) client and historical CSV importer. The resource page returned a sandbox notice. Credentials, production operation, reuse terms, district, variety and date coverage remain unverified. Wholesale observations cannot guarantee farm-gate receipts or retail quotes.
- The [KAU extension index](https://extension.kau.in/documents) lists Crops 2016, Malayalam recommendations dated 2017 and a separate 2025 handbook. The [specified page](https://kau.in/document/11029) was inaccessible. A newer applicable crop edition could not be verified. Existing calendar mappings are provisional. Obtain current district agronomist review of every variety, season, irrigation regime, limit, cited table and translation before field deployment. GAEZ and KAU pages are references, with no new live connector.
- Freeze a dated pilot manifest for every input using SourceReferenceMetadata and ProvenanceObservation. Require publisher, source type, crop and variety, district and spatial basis, units and conversions, observation or forecast, collection date, validity window, freshness policy, validation and reviewer, edition, catalog, algorithm and model versions. Record unknown fields explicitly. A calendar check date is not a publication date. Missing critical evidence disqualifies a pilot financial case. The existing APIs do not populate all these fields.
- Verify offline cache isolation by account and plot, invalidation on planting changes, sign-out deletion and expiry on real devices. Test text-only use in airplane mode and with speech disabled. Review Malayalam with local speakers and large text with low-vision users.

## Technical evaluation before recruitment

Freeze synthetic boundary cases and independently sourced local cases. Two blinded local agronomists classify feasible, conditional or excluded with reasons. Adjudicate disagreements before unblinding. Report confusion matrix, macro F1, weighted kappa and unsafe inclusions by crop and season. Count supported cases over all cases, complete inputs over required inputs, and abstentions over cases requiring abstention. Audit every unsupported estimate and excluded ID. Require zero financial leakage in deterministic stale, partial, ambiguous and incompatible-unit fixtures.

Perturb measurement precision, dates, transport, missing categories, irrigation and farmer preference separately. Report top-choice changes, rank correlation on common eligible items, and entries or exits. For prediction use rolling harvest-origin splits, train on earlier seasons only and hold out entire panchayats and farms. Keep tuning separate from the final future geography holdout. Prevent leakage of revised prices, related plots and post-harvest information. Compare price and yield MAE and bias against seasonal naive baselines by horizon, variety and market. Check empirical interval coverage and width against nominal levels. Suppress forecasts lacking validated local support. If labels are absent, report unevaluable.

## Human evaluation after approval

Recruit adult cultivation decision-makers through multiple Palakkad panchayats, including tenant farmers, both language preferences, varied literacy and phone experience. Start with 12–20 consented usability interviews to refine tasks and estimate baseline rates. Exclude those interviews from confirmatory tests. Freeze scripts and preregister before randomization.

Randomize individuals 1:1 within language and site to the archived dashboard or the two sections, using identical evidence and counterbalanced case order. Include mixed, all-blocked, stale, offline and alias cases. Local expert-reviewed written advice provides a reference answer and a separate descriptive benchmark after the primary task. Ask participants to choose, explain which return can be estimated and why, and name a next step without prompts. Blind two scorers to arm. Score both parts correct on the first mixed task as the single primary binary endpoint. Count noncompletion as failure and report missingness sensitivity. Report risk differences and 95% intervals with site adjustment. Treat secondary outcomes and subgroups as exploratory.

Illustrative planning assumptions of 55% versus 70%, two-sided alpha 0.05 and 80% power give about 163 per arm by normal approximation for two independent proportions. Allow 15% loss for 192 per arm. Recalculate from pilot rates before registration and inflate by 1 + (mean cluster size − 1) × ICC if cluster assignment is needed. If infeasible, restrict conclusions to usability.

Obtain institutional ethics review and local permission first. Provide spoken and written consent in the preferred language, voluntary withdrawal without service consequences, and an accessible deletion channel. Separate recruitment contacts and pseudonymous scores, restrict encrypted access, agree retention and deletion dates before enrollment and suppress small cells. No location coordinates or audio by default. Require separate, revocable purpose-specific consent for outcomes or model training. No operational planting decisions during tasks. Literacy, facilitator effects, simulation, district scope, seasonality and selective evidence availability limit transfer.

Defer supplier stock and cheapest quotes, peer returns, credit facilitation and automated scheme alerts pending authorization and verified sources. Planting counts cannot measure profit.
