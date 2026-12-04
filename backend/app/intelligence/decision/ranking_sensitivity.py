"""Weight Sensitivity & Rank Stability Analyzer for Milestone 3 MCDA Engine."""

from typing import Dict, List, Optional, Tuple

from app.intelligence.decision.ranking_models import (
    CRITERION_KEYS,
    MCDAWeightConfig,
    RankedCropRecommendation,
    SensitivityAnalysisReport,
    SensitivityScenarioResult,
)


def _score_under_weights(
    candidate: RankedCropRecommendation,
    weights: Dict[str, float],
) -> Tuple[Optional[float], float]:
    """Recomputes provisional MCDA score and observed weight coverage without redistributing missing weights."""
    obs_w = 0.0
    weighted_sum = 0.0
    for item in candidate.criterion_scores:
        if item.normalized_score is None:
            continue
        w = weights.get(item.criterion_id, 0.0)
        obs_w += w
        weighted_sum += round(w * item.normalized_score, 4)
    if obs_w <= 1e-9:
        return None, 0.0
    return round(weighted_sum / obs_w, 4), round(obs_w * 100.0, 2)


def build_sensitivity_scenarios(base: MCDAWeightConfig) -> List[Tuple[str, str, MCDAWeightConfig]]:
    """Builds baseline, priority scenarios, and +/-0.05 OAT perturbations (all renormalized to sum 1.0)."""
    base_d = base.as_dict()
    scenarios: List[Tuple[str, str, MCDAWeightConfig]] = [
        ("baseline", "Configured baseline provisional weights.", base),
        (
            "higher_risk_aversion",
            "Prioritizes production/price risk safety and agro-climatic stability over return.",
            MCDAWeightConfig.normalized_from(
                {
                    **base_d,
                    "production_and_price_risk": base_d["production_and_price_risk"] + 0.12,
                    "agro_climatic_suitability": base_d["agro_climatic_suitability"] + 0.05,
                    "expected_net_return": max(0.0, base_d["expected_net_return"] - 0.10),
                },
                weights_version="sensitivity-risk-averse",
            ),
        ),
        (
            "higher_return_priority",
            "Prioritizes expected net return and market opportunity.",
            MCDAWeightConfig.normalized_from(
                {
                    **base_d,
                    "expected_net_return": base_d["expected_net_return"] + 0.15,
                    "market_opportunity": base_d["market_opportunity"] + 0.05,
                    "agro_climatic_suitability": max(0.0, base_d["agro_climatic_suitability"] - 0.05),
                },
                weights_version="sensitivity-return-priority",
            ),
        ),
        (
            "water_conservation_priority",
            "Prioritizes water suitability and climate adaptation.",
            MCDAWeightConfig.normalized_from(
                {
                    **base_d,
                    "water_suitability": base_d["water_suitability"] + 0.15,
                    "agro_climatic_suitability": base_d["agro_climatic_suitability"] + 0.05,
                    "expected_net_return": max(0.0, base_d["expected_net_return"] - 0.05),
                },
                weights_version="sensitivity-water-conservation",
            ),
        ),
    ]

    # One-at-a-time +/- 0.05 perturbation across criteria
    for key in CRITERION_KEYS:
        up_raw = dict(base_d)
        up_raw[key] = up_raw[key] + 0.05
        scenarios.append((
            f"perturb_{key}_plus_5pct",
            f"One-at-a-time +5% weight perturbation on '{key}' (renormalized).",
            MCDAWeightConfig.normalized_from(up_raw, weights_version=f"perturb-plus-{key}"),
        ))
        if base_d[key] >= 0.05:
            dn_raw = dict(base_d)
            dn_raw[key] = max(0.0, dn_raw[key] - 0.05)
            scenarios.append((
                f"perturb_{key}_minus_5pct",
                f"One-at-a-time -5% weight perturbation on '{key}' (renormalized).",
                MCDAWeightConfig.normalized_from(dn_raw, weights_version=f"perturb-minus-{key}"),
            ))

    return scenarios


