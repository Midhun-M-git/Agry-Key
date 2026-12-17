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
from app.intelligence.decision.catalog_adapter import crop_catalog_adapter
from app.intelligence.decision.models import (
    ClimateObservationScope,
    FeasibilityStatus,
    MissingDataStatus,
    ObservationAreaScope,
)
from app.intelligence.decision.ranking_models import MCDA_ALGORITHM_VERSION
from app.schemas.decision import (
    DECISION_API_SCHEMA_VERSION,
    AutoDecisionRequest,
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


def test_farmer_cost_not_applicable_validation_requires_explicit_consistent_marker():
    with pytest.raises(ValidationError, match="An applicable farmer cost requires an amount"):
        FarmerCostItemPlanInput(category="packaging")

    marked = FarmerCostItemPlanInput(category="packaging", not_applicable=True)
    assert marked.amount is None
    assert marked.not_applicable is True

    legacy_marker = FarmerCostItemPlanInput(category="packaging", applicable=False)
    assert legacy_marker.amount is None
    assert legacy_marker.applicable is False

    confirmed_zero = FarmerCostItemPlanInput(category="packaging", amount=0.0)
    assert confirmed_zero.amount == 0.0
    assert confirmed_zero.not_applicable is False

    with pytest.raises(ValidationError, match="must omit amount"):
        FarmerCostItemPlanInput(category="packaging", amount=0.0, not_applicable=True)
    with pytest.raises(ValidationError, match="must omit amount"):
        FarmerCostItemPlanInput(category="packaging", amount=10.0, applicable=False)
    with pytest.raises(ValidationError, match="conflicts"):
        FarmerCostItemPlanInput(category="packaging", not_applicable=True, applicable=True)


def test_auto_decision_cost_inputs_validate_crop_keys_before_planning():
    request = AutoDecisionRequest(
        farmer_costs_by_crop={
            "paddy": [{"category": "packaging", "not_applicable": True}],
        }
    )
    assert request.farmer_costs_by_crop["paddy"][0].amount is None

    with pytest.raises(ValidationError, match="Unsupported crop.*farmer_costs_by_crop"):
        AutoDecisionRequest(
            farmer_costs_by_crop={
                "cotton": [{"category": "packaging", "not_applicable": True}],
            }
        )
    with pytest.raises(ValidationError, match="Duplicate canonical crop entry in farmer_costs_by_crop"):
        AutoDecisionRequest(
            farmer_costs_by_crop={
                "paddy": [{"category": "packaging", "not_applicable": True}],
                "rice": [{"category": "transportation", "not_applicable": True}],
            }
        )


def test_not_applicable_cost_marker_survives_decision_orchestration_mapping():
    request = DecisionPlanRequest(
        **_valid_base_payload(
            farmer_costs_by_crop={
                "paddy": [{"category": "packaging", "not_applicable": True}],
                "banana": [{"category": "transportation", "applicable": False}],
            }
        )
    )
    orchestration = DecisionOrchestrationService()
    _, farmer_costs, _ = orchestration._normalize_crop_inputs(request)

    assert farmer_costs["Paddy"][0]["amount"] is None
    assert farmer_costs["Paddy"][0]["not_applicable"] is True
    assert farmer_costs["Paddy"][0]["applicable"] is None
    assert farmer_costs["Banana"][0]["amount"] is None
    assert farmer_costs["Banana"][0]["not_applicable"] is False
    assert farmer_costs["Banana"][0]["applicable"] is False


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
    # Paddy (45,000 INR/ha <= 60,000) is FEASIBLE (primary); Banana (180,000 INR/ha > 60,000) is
    # portfolio-dependent CONDITIONALLY_FEASIBLE and blends with Paddy under include_conditional_crops=False.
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
    assert [c.crop_id for c in resp.ranking.conditional_ranked_crops] == ["banana"]
    assert resp.plan_status == SolverStatus.OPTIMAL.value
    assert resp.allocation.uses_portfolio_blending is True
    assert resp.allocation.is_conditional_scenario is False
    assert resp.allocation.allocated_area_ha == pytest.approx(2.0)
    b_constr = next(c for c in resp.allocation.enforced_constraints if c.constraint_name == "financial_budget")
    assert b_constr.area_scope == "per_cultivated_ha"
    assert b_constr.limit_value == pytest.approx(60000.0)
    assert b_constr.used_value == pytest.approx(60000.0, abs=5.0)
    assert b_constr.unit == "INR/cultivated_ha"
    assert resp.allocation.independent_validation is not None
    assert resp.allocation.independent_validation.is_valid is True

    # Zero cap (0.0 INR/cultivated_ha) still fails hard as INFEASIBLE in M2
    req_zero = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["paddy"],
            budget={
                "enforced": True,
                "available_budget": 0.0,
                "budget_unit": "INR/ha",
                "budget_area_scope": "per_cultivated_ha",
            },
        )
    )
    resp_zero = decision_orchestration_service.plan_farm_decisions(req_zero)
    assert resp_zero.ranking.excluded_crops[0].feasibility_status == FeasibilityStatus.INFEASIBLE
    assert resp_zero.plan_status == SolverStatus.INSUFFICIENT_DATA.value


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

    # Low PER_CULTIVATED_HA cap standalone marks portfolio-dependent CONDITIONALLY_FEASIBLE, allocates 0.0 ha alone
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
    assert resp_m3ha_cult_low.ranking.primary_ranked_crops == []
    assert resp_m3ha_cult_low.ranking.conditional_ranked_crops[0].feasibility_status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert resp_m3ha_cult_low.allocation.allocated_area_ha == pytest.approx(0.0)

    # Zero cap remains hard INFEASIBLE
    req_m3ha_zero = DecisionPlanRequest(
        **_valid_base_payload(
            **groundnut_common,
            water={
                "irrigation_available": True,
                "water_budget_enforced": True,
                "available_water": 0.0,
                "water_unit": "m3/ha",
                "water_area_scope": "per_cultivated_ha",
                "effective_rainfall_mm": 200.0,
            },
        )
    )
    resp_m3ha_zero = decision_orchestration_service.plan_farm_decisions(req_m3ha_zero)
    assert resp_m3ha_zero.ranking.excluded_crops[0].feasibility_status == FeasibilityStatus.INFEASIBLE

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


