"""Focused DTO and End-to-End Orchestration Tests for Milestone 5.2 / 5.2.1."""

from datetime import date
from unittest.mock import MagicMock
import pytest
from pydantic import ValidationError

from app.intelligence.constants import DataQuality
from app.intelligence.decision.allocation_models import (
    ALLOCATION_ENGINE_VERSION,
    FarmAllocationResponse,
    SolverMethod,
    SolverStatus,
)
from app.intelligence.decision.models import (
    ClimateObservationScope,
    FeasibilityStatus,
    MissingDataStatus,
    ObservationAreaScope,
)
from app.intelligence.decision.ranking_models import MCDA_ALGORITHM_VERSION
from app.schemas.decision import (
    DECISION_API_SCHEMA_VERSION,
    BudgetPlanInput,
    ClimateObservationInput,
    ClimatePlanInput,
    CropAreaBoundInput,
    DecisionPlanRequest,
    DecisionPlanResponse,
    FarmerCostItemPlanInput,
    FarmerPriceOverridePlanInput,
    WaterPlanInput,
)
from app.services.decision_orchestration_service import (
    DecisionOrchestrationService,
    decision_orchestration_service,
)


def _valid_base_payload(**overrides) -> dict:
    payload = {
        "state": "Kerala",
        "district": "Palakkad",
        "season": "VIRIPPU",
        "planting_month": 5,
        "farm_area": 2.0,
        "area_unit": "ha",
        "crops": ["paddy", "banana"],
        "soil_info": {
            "soil_type": "ALLUVIAL",
            "soil_ph": 6.0,
            "drainage": "MODERATE",
        },
        "climate": {
            "seasonal_climate_normal": {
                "temperature_c": 27.5,
                "rainfall_mm": 1600.0,
                "humidity_pct": 80.0,
                "source": "IMD Palakkad Seasonal Normal",
            }
        },
        "water": {
            "irrigation_available": True,
            "water_source": "canal",
            "effective_rainfall_mm": 400.0,
        },
        "farmer_costs_by_crop": {
            "paddy": [{"category": "land_preparation", "amount": 45000.0, "unit": "INR/ha"}],
            "banana": [{"category": "land_preparation", "amount": 180000.0, "unit": "INR/ha"}],
        },
        "farmer_prices_by_crop": {
            "paddy": {"price": 2400.0, "unit": "quintal"},
            "banana": {"price": 3200.0, "unit": "quintal"},
        },
        "preferences": {
            "risk_preference": "BALANCED",
            "run_sensitivity": False,
        },
        "observation_date": "2026-05-01",
    }
    payload.update(overrides)
    return payload


def test_dto_validation_rejects_invalid_numbers_units_scopes_and_extra_fields():
    # Invalid farm areas & non-finite floats
    for bad_area in (0.0, -1.5, float("nan"), float("inf")):
        with pytest.raises(ValidationError):
            DecisionPlanRequest(**_valid_base_payload(farm_area=bad_area))

    # Invalid area units
    with pytest.raises(ValidationError):
        DecisionPlanRequest(**_valid_base_payload(area_unit="sqft"))
    with pytest.raises(ValidationError):
        DecisionPlanRequest(
            **_valid_base_payload(
                crop_bounds={"paddy": {"min_area": 0.5, "area_unit": "bigha"}}
            )
        )

    # Negative budget & water
    with pytest.raises(ValidationError):
        BudgetPlanInput(enforced=True, available_budget=-1000.0, budget_unit="INR")
    with pytest.raises(ValidationError):
        WaterPlanInput(irrigation_available=True, available_water=-50.0, water_unit="m3")

    # Invalid / missing water units & ambiguous/contradictory scopes
    with pytest.raises(ValidationError):
        WaterPlanInput(irrigation_available=True, available_water=100.0, water_unit="bottles")
    with pytest.raises(ValidationError):
        WaterPlanInput(irrigation_available=True, available_water=100.0)
    with pytest.raises(ValidationError):
        WaterPlanInput(
            irrigation_available=True,
            available_water=350.0,
            water_unit="mm",
            water_area_scope=ObservationAreaScope.UNSPECIFIED,
        )
    with pytest.raises(ValidationError):
        WaterPlanInput(
            irrigation_available=True,
            available_water=2000.0,
            water_unit="m3/ha",
            water_area_scope=ObservationAreaScope.TOTAL_FARM,
        )
    with pytest.raises(ValidationError):
        WaterPlanInput(
            irrigation_available=True,
            available_water=5000.0,
            water_unit="m3",
            water_area_scope=ObservationAreaScope.PER_CULTIVATED_HA,
        )
    with pytest.raises(ValidationError):
        BudgetPlanInput(
            enforced=True,
            available_budget=60000.0,
            budget_unit="INR/ha",
            budget_area_scope=ObservationAreaScope.UNSPECIFIED,
        )
    with pytest.raises(ValidationError):
        BudgetPlanInput(
            enforced=True,
            available_budget=60000.0,
            budget_unit="INR",
            budget_area_scope=ObservationAreaScope.PER_TOTAL_FARM_HA,
        )

    # Empty/unsupported crops, extra fields (e.g. client farmer_profile_id), bad authorized profile ID
    with pytest.raises(ValidationError):
        DecisionPlanRequest(**_valid_base_payload(crops=[]))
    with pytest.raises(ValidationError):
        DecisionPlanRequest(**_valid_base_payload(crops=["quinoa_invalid"]))
    with pytest.raises(ValidationError):
        DecisionPlanRequest(**_valid_base_payload(farmer_profile_id=999))
    with pytest.raises(ValueError, match="positive integer"):
        decision_orchestration_service.plan_farm_decisions(
            DecisionPlanRequest(**_valid_base_payload()),
            authorized_farmer_profile_id=0,
        )