def analyze_rank_sensitivity(
    candidates: List[RankedCropRecommendation],
    base_weights: MCDAWeightConfig,
) -> SensitivityAnalysisReport:
    """Evaluates how candidate order shifts under priority shifts and weight perturbations."""
    if not candidates:
        return SensitivityAnalysisReport(
            baseline_top_crop_id=None,
            scenario_count=0,
            scenarios=[],
            top_ranked_crop_frequency={},
            top_rank_stability_ratio=None,
            rank_stability_label="NOT_APPLICABLE",
            score_variation_by_crop={},
            driver_criteria_for_rank_changes=[],
        )

    scenarios_spec = build_sensitivity_scenarios(base_weights)
    base_dict = base_weights.as_dict()
    scores_by_criterion: Dict[str, Dict[str, Optional[float]]] = {
        c.crop_id: {cs.criterion_id: cs.normalized_score for cs in c.criterion_scores}
        for c in candidates
    }
    meets_thresh = {c.crop_id: c.meets_evidence_threshold for c in candidates}
    agro_scores = {
        c.crop_id: next(
            (cs.normalized_score if cs.normalized_score is not None else -1.0 for cs in c.criterion_scores if cs.criterion_id == "agro_climatic_suitability"),
            -1.0,
        )
        for c in candidates
    }

    # Baseline ranking order matches ranking.py (threshold -> score -> coverage -> agro_score -> crop_id)
    baseline_rank_map = {c.crop_id: idx for idx, c in enumerate(candidates, start=1)}
    baseline_top = candidates[0].crop_id

    scenario_results: List[SensitivityScenarioResult] = []
    top_freq: Dict[str, int] = {}
    score_history: Dict[str, List[float]] = {c.crop_id: [] for c in candidates}
    rank_shift_drivers: Dict[str, float] = {k: 0.0 for k in CRITERION_KEYS}

    for sc_name, sc_desc, sc_cfg in scenarios_spec:
        w_dict = sc_cfg.as_dict()
        scored_rows: List[Tuple[bool, float, float, float, str]] = []
        sc_scores: Dict[str, Optional[float]] = {}
        for c in candidates:
            sc_val, sc_cov_pct = _score_under_weights(c, w_dict)
            sc_scores[c.crop_id] = sc_val
            if sc_val is not None:
                score_history[c.crop_id].append(sc_val)
            scored_rows.append((
                meets_thresh[c.crop_id],
                sc_val if sc_val is not None else -1.0,
                sc_cov_pct,
                agro_scores[c.crop_id],
                c.crop_id,
            ))

        scored_rows.sort(key=lambda row: (-int(row[0]), -row[1], -row[2], -row[3], row[4]))

        ranked_ids = [r[4] for r in scored_rows]
        top_id = ranked_ids[0] if ranked_ids else None
        if top_id is not None:
            top_freq[top_id] = top_freq.get(top_id, 0) + 1

        rank_changes: Dict[str, int] = {}
        for pos, cid in enumerate(ranked_ids, start=1):
            rank_changes[cid] = baseline_rank_map[cid] - pos  # positive = improved rank

        if top_id is not None and top_id != baseline_top:
            for k in CRITERION_KEYS:
                s_new = scores_by_criterion[top_id].get(k)
                s_old = scores_by_criterion[baseline_top].get(k)
                if s_new is not None and s_old is not None:
                    swing = (w_dict[k] - base_dict[k]) * (s_new - s_old)
                    if swing > 0:
                        rank_shift_drivers[k] += swing

        scenario_results.append(SensitivityScenarioResult(
            scenario_name=sc_name,
            description=sc_desc,
            weights=w_dict,
            ranked_crop_ids=ranked_ids,
            scores_by_crop=sc_scores,
            top_crop_id=top_id,
            rank_changes_from_baseline=rank_changes,
        ))

    total_sc = len(scenario_results)
    top_count = top_freq.get(baseline_top, 0)
    stability_ratio = round(top_count / total_sc, 4) if total_sc > 0 else None

    if stability_ratio is None or len(candidates) < 2:
        stability_label = "NOT_APPLICABLE" if len(candidates) < 2 else "HIGH"
    elif stability_ratio >= 0.85:
        stability_label = "HIGH"
    elif stability_ratio >= 0.60:
        stability_label = "MODERATE"
    else:
        stability_label = "LOW"

    score_variation: Dict[str, Dict[str, float]] = {}
    for cid, vals in score_history.items():
        if vals:
            mn, mx = min(vals), max(vals)
            score_variation[cid] = {
                "min": round(mn, 2),
                "max": round(mx, 2),
                "range": round(mx - mn, 2),
            }

    drivers = [
        k for k, mag in sorted(rank_shift_drivers.items(), key=lambda x: x[1], reverse=True)
        if mag > 0
    ]

    return SensitivityAnalysisReport(
        baseline_top_crop_id=baseline_top,
        scenario_count=total_sc,
        scenarios=scenario_results,
        top_ranked_crop_frequency=top_freq,
        top_rank_stability_ratio=stability_ratio,
        rank_stability_label=stability_label,
        score_variation_by_crop=score_variation,
        driver_criteria_for_rank_changes=drivers,
    )