def test_e2e_portfolio_budget_blending_1ha_plus_1ha_and_boundaries():
    # Controlled 2 ha scenario:
    # Budget = 100,000 INR/cultivated_ha
    # Crop A (banana) = 150,000 INR/ha (higher net return/ha -> portfolio-dependent, NOT FEASIBLE)
    # Crop B (paddy)  =  50,000 INR/ha (lower net return/ha -> FEASIBLE)
    # Unique LP optimum under include_conditional_crops=False: 1.0 ha Banana + 1.0 ha Paddy = 200,000 INR (100,000/ha).
    blended_costs = {
        "banana": [{"category": "land_preparation", "amount": 150000.0, "unit": "INR/ha"}],
        "paddy": [{"category": "land_preparation", "amount": 50000.0, "unit": "INR/ha"}],
    }
    blended_prices = {
        "banana": {"price": 4000.0, "unit": "INR/quintal"},
        "paddy": {"price": 2400.0, "unit": "INR/quintal"},
    }
    blended_budget = {
        "enforced": True,
        "available_budget": 100000.0,
        "budget_unit": "INR/ha",
        "budget_area_scope": "per_cultivated_ha",
    }

    req_blend = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["paddy", "banana"],
            farmer_costs_by_crop=blended_costs,
            farmer_prices_by_crop=blended_prices,
            budget=blended_budget,
            preferences={"risk_preference": "BALANCED", "include_conditional_crops": False, "run_sensitivity": False},
        )
    )
    resp = decision_orchestration_service.plan_farm_decisions(req_blend)

    # M3 ranking separation preserved: Banana is conditional (portfolio-dependent), never primary FEASIBLE
    assert [c.crop_id for c in resp.ranking.primary_ranked_crops] == ["paddy"]
    assert [c.crop_id for c in resp.ranking.conditional_ranked_crops] == ["banana"]
    assert resp.ranking.conditional_ranked_crops[0].feasibility_status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert resp.recommended_crop_id == "paddy"

    # M4 blended optimum: 1 ha Banana + 1 ha Paddy, total cost = 200,000 INR, avg cost = 100,000 INR/ha
    assert resp.plan_status == SolverStatus.OPTIMAL.value
    assert resp.allocation.uses_portfolio_blending is True
    assert resp.allocation.is_conditional_scenario is False
    assert resp.allocation.allocated_area_ha == pytest.approx(2.0, rel=1e-5)
    assert resp.allocation.total_cultivation_cost_inr == pytest.approx(200000.0, abs=1.0)
    by_crop = {item.crop_id: item for item in resp.allocation.crop_allocations}
    assert set(by_crop.keys()) == {"banana", "paddy"}
    assert by_crop["banana"].allocated_area_ha == pytest.approx(1.0, rel=1e-5)
    assert by_crop["paddy"].allocated_area_ha == pytest.approx(1.0, rel=1e-5)
    assert by_crop["banana"].portfolio_dependent is True
    assert by_crop["paddy"].portfolio_dependent is False
    assert "does NOT independently satisfy the cap" in by_crop["banana"].allocation_explanation
    assert len(by_crop["banana"].portfolio_dependency_reasons) >= 1
    assert resp.allocation.independent_validation is not None
    assert resp.allocation.independent_validation.is_valid is True

    # 1. Crop A alone (non-mandatory): receives 0.0 ha, NOT recommended planted crop
    req_a_only = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["banana"],
            farmer_costs_by_crop={"banana": blended_costs["banana"]},
            farmer_prices_by_crop={"banana": blended_prices["banana"]},
            budget=blended_budget,
            preferences={"risk_preference": "BALANCED", "include_conditional_crops": False, "run_sensitivity": False},
        )
    )
    resp_a_only = decision_orchestration_service.plan_farm_decisions(req_a_only)
    assert resp_a_only.recommended_crop_id is None
    assert resp_a_only.allocation.allocated_area_ha == pytest.approx(0.0)
    assert resp_a_only.allocation.uses_portfolio_blending is False
    assert "0.00 ha" in resp_a_only.allocation.crop_allocations[0].allocation_explanation

    # 2. Crop A alone with must_plant=True: solver reports INFEASIBLE
    req_a_must = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["banana"],
            crop_bounds={"banana": {"min_area": 0.5, "area_unit": "ha", "must_plant": True}},
            farmer_costs_by_crop={"banana": blended_costs["banana"]},
            farmer_prices_by_crop={"banana": blended_prices["banana"]},
            budget=blended_budget,
            preferences={"risk_preference": "BALANCED", "include_conditional_crops": False, "run_sensitivity": False},
        )
    )
    resp_a_must = decision_orchestration_service.plan_farm_decisions(req_a_must)
    assert resp_a_must.plan_status == SolverStatus.INFEASIBLE.value
    assert resp_a_must.allocation.allocated_area_ha == pytest.approx(0.0)

    # 3. Both Crop A and Crop B with must_plant bounds (0.5 ha + 0.5 ha): valid blend 1.0 + 1.0 ha still succeeds
    req_both_must = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["paddy", "banana"],
            crop_bounds={
                "banana": {"min_area": 0.5, "area_unit": "ha", "must_plant": True},
                "paddy": {"min_area": 0.5, "area_unit": "ha", "must_plant": True},
            },
            farmer_costs_by_crop=blended_costs,
            farmer_prices_by_crop=blended_prices,
            budget=blended_budget,
            preferences={"risk_preference": "BALANCED", "include_conditional_crops": False, "run_sensitivity": False},
        )
    )
    resp_both_must = decision_orchestration_service.plan_farm_decisions(req_both_must)
    assert resp_both_must.plan_status == SolverStatus.OPTIMAL.value
    both_map = {item.crop_id: item.allocated_area_ha for item in resp_both_must.allocation.crop_allocations}
    assert both_map["banana"] == pytest.approx(1.0, rel=1e-5)
    assert both_map["paddy"] == pytest.approx(1.0, rel=1e-5)

    # 4. Crop A with portfolio-dependent budget + unrelated missing price OR unrelated missing soil_ph -> MUST NOT enter blending
    req_missing_price = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["paddy", "banana"],
            farmer_costs_by_crop=blended_costs,
            farmer_prices_by_crop={"paddy": blended_prices["paddy"]},  # Banana price missing
            budget=blended_budget,
        )
    )
    resp_mp = decision_orchestration_service.plan_farm_decisions(req_missing_price)
    assert any(c.crop_id == "banana" for c in resp_mp.allocation.conditional_crops_separated)
    assert all(it.crop_id != "banana" for it in resp_mp.allocation.crop_allocations)

    req_missing_ph = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["banana"],
            soil_info={"soil_type": "ALLUVIAL", "soil_ph": None, "drainage": "MODERATE"},
            farmer_costs_by_crop={"banana": blended_costs["banana"]},
            farmer_prices_by_crop={"banana": blended_prices["banana"]},
            budget=blended_budget,
        )
    )
    resp_mph = decision_orchestration_service.plan_farm_decisions(req_missing_ph)
    assert any(c.crop_id == "banana" for c in resp_mph.allocation.conditional_crops_separated)
    assert resp_mph.allocation.crop_allocations == []

    # 5. Crop A with genuine agronomic hard failure (waterlogged drainage) -> excluded as INFEASIBLE
    req_agro_fail = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["paddy", "banana"],
            soil_info={"soil_type": "ALLUVIAL", "soil_ph": 6.0, "drainage": "WATERLOGGED"},
            farmer_costs_by_crop=blended_costs,
            farmer_prices_by_crop=blended_prices,
            budget=blended_budget,
        )
    )
    resp_af = decision_orchestration_service.plan_farm_decisions(req_agro_fail)
    assert any(ex.crop_id == "banana" and ex.exclusion_category == "INFEASIBLE" for ex in resp_af.allocation.excluded_crops)

    # 6. PER_TOTAL_FARM_HA unchanged: 100,000 INR/ha * 2 ha = 200,000 INR fixed pool -> Banana stays CONDITIONALLY_FEASIBLE
    # because 2 ha * 150k = 300k > 200k total pool, and is NOT treated as PER_CULTIVATED_HA blending!
    req_farm_scope = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["paddy", "banana"],
            farmer_costs_by_crop=blended_costs,
            farmer_prices_by_crop=blended_prices,
            budget={
                "enforced": True,
                "available_budget": 100000.0,
                "budget_unit": "INR/ha",
                "budget_area_scope": "per_total_farm_ha",
            },
        )
    )
    resp_fs = decision_orchestration_service.plan_farm_decisions(req_farm_scope)
    assert any(c.crop_id == "banana" for c in resp_fs.allocation.conditional_crops_separated)
    assert all(it.crop_id != "banana" for it in resp_fs.allocation.crop_allocations)
    assert resp_fs.allocation.uses_portfolio_blending is False