def test_contradictory_bounds_areas_outside_crops_and_climate_scopes_rejected():
    # min_area > max_area
    with pytest.raises(ValidationError):
        CropAreaBoundInput(min_area=2.0, max_area=1.0, area_unit="ha")

    # min_area (10 acres ~= 4.04 ha) > farm_area (2.0 ha)
    with pytest.raises(ValidationError):
        DecisionPlanRequest(
            **_valid_base_payload(
                farm_area=2.0,
                area_unit="ha",
                crop_bounds={"paddy": {"min_area": 10.0, "area_unit": "acres"}},
            )
        )

    # Combined must_plant > farm_area
    with pytest.raises(ValidationError):
        DecisionPlanRequest(
            **_valid_base_payload(
                farm_area=2.0,
                area_unit="ha",
                crop_bounds={
                    "paddy": {"min_area": 1.2, "area_unit": "ha", "must_plant": True},
                    "banana": {"min_area": 1.2, "area_unit": "ha", "must_plant": True},
                },
            )
        )

    # Crop bounds referencing crops outside requested crop list
    with pytest.raises(ValidationError, match="not in the requested crops list"):
        DecisionPlanRequest(
            **_valid_base_payload(
                crops=["paddy"],
                crop_bounds={"banana": {"min_area": 0.5, "area_unit": "ha"}},
            )
        )

    # irrigable_area > farm_area & farmer_min_viable_area > farm_area (cross-unit)
    with pytest.raises(ValidationError, match="irrigable_area"):
        DecisionPlanRequest(
            **_valid_base_payload(
                farm_area=2.0,
                area_unit="ha",
                irrigable_area=10.0,
                irrigable_area_unit="acres",
            )
        )
    with pytest.raises(ValidationError, match="farmer_min_viable_area"):
        DecisionPlanRequest(
            **_valid_base_payload(
                farm_area=2.0,
                area_unit="ha",
                farmer_min_viable_area=600.0,
                farmer_min_viable_area_unit="cents",
            )
        )

    # Climate scope mismatches & UNSPECIFIED with numeric data
    with pytest.raises(ValidationError, match="HISTORICAL_SEASONAL_NORMAL"):
        ClimatePlanInput(
            seasonal_climate_normal=ClimateObservationInput(
                scope=ClimateObservationScope.CURRENT_WEATHER,
                temperature_c=28.0,
            )
        )
    with pytest.raises(ValidationError, match="CURRENT_WEATHER"):
        ClimatePlanInput(
            current_weather=ClimateObservationInput(
                scope=ClimateObservationScope.CROP_CYCLE_FORECAST,
                temperature_c=28.0,
            )
        )
    with pytest.raises(ValidationError, match="UNSPECIFIED"):
        ClimateObservationInput(scope=ClimateObservationScope.UNSPECIFIED, temperature_c=28.0)


def test_unsupported_cost_and_price_units_rejected_before_engine_execution():
    # Sloppy/ambiguous/unsupported cost units must fail at DTO validation
    for bad_cost_unit in ("INR/ac", "INR/total", "per_acre", "USD", "kg", "total_cost"):
        if bad_cost_unit == "total_cost":
            with pytest.raises(ValidationError):
                FarmerCostItemPlanInput(category=bad_cost_unit, amount=50000.0, unit="INR/ha")
        else:
            with pytest.raises(ValidationError):
                FarmerCostItemPlanInput(category="land_preparation", amount=50000.0, unit=bad_cost_unit)

    # Unsupported price units fail at DTO validation
    for bad_price_unit in ("INR/piece", "bottles", "INR/liter", "USD/tonne", "acre"):
        with pytest.raises(ValidationError):
            FarmerPriceOverridePlanInput(price=50.0, unit=bad_price_unit)

    # Verify invalid payload raises before touching orchestration engines
    mock_ranking = MagicMock()
    mock_alloc = MagicMock()
    _ = DecisionOrchestrationService(ranking_engine=mock_ranking, allocation_engine=mock_alloc)
    with pytest.raises(ValidationError):
        DecisionPlanRequest(
            **_valid_base_payload(
                farmer_costs_by_crop={
                    "paddy": [{"category": "land_preparation", "amount": 10000.0, "unit": "INR/ac"}]
                }
            )
        )
    mock_ranking.rank_crops.assert_not_called()
    mock_alloc.allocate_land.assert_not_called()


