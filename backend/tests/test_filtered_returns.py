import pytest

from app.routers.decision import _compare_filtered_returns
from app.schemas.decision import AutoAlternativeCropItem


def option(crop, net):
    return AutoAlternativeCropItem(
        crop_id=crop, crop_name=crop, suitability_status="FEASIBLE",
        forecast_verified=True, expected_net_profit_inr=net,
        crop_duration_days=100, price_target_date="2027-03-01",
        cost_basis="FULL", market_availability="local", confidence_level="HIGH",
        data_quality="GOOD", explanation="test",
    )


def test_same_cycle_keeps_order_and_signed_differences():
    rows = [option("a", 150), option("b", 100), option("c", 80)]
    baseline, result = _compare_filtered_returns(rows, "b")
    assert baseline == 100
    assert [r.profit_difference_vs_original_inr for r in result] == [50, None, -20]


@pytest.mark.parametrize("change", [
    {"crop_duration_days": 200}, {"crop_duration_days": None},
    {"price_target_date": "2027-04-01"}, {"price_target_date": None},
    {"cost_basis": "PARTIAL"}, {"cost_basis": None},
])
def test_unmatched_cycles_preserve_estimates_without_claiming_gain(change):
    rows = [option("a", 100), option("b", 200).model_copy(update=change)]
    _, result = _compare_filtered_returns(rows, "a")
    assert result == rows


def test_excluded_original_is_never_a_baseline():
    rows = [option("b", 200)]
    assert _compare_filtered_returns(rows, "a") == (None, rows)