def test_e2e_portfolio_water_blending_1ha_plus_1ha_and_boundaries(monkeypatch):
    # Controlled external crop catalog water demand fixture using real M2/M3/M4 engines:
    # Effective rainfall = 275 mm (2,750 m3/ha).
    # Crop A (banana) gross water demand = 425 mm (4,250 m3/ha) -> net irrigation = 1,500 m3/ha.
    # Crop B (paddy)  gross water demand = 325 mm (3,250 m3/ha) -> net irrigation =   500 m3/ha.
    # Water cap = 1,000 m3 / cultivated_ha on a 2.0 ha farm -> optimal mix = 1.0 ha Banana + 1.0 ha Paddy (2,000 m3 total).
    orig_to_canonical = crop_catalog_adapter.to_canonical_crop

    def _controlled_water_catalog(crop_name: str, *, state: str = "Kerala", district: str = "Palakkad"):
        crop = orig_to_canonical(crop_name, state=state, district=district)
        if crop is None:
            return None
        target_mm = 425.0 if crop.crop_id == "banana" else (325.0 if crop.crop_id == "paddy" else None)
        if target_mm is None:
            return crop
        wr = crop.agronomic_requirements.water_requirement
        typ_obs = wr.total_crop_water_demand_m3_per_ha.model_copy(
            update={
                "value": target_mm * 10.0,
                "unit": "m3/ha",
                "missing_status": MissingDataStatus.AVAILABLE,
                "data_quality": DataQuality.HISTORICAL,
                "original_value": target_mm,
                "original_unit": "mm",
            }
        )
        new_wr = wr.model_copy(update={"total_crop_water_demand_m3_per_ha": typ_obs})
        return crop.model_copy(
            update={"agronomic_requirements": crop.agronomic_requirements.model_copy(update={"water_requirement": new_wr})}
        )

    monkeypatch.setattr(crop_catalog_adapter, "to_canonical_crop", _controlled_water_catalog)

    water_common = dict(
        farm_area=2.0,
        area_unit="ha",
        farmer_costs_by_crop={
            "banana": [{"category": "land_preparation", "amount": 50000.0, "unit": "INR/ha"}],
            "paddy": [{"category": "land_preparation", "amount": 50000.0, "unit": "INR/ha"}],
        },
        farmer_prices_by_crop={
            "banana": {"price": 4000.0, "unit": "INR/quintal"},
            "paddy": {"price": 2400.0, "unit": "INR/quintal"},
        },
    )
    cap_water_per_cult = {
        "irrigation_available": True,
        "water_budget_enforced": True,
        "available_water": 1000.0,
        "water_unit": "m3/ha",
        "water_area_scope": "per_cultivated_ha",
        "effective_rainfall_mm": 275.0,
    }

    req_blend = DecisionPlanRequest(
        **_valid_base_payload(
            **water_common,
            crops=["paddy", "banana"],
            water=cap_water_per_cult,
            preferences={"risk_preference": "BALANCED", "include_conditional_crops": False, "run_sensitivity": False},
        )
    )
    resp = decision_orchestration_service.plan_farm_decisions(req_blend)

    # Crop A (banana) is portfolio-dependent CONDITIONALLY_FEASIBLE, never primary FEASIBLE
    assert [c.crop_id for c in resp.ranking.primary_ranked_crops] == ["paddy"]
    assert [c.crop_id for c in resp.ranking.conditional_ranked_crops] == ["banana"]
    assert resp.ranking.conditional_ranked_crops[0].feasibility_status == FeasibilityStatus.CONDITIONALLY_FEASIBLE

    # M4 solves 1.0 ha Banana + 1.0 ha Paddy -> total 2,000 m3, average 1,000 m3/cultivated_ha
    assert resp.plan_status == SolverStatus.OPTIMAL.value
    assert resp.allocation.uses_portfolio_blending is True
    assert resp.allocation.is_conditional_scenario is False
    assert resp.allocation.allocated_area_ha == pytest.approx(2.0, rel=1e-5)
    assert resp.allocation.total_irrigation_water_m3 == pytest.approx(2000.0, rel=1e-4)
    w_map = {item.crop_id: item for item in resp.allocation.crop_allocations}
    assert w_map["banana"].allocated_area_ha == pytest.approx(1.0, rel=1e-5)
    assert w_map["paddy"].allocated_area_ha == pytest.approx(1.0, rel=1e-5)
    assert w_map["banana"].portfolio_dependent is True
    assert w_map["paddy"].portfolio_dependent is False
    w_constr = next(c for c in resp.allocation.enforced_constraints if c.constraint_name == "irrigation_water")
    assert w_constr.area_scope == "per_cultivated_ha"
    assert w_constr.used_value == pytest.approx(1000.0, rel=1e-4)
    assert w_constr.unit == "m3/cultivated_ha"
    assert resp.allocation.independent_validation is not None
    assert resp.allocation.independent_validation.is_valid is True

    # Crop A alone (non-mandatory) -> 0.0 ha planted
    req_a_alone = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["banana"],
            farmer_costs_by_crop={"banana": water_common["farmer_costs_by_crop"]["banana"]},
            farmer_prices_by_crop={"banana": water_common["farmer_prices_by_crop"]["banana"]},
            water=cap_water_per_cult,
        )
    )
    resp_a_alone = decision_orchestration_service.plan_farm_decisions(req_a_alone)
    assert resp_a_alone.allocation.allocated_area_ha == pytest.approx(0.0)
    assert resp_a_alone.recommended_crop_id is None

    # Crop A alone mandatory -> INFEASIBLE
    req_a_must = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=2.0,
            area_unit="ha",
            crops=["banana"],
            crop_bounds={"banana": {"min_area": 0.5, "area_unit": "ha", "must_plant": True}},
            farmer_costs_by_crop={"banana": water_common["farmer_costs_by_crop"]["banana"]},
            farmer_prices_by_crop={"banana": water_common["farmer_prices_by_crop"]["banana"]},
            water=cap_water_per_cult,
        )
    )
    resp_a_must = decision_orchestration_service.plan_farm_decisions(req_a_must)
    assert resp_a_must.plan_status == SolverStatus.INFEASIBLE.value

    # PER_TOTAL_FARM_HA converts 1,000 m3/ha * 2.0 ha = 2,000 m3 fixed pool:
    # Banana (1,500 m3/ha, max 1.3333 ha) is CONDITIONALLY_FEASIBLE (NOT INFEASIBLE and NOT portfolio-blended);
    # under include_conditional_crops=False, Banana stays cleanly separated and uses_portfolio_blending=False.
    req_water_farm_scope = DecisionPlanRequest(
        **_valid_base_payload(
            **water_common,
            crops=["paddy", "banana"],
            water={**cap_water_per_cult, "water_area_scope": "per_total_farm_ha"},
        )
    )
    resp_wfs = decision_orchestration_service.plan_farm_decisions(req_water_farm_scope)
    assert [c.crop_id for c in resp_wfs.ranking.conditional_ranked_crops] == ["banana"]
    assert resp_wfs.ranking.conditional_ranked_crops[0].feasibility_status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert resp_wfs.ranking.conditional_ranked_crops[0].feasibility.data_provenance["portfolio_dependent_constraints"] == []
    assert any(c.crop_id == "banana" for c in resp_wfs.allocation.conditional_crops_separated)
    assert resp_wfs.allocation.uses_portfolio_blending is False