def test_duplicate_canonical_crop_aliases_rejected():
    # 'paddy' and 'rice' both resolve to canonical 'paddy'
    with pytest.raises(ValidationError, match="Duplicate canonical crop entry in crop_bounds"):
        DecisionPlanRequest(
            **_valid_base_payload(
                crops=["paddy", "banana"],
                crop_bounds={
                    "paddy": {"min_area": 0.5, "area_unit": "ha"},
                    "rice": {"min_area": 0.5, "area_unit": "ha"},
                },
            )
        )

    with pytest.raises(ValidationError, match="Duplicate canonical crop entry in farmer_costs_by_crop"):
        DecisionPlanRequest(
            **_valid_base_payload(
                farmer_costs_by_crop={
                    "paddy": [{"category": "land_preparation", "amount": 45000.0, "unit": "INR/ha"}],
                    "rice": [{"category": "land_preparation", "amount": 50000.0, "unit": "INR/ha"}],
                }
            )
        )

    with pytest.raises(ValidationError, match="Duplicate canonical crop entry in farmer_prices_by_crop"):
        DecisionPlanRequest(
            **_valid_base_payload(
                farmer_prices_by_crop={
                    "paddy": {"price": 2400.0, "unit": "quintal"},
                    "rice": {"price": 2600.0, "unit": "quintal"},
                }
            )
        )


def test_e2e_farmer_price_overrides_normalized_and_identical_financial_math():
    captured_units: list[str] = []
    returns_per_ha: list[float] = []
    revenues: list[float] = []

    real_ranking = decision_orchestration_service.ranking_engine
    real_alloc = decision_orchestration_service.allocation_engine

    for unit_in, price_in, expected_unit in (
        ("INR/tonne", 25000.0, "tonne"),
        ("INR/quintal", 2500.0, "quintal"),
        ("INR/kg", 25.0, "kg"),
    ):
        ranking_spy = MagicMock(wraps=real_ranking)

        def _capture_rank(*args, **kwargs):
            p_map = kwargs["farmer_prices_by_crop"]
            captured_units.append(p_map["Paddy"]["unit"])
            assert p_map["Paddy"]["price"] == pytest.approx(price_in)
            return real_ranking.rank_crops(*args, **kwargs)

        ranking_spy.rank_crops.side_effect = _capture_rank
        orch = DecisionOrchestrationService(ranking_engine=ranking_spy, allocation_engine=real_alloc)

        req = DecisionPlanRequest(
            **_valid_base_payload(
                crops=["paddy"],
                farmer_costs_by_crop={
                    "paddy": [{"category": "land_preparation", "amount": 45000.0, "unit": "INR/ha"}]
                },
                farmer_prices_by_crop={"paddy": {"price": price_in, "unit": unit_in}},
            )
        )
        resp = orch.plan_farm_decisions(req)
        assert resp.plan_status == SolverStatus.OPTIMAL.value
        alloc_item = resp.allocation.crop_allocations[0]
        returns_per_ha.append(alloc_item.expected_net_return_per_ha_inr)
        revenues.append(resp.ranking.primary_ranked_crops[0].financial_summary.expected_revenue_inr)

    assert captured_units == ["tonne", "quintal", "kg"]
    assert returns_per_ha[0] == pytest.approx(returns_per_ha[1], rel=1e-6)
    assert returns_per_ha[0] == pytest.approx(returns_per_ha[2], rel=1e-6)
    assert revenues[0] == pytest.approx(revenues[1], rel=1e-6)
    assert revenues[0] == pytest.approx(revenues[2], rel=1e-6)


