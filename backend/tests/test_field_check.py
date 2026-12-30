from datetime import datetime, timezone
import pytest

from scripts.field_check import summarize


NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
CODE = {"code": "S00001", "consent": True}
BEFORE = dict(CODE, kind="before", observer="OBS001", enrolled=True, at="2026-02-01T05:00:00Z",
              forecast={"kind": "agry.forecast.v1", "crop": "paddy", "acres": 2, "basis": "A2",
                        "id": "2841be74-cc77-4c24-b6f9-73a918075d9d", "version": "test",
                        "net_paise": 40000, "cost_paise": 120000, "saved_utc": "2026-02-01T04:00:00Z"})
AFTER = dict(CODE, kind="after", reviewer="REV001", evidence="EVD001", independent=True, receipts=True,
             crop="paddy", acres=2, basis="A2", harvest="2026-07-24", at="2026-08-01T05:00:00Z",
             gross=140000, production=135000, selling=10000)


def test_independent_loss_and_duplicate_checks():
    report = summarize([BEFORE, AFTER], NOW)
    assert report["reviewed_plot_seasons"] == 1
    assert report["mean_absolute_error_inr"] == report["mean_forecast_minus_actual_inr"] == 450
    assert report["mean_actual_net_inr"] == -50
    assert report["predicted_nonloss_actual_loss"] == 1
    for files in ([BEFORE, AFTER, AFTER], [BEFORE, AFTER, dict(AFTER, code="S00002")],
                  [BEFORE, dict(AFTER, consent=False)], [None], []):
        assert summarize(files, NOW)["mean_absolute_error_inr"] is None


@pytest.mark.parametrize("change", [
    dict(receipts=False), dict(independent=False), dict(reviewer="OBS001"), dict(crop="banana"),
    dict(acres=3), dict(basis="C2"), dict(harvest="2026-02-01"), dict(harvest="2027-01-01"),
    dict(selling=-200), dict(gross=True), dict(production=0), dict(selling=None),
])
def test_no_incomparable_earnings(change):
    assert summarize([BEFORE, {**AFTER, **change}], NOW)["reviewed_plot_seasons"] == 0


def test_no_inflation_from_duplicate_or_silent_trials():
    tasks = [dict(task=t, outcome="unassisted", turns=0, correct=0, seconds=42)
             for t in ["crop", "buyers", "price"]]
    rows = [dict(CODE, kind="trial", at=AFTER["at"], tasks=tasks, version="v1", language="ml",
                 dialect="D03", condition=c) for c in ["quiet", "noise", "offline"]]
    report = summarize(rows, NOW)
    assert report["participant_versions_with_all_three_rounds"] == 1
    assert report["trials_by_build_language_group_condition"]["v1/ml/D03/noise"]["speech_success_fraction"] is None
    assert summarize(rows + rows[:1], NOW)["participant_versions_with_all_three_rounds"] == 0
    tasks[0]["correct"] = 1
    assert summarize(rows, NOW)["excluded"] == {"invalid_files": 3}