def test_e2e_per_total_farm_ha_water_fixed_pool_and_must_plant(monkeypatch):
    # Test B & C:
    # 2 ha farm, 1,000 m3 / total_farm_ha -> 2,000 m3 total pool.
    # Banana gross demand = 425 mm (4,250 m3/ha), effective rainfall = 275 mm (2,750 m3/ha) -> net req = 1,500 m3/ha.
    orig_to_canonical = crop_catalog_adapter.to_canonical_crop

    def _banana_1500_net(crop_name: str, *, state: str = "Kerala", district: str = "Palakkad"):
        crop = orig_to_canonical(crop_name, state=state, district=district)
        if crop is not None and crop.crop_id == "banana":
            wr = crop.agronomic_requirements.water_requirement
            typ_obs = wr.total_crop_water_demand_m3_per_ha.model_copy(
                update={
                    "value": 4250.0,
                    "unit": "m3/ha",
                    "missing_status": MissingDataStatus.AVAILABLE,
                    "data_quality": DataQuality.HISTORICAL,
                    "original_value": 425.0,
                    "original_unit": "mm",
                }
            )
            new_wr = wr.model_copy(update={"total_crop_water_demand_m3_per_ha": typ_obs})
            return crop.model_copy(
                update={"agronomic_requirements": crop.agronomic_requirements.model_copy(update={"water_requirement": new_wr})}
            )
        return crop

    monkeypatch.setattr(crop_catalog_adapter, "to_canonical_crop", _banana_1500_net)

    base_args = dict(
        farm_area=2.0,
        area_unit="ha",
        crops=["banana"],
        water={
            "irrigation_available": True,
            "water_budget_enforced": True,
            "available_water": 1000.0,
            "water_unit": "m3/ha",
            "water_area_scope": "per_total_farm_ha",
            "effective_rainfall_mm": 275.0,
        },
        farmer_costs_by_crop={"banana": [{"category": "land_preparation", "amount": 50000.0, "unit": "INR/ha"}]},
        farmer_prices_by_crop={"banana": {"price": 4000.0, "unit": "INR/quintal"}},
        preferences={"risk_preference": "BALANCED", "include_conditional_crops": True, "run_sensitivity": False},
    )

    # Test B: max_area = 1.0 ha fits strictly inside 2,000 m3 pool (uses 1,500 m3)
    req_b = DecisionPlanRequest(
        **_valid_base_payload(
            **base_args,
            crop_bounds={"banana": {"max_area": 1.0, "area_unit": "ha"}},
        )
    )
    resp_b = decision_orchestration_service.plan_farm_decisions(req_b)
    assert len(resp_b.ranking.conditional_ranked_crops) == 1
    b_rank = resp_b.ranking.conditional_ranked_crops[0]
    assert b_rank.feasibility_status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert b_rank.feasibility.feasible_max_area_ha == pytest.approx(1.3333, abs=1e-3)
    assert b_rank.feasibility.data_provenance["portfolio_dependent_constraints"] == []

    assert resp_b.plan_status == SolverStatus.OPTIMAL.value
    assert resp_b.allocation.uses_portfolio_blending is False
    assert resp_b.allocation.allocated_area_ha == pytest.approx(1.0, rel=1e-5)
    assert resp_b.allocation.total_irrigation_water_m3 == pytest.approx(1500.0, rel=1e-4)
    item_b = resp_b.allocation.crop_allocations[0]
    assert item_b.portfolio_dependent is False
    w_constr = next(c for c in resp_b.allocation.enforced_constraints if c.constraint_name == "irrigation_water")
    assert w_constr.area_scope == "per_total_farm_ha"
    assert w_constr.limit_value == pytest.approx(2000.0)
    assert w_constr.used_value == pytest.approx(1500.0, rel=1e-4)
    assert w_constr.unit == "m3"
    assert resp_b.allocation.independent_validation is not None
    assert resp_b.allocation.independent_validation.is_valid is True

    # Test C: mandatory min_area = 1.5 ha (needs 2,250 m3 > 2,000 m3 pool) -> INFEASIBLE
    req_c = DecisionPlanRequest(
        **_valid_base_payload(
            **base_args,
            crop_bounds={"banana": {"min_area": 1.5, "area_unit": "ha", "must_plant": True}},
        )
    )
    resp_c = decision_orchestration_service.plan_farm_decisions(req_c)
    assert resp_c.plan_status == SolverStatus.INFEASIBLE.value
    assert resp_c.allocation.solver_status == SolverStatus.INFEASIBLE
    assert resp_c.allocation.allocated_area_ha == pytest.approx(0.0)
    assert resp_c.allocation.crop_allocations == []
    assert resp_c.allocation.independent_validation is None