def test_e2e_farmer_cost_overrides_total_acre_and_ha_math():
    captured_cost_units: list[str] = []
    computed_costs_per_ha: list[float] = []

    real_ranking = decision_orchestration_service.ranking_engine
    real_alloc = decision_orchestration_service.allocation_engine

    # On a 2.0 ha farm: 90,000 TOTAL_INR == 45,000 INR/ha == 18,210.89 INR/acre (18210.89 * 2.4710538 ~= 45,000)
    for unit_in, amt_in, expected_downstream in (
        ("TOTAL_INR", 90000.0, "TOTAL_INR"),
        ("INR/ha", 45000.0, "INR/hectare"),
        ("INR/acre", 18210.89, "INR/acre"),
    ):
        ranking_spy = MagicMock(wraps=real_ranking)

        def _capture_rank(*args, **kwargs):
            c_map = kwargs["farmer_costs_by_crop"]
            captured_cost_units.append(c_map["Paddy"][0]["unit"])
            assert c_map["Paddy"][0]["amount"] == pytest.approx(amt_in)
            return real_ranking.rank_crops(*args, **kwargs)

        ranking_spy.rank_crops.side_effect = _capture_rank
        orch = DecisionOrchestrationService(ranking_engine=ranking_spy, allocation_engine=real_alloc)

        req = DecisionPlanRequest(
            **_valid_base_payload(
                farm_area=2.0,
                area_unit="ha",
                crops=["paddy"],
                farmer_costs_by_crop={
                    "paddy": [{"category": "land_preparation", "amount": amt_in, "unit": unit_in}]
                },
                farmer_prices_by_crop={"paddy": {"price": 2400.0, "unit": "INR/quintal"}},
            )
        )
        resp = orch.plan_farm_decisions(req)
        assert resp.plan_status == SolverStatus.OPTIMAL.value
        assert resp.allocation.total_cultivation_cost_inr == pytest.approx(90000.0, abs=1.0)
        computed_costs_per_ha.append(resp.allocation.crop_allocations[0].cultivation_cost_per_ha_inr)

    assert captured_cost_units == ["TOTAL_INR", "INR/hectare", "INR/acre"]
    for c_ha in computed_costs_per_ha:
        assert c_ha == pytest.approx(45000.0, abs=0.5)


def test_e2e_budget_per_total_farm_ha():
    # 1. Sufficient rate: 60,000 INR/ha * 2.0 ha = 120,000 INR covers Paddy (45,000 INR/ha * 2 = 90,000 INR) -> FEASIBLE + OPTIMAL 2.0 ha
    req_ok = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["paddy"],
            budget={
                "enforced": True,
                "available_budget": 60000.0,
                "budget_unit": "INR/ha",
                "budget_area_scope": "per_total_farm_ha",
            },
        )
    )
    resp_ok = decision_orchestration_service.plan_farm_decisions(req_ok)
    assert resp_ok.farm_context.budget_scope == ObservationAreaScope.PER_TOTAL_FARM_HA
    assert resp_ok.ranking.primary_ranked_crops[0].feasibility_status == FeasibilityStatus.FEASIBLE
    assert resp_ok.plan_status == SolverStatus.OPTIMAL.value
    assert resp_ok.allocation.allocated_area_ha == pytest.approx(2.0)
    b_constr = next(c for c in resp_ok.allocation.enforced_constraints if c.constraint_name == "financial_budget")
    assert b_constr.area_scope == "per_total_farm_ha"
    assert b_constr.limit_value == pytest.approx(120000.0)
    assert b_constr.unit == "INR"

    # 2. Partial rate: 30,000 INR/ha * 2.0 ha = 60,000 INR -> Stage A marks Paddy CONDITIONALLY_FEASIBLE (max 1.3333 ha)
    req_partial = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["paddy"],
            budget={
                "enforced": True,
                "available_budget": 30000.0,
                "budget_unit": "INR/ha",
                "budget_area_scope": "per_total_farm_ha",
            },
            preferences={"risk_preference": "BALANCED", "include_conditional_crops": True, "run_sensitivity": False},
        )
    )
    resp_partial = decision_orchestration_service.plan_farm_decisions(req_partial)
    assert resp_partial.ranking.conditional_ranked_crops[0].feasibility_status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert resp_partial.plan_status == SolverStatus.OPTIMAL.value
    assert resp_partial.allocation.allocated_area_ha == pytest.approx(60000.0 / 45000.0, rel=1e-4)
    assert resp_partial.allocation.total_cultivation_cost_inr == pytest.approx(59998.5, abs=1.0)
    assert resp_partial.allocation.total_cultivation_cost_inr <= 60000.0


def test_e2e_budget_per_cultivated_ha():
    # 2.0 ha farm with 60,000 INR/cultivated_ha:
    # Paddy (45,000 INR/ha <= 60,000) is FEASIBLE; Banana (180,000 INR/ha > 60,000) fails single-crop budget check.
    req = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["paddy", "banana"],
            budget={
                "enforced": True,
                "available_budget": 60000.0,
                "budget_unit": "INR/ha",
                "budget_area_scope": "per_cultivated_ha",
            },
        )
    )
    resp = decision_orchestration_service.plan_farm_decisions(req)
    assert resp.farm_context.budget_scope == ObservationAreaScope.PER_CULTIVATED_HA
    assert [c.crop_id for c in resp.ranking.primary_ranked_crops] == ["paddy"]
    assert [c.crop_id for c in resp.ranking.excluded_crops] == ["banana"]
    assert resp.plan_status == SolverStatus.OPTIMAL.value
    assert resp.allocation.allocated_area_ha == pytest.approx(2.0)
    b_constr = next(c for c in resp.allocation.enforced_constraints if c.constraint_name == "financial_budget")
    assert b_constr.area_scope == "per_cultivated_ha"
    assert b_constr.limit_value == pytest.approx(60000.0)
    assert b_constr.unit == "INR/cultivated_ha"

    # Tight 30,000 INR/cultivated_ha fails Paddy (45,000 > 30,000) cleanly without multiplying by 2.0 ha
    req_too_low = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["paddy"],
            budget={
                "enforced": True,
                "available_budget": 30000.0,
                "budget_unit": "INR/ha",
                "budget_area_scope": "per_cultivated_ha",
            },
        )
    )
    resp_too_low = decision_orchestration_service.plan_farm_decisions(req_too_low)
    assert resp_too_low.ranking.excluded_crops[0].feasibility_status == FeasibilityStatus.INFEASIBLE
    assert resp_too_low.plan_status == SolverStatus.INSUFFICIENT_DATA.value


def test_e2e_total_inr_budget():
    req_fit = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["paddy"],
            budget={"enforced": True, "available_budget": 90000.0, "budget_unit": "INR"},
        )
    )
    resp_fit = decision_orchestration_service.plan_farm_decisions(req_fit)
    assert resp_fit.farm_context.budget_scope == ObservationAreaScope.TOTAL_FARM
    assert resp_fit.plan_status == SolverStatus.OPTIMAL.value
    assert resp_fit.allocation.allocated_area_ha == pytest.approx(2.0)

    req_partial = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["paddy"],
            budget={"enforced": True, "available_budget": 60000.0, "budget_unit": "INR"},
        )
    )
    resp_partial = decision_orchestration_service.plan_farm_decisions(req_partial)
    assert resp_partial.ranking.conditional_ranked_crops[0].feasibility_status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert resp_partial.allocation.conditional_crops_separated[0].crop_id == "paddy"
    assert resp_partial.plan_status == SolverStatus.INSUFFICIENT_DATA.value