def test_restored_missing_provenance_farmer_metadata_cents_total_water_and_disclaimers():
    # 1. Missing irrigation_available & unconfigured budget retain explicit NOT_PROVIDED provenance
    req_sparse = DecisionPlanRequest(
        **_valid_base_payload(
            water={},
            budget=None,
        )
    )
    resp_sparse = decision_orchestration_service.plan_farm_decisions(req_sparse)
    assert resp_sparse.input_provenance["irrigation_available"].value is None
    assert resp_sparse.input_provenance["irrigation_available"].missing_status == MissingDataStatus.NOT_PROVIDED
    assert resp_sparse.input_provenance["available_water"].value is None
    assert resp_sparse.input_provenance["available_water"].missing_status == MissingDataStatus.NOT_PROVIDED
    assert resp_sparse.input_provenance["available_budget"].value is None
    assert resp_sparse.input_provenance["available_budget"].missing_status == MissingDataStatus.NOT_PROVIDED

    # 2. Total-volume water (m3), cents->ha conversions, farmer provenance metadata & disclaimers preserved E2E
    req_full = DecisionPlanRequest(
        **_valid_base_payload(
            season="PUNCHA",
            planting_month=1,
            farm_area=500.0,  # 500 cents = 5 acres = 2.023428 ha
            area_unit="cents",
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
            crop_bounds={"groundnut": {"min_area": 100.0, "area_unit": "cents", "must_plant": True}},
            water={
                "irrigation_available": True,
                "water_budget_enforced": True,
                "available_water": 6000.0,
                "water_unit": "m3",
                "effective_rainfall_mm": 300.0,
                "source": "Farm Flow Meter",
                "observation_date": "2026-04-28",
            },
            farmer_costs_by_crop={
                "groundnut": [{"category": "land_preparation", "amount": 50000.0, "unit": "INR/ha"}]
            },
            farmer_prices_by_crop={
                "groundnut": {"price": 6500.0, "unit": "INR/quintal"}
            },
            observation_date="2026-05-01",
        )
    )
    resp_full = decision_orchestration_service.plan_farm_decisions(req_full, authorized_farmer_profile_id=17)

    # Cents conversions (farm_area & crop_bounds) & total-farm m3 water constraint enforcement
    assert resp_full.plan_status == SolverStatus.OPTIMAL.value
    assert resp_full.farm_context.farm_area_ha == pytest.approx(2.023428, rel=1e-5)
    assert resp_full.farm_context.original_farm_area == pytest.approx(500.0)
    assert resp_full.farm_context.original_area_unit == "cents"
    assert resp_full.allocation.crop_allocations[0].applied_min_area_ha == pytest.approx(0.404686, rel=1e-5)
    w_tot_c = next(c for c in resp_full.allocation.enforced_constraints if c.constraint_name == "irrigation_water")
    assert w_tot_c.area_scope == "total_farm"
    assert w_tot_c.unit == "m3"
    assert w_tot_c.limit_value == pytest.approx(6000.0)

    # Farmer provenance metadata
    land_prov = resp_full.input_provenance["total_available_ha"]
    assert land_prov.data_quality == DataQuality.FARMER_PROVIDED
    assert land_prov.observation_date == date(2026, 5, 1)
    assert land_prov.original_value == pytest.approx(500.0)
    assert land_prov.original_unit == "cents"

    w_prov = resp_full.input_provenance["available_water"]
    assert w_prov.data_quality == DataQuality.FARMER_PROVIDED
    assert w_prov.source == "Farm Flow Meter"
    assert w_prov.observation_date == date(2026, 4, 28)
    assert w_prov.original_value == pytest.approx(6000.0)
    assert w_prov.original_unit == "m3"

    rain_prov = resp_full.input_provenance["effective_rainfall"]
    assert rain_prov.value == pytest.approx(3000.0)
    assert rain_prov.original_value == pytest.approx(300.0)
    assert rain_prov.original_unit == "mm"

    # Disclaimers count and non-empty contents
    assert len(resp_full.disclaimers) == 2
    assert all(isinstance(d, str) and len(d) > 20 for d in resp_full.disclaimers)