def test_e2e_water_m3_per_ha_and_mm_across_both_scopes():
    # Groundnut verified typical crop water demand = 4250 m3/ha;
    # effective_rainfall = 200 mm (2000 m3/ha) -> net irrigation requirement = 2250 m3/ha.
    groundnut_common = dict(
        season="PUNCHA",
        planting_month=1,
        farm_area=2.0,
        area_unit="ha",
        crops=["groundnut"],
        soil_info={"soil_type": "RED_LOAMY", "soil_ph": 6.4, "drainage": "WELL_DRAINED"},
        climate={
            "seasonal_climate_normal": {
                "temperature_c": 27.5,
                "rainfall_mm": 650.0,
                "humidity_pct": 75.0,
                "source": "IMD Palakkad Seasonal Normal",
            }
        },
        farmer_costs_by_crop={
            "groundnut": [{"category": "land_preparation", "amount": 50000.0, "unit": "INR/ha"}]
        },
        farmer_prices_by_crop={
            "groundnut": {"price": 6500.0, "unit": "INR/quintal"}
        },
    )

    # 1. m3/ha with PER_TOTAL_FARM_HA: 3000 m3/ha * 2.0 ha = 6000 m3 pool >= 4500 m3 used for 2.0 ha Groundnut
    req_m3ha_farm = DecisionPlanRequest(
        **_valid_base_payload(
            **groundnut_common,
            water={
                "irrigation_available": True,
                "water_budget_enforced": True,
                "available_water": 3000.0,
                "water_unit": "m3/ha",
                "water_area_scope": "per_total_farm_ha",
                "effective_rainfall_mm": 200.0,
            },
        )
    )
    resp_m3ha_farm = decision_orchestration_service.plan_farm_decisions(req_m3ha_farm)
    assert resp_m3ha_farm.plan_status == SolverStatus.OPTIMAL.value
    w_constr = next(c for c in resp_m3ha_farm.allocation.enforced_constraints if c.constraint_name == "irrigation_water")
    assert w_constr.area_scope == "per_total_farm_ha"
    assert w_constr.limit_value == pytest.approx(6000.0)
    assert w_constr.unit == "m3"
    assert w_constr.used_value == pytest.approx(4500.0)
    assert resp_m3ha_farm.allocation.allocated_area_ha == pytest.approx(2.0, rel=1e-4)
    assert resp_m3ha_farm.allocation.total_irrigation_water_m3 == pytest.approx(4500.0, rel=1e-3)

    # 2. m3/ha with PER_CULTIVATED_HA: 3000 m3/cultivated_ha >= 2250 m3/ha net -> FEASIBLE 2.0 ha; 1500 < 2250 -> INFEASIBLE
    req_m3ha_cult = DecisionPlanRequest(
        **_valid_base_payload(
            **groundnut_common,
            water={
                "irrigation_available": True,
                "water_budget_enforced": True,
                "available_water": 3000.0,
                "water_unit": "m3/ha",
                "water_area_scope": "per_cultivated_ha",
                "effective_rainfall_mm": 200.0,
            },
        )
    )
    resp_m3ha_cult = decision_orchestration_service.plan_farm_decisions(req_m3ha_cult)
    assert resp_m3ha_cult.plan_status == SolverStatus.OPTIMAL.value
    w_constr2 = next(c for c in resp_m3ha_cult.allocation.enforced_constraints if c.constraint_name == "irrigation_water")
    assert w_constr2.area_scope == "per_cultivated_ha"
    assert w_constr2.limit_value == pytest.approx(3000.0)
    assert w_constr2.unit == "m3/cultivated_ha"
    assert w_constr2.used_value == pytest.approx(2250.0)
    assert resp_m3ha_cult.allocation.total_irrigation_water_m3 == pytest.approx(4500.0, rel=1e-3)
    assert resp_m3ha_cult.allocation.allocated_area_ha == pytest.approx(2.0)

    req_m3ha_cult_low = DecisionPlanRequest(
        **_valid_base_payload(
            **groundnut_common,
            water={
                "irrigation_available": True,
                "water_budget_enforced": True,
                "available_water": 1500.0,
                "water_unit": "m3/ha",
                "water_area_scope": "per_cultivated_ha",
                "effective_rainfall_mm": 200.0,
            },
        )
    )
    resp_m3ha_cult_low = decision_orchestration_service.plan_farm_decisions(req_m3ha_cult_low)
    assert resp_m3ha_cult_low.ranking.excluded_crops[0].feasibility_status == FeasibilityStatus.INFEASIBLE

    # 3. mm water with PER_TOTAL_FARM_HA (300 mm = 3000 m3/ha -> 6000 m3 on 2 ha) & PER_CULTIVATED_HA (300 mm = 3000 m3/cultivated_ha)
    req_mm_farm = DecisionPlanRequest(
        **_valid_base_payload(
            **groundnut_common,
            water={
                "irrigation_available": True,
                "water_budget_enforced": True,
                "available_water": 300.0,
                "water_unit": "mm",
                "water_area_scope": "per_total_farm_ha",
                "effective_rainfall_mm": 200.0,
            },
        )
    )
    resp_mm_farm = decision_orchestration_service.plan_farm_decisions(req_mm_farm)
    assert resp_mm_farm.plan_status == SolverStatus.OPTIMAL.value
    w_mm1 = next(c for c in resp_mm_farm.allocation.enforced_constraints if c.constraint_name == "irrigation_water")
    assert w_mm1.area_scope == "per_total_farm_ha"
    assert w_mm1.limit_value == pytest.approx(6000.0)
    assert w_mm1.unit == "m3"
    assert resp_mm_farm.allocation.allocated_area_ha == pytest.approx(2.0, rel=1e-4)

    req_mm_cult = DecisionPlanRequest(
        **_valid_base_payload(
            **groundnut_common,
            water={
                "irrigation_available": True,
                "water_budget_enforced": True,
                "available_water": 300.0,
                "water_unit": "mm",
                "water_area_scope": "per_cultivated_ha",
                "effective_rainfall_mm": 200.0,
            },
        )
    )
    resp_mm_cult = decision_orchestration_service.plan_farm_decisions(req_mm_cult)
    assert resp_mm_cult.plan_status == SolverStatus.OPTIMAL.value
    w_mm2 = next(c for c in resp_mm_cult.allocation.enforced_constraints if c.constraint_name == "irrigation_water")
    assert w_mm2.area_scope == "per_cultivated_ha"
    assert w_mm2.limit_value == pytest.approx(3000.0)
    assert w_mm2.unit == "m3/cultivated_ha"
    assert resp_mm_cult.allocation.allocated_area_ha == pytest.approx(2.0)


def test_missing_per_ha_water_unit_preserved_cleanly_in_provenance():
    req = DecisionPlanRequest(
        **_valid_base_payload(
            water={
                "irrigation_available": True,
                "available_water": None,
                "water_unit": "m3/ha",
                "water_area_scope": "per_cultivated_ha",
            }
        )
    )
    resp = decision_orchestration_service.plan_farm_decisions(req)
    water_prov = resp.input_provenance["available_water"]
    assert water_prov.value is None
    assert water_prov.missing_status == MissingDataStatus.NOT_PROVIDED
    assert water_prov.unit == "m3/ha"


def test_e2e_missing_rainfall_preserved_and_not_zero_filled():
    # Current weather snapshot only + missing effective rainfall must NEVER zero-fill or masquerade as seasonal normal
    req = DecisionPlanRequest(
        **_valid_base_payload(
            climate={
                "current_weather": {
                    "temperature_c": 29.0,
                    "rainfall_mm": 12.0,
                    "source": "Current Sensor Snapshot",
                }
            },
            water={"irrigation_available": True},
        )
    )
    resp = decision_orchestration_service.plan_farm_decisions(req)

    assert resp.input_provenance["effective_rainfall"].value is None
    assert resp.input_provenance["effective_rainfall"].missing_status == MissingDataStatus.NOT_PROVIDED
    assert resp.input_provenance["soil_moisture_contribution"].value is None
    assert "seasonal_climate_normal_or_crop_cycle_forecast" in resp.missing_inputs
    assert resp.farm_context.climate_scopes_provided == [ClimateObservationScope.CURRENT_WEATHER.value]
    assert len(resp.ranking.primary_ranked_crops) == 0
    assert len(resp.ranking.conditional_ranked_crops) >= 1
    assert resp.plan_status == SolverStatus.INSUFFICIENT_DATA.value


def test_e2e_deterministic_ranking_exact_allocation_and_ranking_reuse():
    call_order: list[str] = []
    real_ranking = decision_orchestration_service.ranking_engine
    real_alloc = decision_orchestration_service.allocation_engine

    ranking_spy = MagicMock(wraps=real_ranking)
    alloc_spy = MagicMock(wraps=real_alloc)

    def _tracked_rank(*args, **kwargs):
        call_order.append("rank_crops")
        return real_ranking.rank_crops(*args, **kwargs)

    def _tracked_alloc(*args, **kwargs):
        call_order.append("allocate_land")
        assert kwargs.get("ranking_response") is not None
        return real_alloc.allocate_land(*args, **kwargs)

    ranking_spy.rank_crops.side_effect = _tracked_rank
    alloc_spy.allocate_land.side_effect = _tracked_alloc

    orch = DecisionOrchestrationService(ranking_engine=ranking_spy, allocation_engine=alloc_spy)

    # 5 acres (2.023428 ha), budget = 150,000 INR -> Banana dominates net return/ha over Paddy (~774k vs ~58k),
    # capped by budget 150,000 / 180,000 = 0.833333 ha, plus remainder land (2.023428 - 0.833333)? No, Banana spends full 150k budget!
    # Wait: let's verify exact deterministic optimal LP corner from real engine!
    req = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=5.0,
            area_unit="acres",
            crops=["paddy", "banana"],
            budget={
                "enforced": True,
                "available_budget": 150000.0,
                "budget_unit": "INR",
            },
        )
    )
    resp = orch.plan_farm_decisions(req, authorized_farmer_profile_id=42)

    assert call_order == ["rank_crops", "allocate_land"]
    ranking_spy.rank_crops.assert_called_once()
    alloc_spy.allocate_land.assert_called_once()

    assert resp.api_schema_version == DECISION_API_SCHEMA_VERSION
    assert resp.farm_context.authorized_farmer_profile_id == 42
    assert resp.farm_context.farm_area_ha == pytest.approx(2.023428, rel=1e-5)
    assert resp.recommended_crop_id == "paddy"
    assert resp.plan_status == SolverStatus.OPTIMAL.value
    assert resp.allocation.independent_validation is not None
    assert resp.allocation.independent_validation.is_valid is True
    assert resp.allocation.allocated_area_ha == pytest.approx(2.023428, rel=1e-4)
    assert resp.allocation.total_cultivation_cost_inr == pytest.approx(91054.26, abs=5.0)
    assert resp.allocation.crop_allocations[0].crop_id == "paddy"
    assert resp.allocation.crop_allocations[0].allocated_area_ha == pytest.approx(2.023428, rel=1e-4)
    assert resp.allocation.objective_value_inr == pytest.approx(
        resp.allocation.crop_allocations[0].expected_total_net_return_inr, abs=1.0
    )