@pytest.mark.parametrize("area,unit,price", [(0.5, "kg", 25), (2, "quintal", 2500), (3, "tonne", 25000)])
def test_validated_finance_reaches_allocation(monkeypatch, area, unit, price):
    """Only model inference is stubbed. Exercise M1 through allocation and sensitivity."""
    from datetime import timedelta
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.core.database import Base
    from app.intelligence.decision.catalog_adapter import KAU_ICAR_SUPPLEMENTAL_METADATA
    from app.services.financial_decision_service import today_ist, price_forecaster_service
    from app.services.yield_estimation_service import yield_forecaster

    origin = today_ist()
    target = origin + timedelta(days=KAU_ICAR_SUPPLEMENTAL_METADATA["paddy"]["duration_days_typical"])
    monkeypatch.setattr(yield_forecaster, "predict_crop_yield", lambda *args, **kwargs: {
        "status": "ML_VALIDATED", "predicted_yield_t_ha": 5, "model_version": "test-yield",
        "prediction_interval": {"min": 4, "max": 6},
    })
    monkeypatch.setattr(price_forecaster_service, "forecast_harvest_price", lambda **kwargs: {
        "status": "available", "model_name": "test", "model_version": "test-price",
        "expected_price": price, "price_unit": unit, "origin_date": origin.isoformat(),
        "harvest_date": target.isoformat(), "lower_prediction_bound": price * 0.8,
        "upper_prediction_bound": price * 1.2,
    })
    req = DecisionPlanRequest(**_valid_base_payload(
        farm_area=area, crops=["paddy"], farmer_prices_by_crop={},
        farmer_costs_by_crop={"paddy": [
            {"category": "land_preparation", "amount": 45000, "unit": "INR/ha"},
            {"category": "transportation", "amount": 5000, "unit": "INR/ha"},
        ]},
        preferences={"run_sensitivity": True, "marketable_yield_pct": 100},
    ))
    # A shared test database may contain additional cost categories for Palakkad.
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            result = decision_orchestration_service.plan_farm_decisions(req, db=db)
    finally:
        engine.dispose()
    summary = result.ranking.primary_ranked_crops[0].financial_summary
    assert summary.expected_revenue_inr == pytest.approx(125000 * area)
    assert summary.total_costs_inr == pytest.approx(50000 * area)
    assert summary.expected_net_return_inr == pytest.approx(75000 * area)
    assert result.allocation.allocated_area_ha == pytest.approx(area)
    bounds = result.allocation.scenario_return_summary
    assert summary.price_source_type == "VALIDATED_FORECAST"
    assert summary.forecast_model_version == "test-price"
    assert summary.yield_model_version == "test-yield"
    assert summary.price_observation_date == origin.isoformat()
    assert summary.price_target_date == target.isoformat()
    assert summary.price_lower_inr_per_tonne == 20000
    assert summary.price_upper_inr_per_tonne == 30000
    assert summary.conservative_return_inr == pytest.approx(30000 * area)
    assert summary.optimistic_return_inr == pytest.approx(130000 * area)
    # M4 annualizes the catalog paddy duration to three full cycles.
    cycles = 3
    assert bounds.available
    assert bounds.conservative_total_net_return_inr == pytest.approx(30000 * area * cycles)
    assert bounds.expected_total_net_return_inr == pytest.approx(75000 * area * cycles)
    assert bounds.optimistic_total_net_return_inr == pytest.approx(130000 * area * cycles)
    assert result.allocation.sensitivity_analysis.scenario_count > 0