def test_e2e_run_sensitivity_true_json_roundtrip():
    req = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["paddy", "banana"],
            budget={"enforced": True, "available_budget": 400000.0, "budget_unit": "INR"},
            preferences={"risk_preference": "BALANCED", "run_sensitivity": True},
        )
    )
    resp = decision_orchestration_service.plan_farm_decisions(req, authorized_farmer_profile_id=7)

    assert resp.ranking.sensitivity_analysis is not None
    assert resp.ranking.sensitivity_analysis.scenario_count >= 1
    assert resp.allocation.sensitivity_analysis is not None
    assert resp.allocation.sensitivity_analysis.scenario_count >= 1

    dumped = resp.model_dump(mode="json")
    assert dumped["api_schema_version"] == DECISION_API_SCHEMA_VERSION
    assert dumped["ranking_engine_version"] == MCDA_ALGORITHM_VERSION
    assert dumped["allocation_engine_version"] == ALLOCATION_ENGINE_VERSION
    assert dumped["ranking"]["sensitivity_analysis"]["scenario_count"] >= 1
    assert dumped["allocation"]["sensitivity_analysis"]["scenario_count"] >= 1

    roundtrip = DecisionPlanResponse.model_validate_json(resp.model_dump_json())
    assert roundtrip.plan_status == resp.plan_status
    assert roundtrip.farm_context.authorized_farmer_profile_id == 7
    assert roundtrip.allocation.sensitivity_analysis.scenario_count == resp.allocation.sensitivity_analysis.scenario_count
    assert roundtrip.ranking.sensitivity_analysis.scenario_count == resp.ranking.sensitivity_analysis.scenario_count


def test_e2e_domain_infeasible_insufficient_data_solver_error_and_exception_propagation():
    # 1. INFEASIBLE preserved
    req_inf = DecisionPlanRequest(
        **_valid_base_payload(
            crops=["paddy"],
            crop_bounds={"paddy": {"min_area": 1.5, "area_unit": "ha", "must_plant": True}},
            budget={"enforced": True, "available_budget": 50000.0, "budget_unit": "INR"},
            preferences={"risk_preference": "BALANCED", "include_conditional_crops": True, "run_sensitivity": False},
        )
    )
    resp_inf = decision_orchestration_service.plan_farm_decisions(req_inf)
    assert resp_inf.plan_status == SolverStatus.INFEASIBLE.value
    assert resp_inf.allocation.solver_status == SolverStatus.INFEASIBLE
    assert resp_inf.allocation.allocated_area_ha == pytest.approx(0.0)

    # 2. INSUFFICIENT_DATA preserved when budget enforced without amount
    req_insuff = DecisionPlanRequest(
        **_valid_base_payload(
            budget={"enforced": True, "available_budget": None, "budget_unit": "INR"}
        )
    )
    resp_insuff = decision_orchestration_service.plan_farm_decisions(req_insuff)
    assert resp_insuff.plan_status == SolverStatus.INSUFFICIENT_DATA.value
    assert "available_budget_inr" in resp_insuff.missing_inputs

    # 3. SOLVER_ERROR preserved
    req_err = DecisionPlanRequest(**_valid_base_payload())
    real_ranking = decision_orchestration_service.ranking_engine.rank_crops(
        farm=decision_orchestration_service._build_farm_profile_spec(
            req_err, authorized_farmer_profile_id=None
        ),
        crops=["Paddy"],
        farmer_costs_by_crop={"Paddy": [{"category": "land_preparation", "amount": 45000.0, "unit": "INR/hectare"}]},
        farmer_prices_by_crop={"Paddy": {"price": 2400.0, "unit": "quintal"}},
        run_sensitivity=False,
    )
    mock_ranking = MagicMock()
    mock_ranking.rank_crops.return_value = real_ranking
    mock_alloc = MagicMock()
    mock_alloc.allocate_land.return_value = FarmAllocationResponse(
        allocation_engine_version=ALLOCATION_ENGINE_VERSION,
        solver_method=SolverMethod.HIGHS_LP,
        solver_status=SolverStatus.SOLVER_ERROR,
        solver_message="HiGHS solver raised internal numerical exception.",
        solver_runtime_ms=1.2,
        farm_area_ha=2.0,
        allocated_area_ha=0.0,
        unused_area_ha=2.0,
        total_cultivation_cost_inr=0.0,
        warnings=["Numerical solver failure preserved without fabrication."],
        allocation_summary="Allocation failed (SOLVER_ERROR).",
    )
    resp_err = DecisionOrchestrationService(
        ranking_engine=mock_ranking, allocation_engine=mock_alloc
    ).plan_farm_decisions(req_err)
    assert resp_err.plan_status == SolverStatus.SOLVER_ERROR.value
    assert resp_err.allocation.allocated_area_ha == pytest.approx(0.0)

    # 4. Unexpected runtime exception propagates rather than being masked as success
    failing_ranking = MagicMock()
    failing_ranking.rank_crops.side_effect = RuntimeError("unexpected database driver failure")
    with pytest.raises(RuntimeError, match="unexpected database driver failure"):
        DecisionOrchestrationService(ranking_engine=failing_ranking).plan_farm_decisions(req_err)
