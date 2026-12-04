"""Focused tests for Milestone 5.2: Decision API DTOs and Orchestration Layer."""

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
    MissingDataStatus,
    ObservationAreaScope,
    RiskPreferenceLevel,
)
from app.intelligence.decision.ranking_models import (
    MCDA_ALGORITHM_VERSION,
    CropRankingResponse,
    MCDAWeightConfig,
)
from app.schemas.decision import (
    DECISION_API_SCHEMA_VERSION,
    BudgetPlanInput,
    ClimateObservationInput,
    ClimatePlanInput,
    CropAreaBoundInput,
    DecisionPlanRequest,
    DecisionPlanResponse,
    DecisionPreferencesInput,
    FarmerCostItemPlanInput,
    FarmerPriceOverridePlanInput,
    SoilObservationInput,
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


def test_1_valid_request_dto_passes():
    req = DecisionPlanRequest(**_valid_base_payload())
    assert req.normalized_farm_area_ha() == pytest.approx(2.0)
    assert req.crops == ["paddy", "banana"]
    assert req.water.irrigation_available is True


def test_2_invalid_farm_area_rejected():
    with pytest.raises(ValidationError):
        DecisionPlanRequest(**_valid_base_payload(farm_area=0.0))
    with pytest.raises(ValidationError):
        DecisionPlanRequest(**_valid_base_payload(farm_area=-1.5))
    with pytest.raises(ValidationError):
        DecisionPlanRequest(**_valid_base_payload(farm_area=float("nan")))


def test_3_invalid_area_unit_rejected():
    with pytest.raises(ValidationError):
        DecisionPlanRequest(**_valid_base_payload(area_unit="sqft"))
    with pytest.raises(ValidationError):
        DecisionPlanRequest(
            **_valid_base_payload(
                crop_bounds={"paddy": {"min_area": 0.5, "area_unit": "bigha"}}
            )
        )
    with pytest.raises(ValidationError):
        FarmerCostItemPlanInput(category="total_cost", amount=50000.0, unit="INR/ha")


def test_4_invalid_water_unit_rejected():
    with pytest.raises(ValidationError):
        DecisionPlanRequest(
            **_valid_base_payload(
                water={"irrigation_available": True, "available_water": 100.0, "water_unit": "bottles"}
            )
        )
    with pytest.raises(ValidationError):
        DecisionPlanRequest(
            **_valid_base_payload(
                water={"irrigation_available": True, "available_water": 100.0}
            )
        )


def test_5_unknown_or_ambiguous_area_scope_rejected():
    # Per-ha water unit without per_total_farm_ha or per_cultivated_ha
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
    # Contradictory total m3 water with per-ha scope
    with pytest.raises(ValidationError):
        WaterPlanInput(
            irrigation_available=True,
            available_water=5000.0,
            water_unit="m3",
            water_area_scope=ObservationAreaScope.PER_CULTIVATED_HA,
        )
    # Per-ha budget without explicit denominator scope
    with pytest.raises(ValidationError):
        BudgetPlanInput(
            enforced=True,
            available_budget=60000.0,
            budget_unit="INR/ha",
            budget_area_scope=ObservationAreaScope.UNSPECIFIED,
        )
    # Contradictory total INR budget with per-ha scope
    with pytest.raises(ValidationError):
        BudgetPlanInput(
            enforced=True,
            available_budget=60000.0,
            budget_unit="INR",
            budget_area_scope=ObservationAreaScope.PER_TOTAL_FARM_HA,
        )


def test_6_negative_budget_rejected():
    with pytest.raises(ValidationError):
        BudgetPlanInput(enforced=True, available_budget=-1000.0, budget_unit="INR")


def test_7_negative_water_availability_rejected():
    with pytest.raises(ValidationError):
        WaterPlanInput(
            irrigation_available=True,
            available_water=-50.0,
            water_unit="m3",
        )


def test_8_contradictory_crop_bounds_rejected():
    # min > max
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
    # Unsupported crop & empty crops list
    with pytest.raises(ValidationError):
        DecisionPlanRequest(**_valid_base_payload(crops=[]))
    with pytest.raises(ValidationError):
        DecisionPlanRequest(**_valid_base_payload(crops=["quinoa_invalid"]))


def test_9_missing_rainfall_preserved_without_zero_fill():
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
    service = DecisionOrchestrationService()
    farm = service._build_farm_profile_spec(req, authorized_farmer_profile_id=None)

    assert farm.seasonal_climate_normal is None
    assert farm.crop_cycle_forecast is None
    assert farm.current_weather is not None
    assert farm.current_weather.scope == ClimateObservationScope.CURRENT_WEATHER
    assert farm.water.effective_rainfall_m3_per_ha.value is None
    assert farm.water.effective_rainfall_m3_per_ha.missing_status == MissingDataStatus.NOT_PROVIDED
    assert farm.water.soil_moisture_contribution_m3_per_ha.value is None
    assert farm.water.soil_moisture_contribution_m3_per_ha.missing_status == MissingDataStatus.NOT_PROVIDED


def test_10_missing_water_observation_preserved_cleanly():
    req = DecisionPlanRequest(**_valid_base_payload(water={}))
    service = DecisionOrchestrationService()
    farm = service._build_farm_profile_spec(req, authorized_farmer_profile_id=None)
    prov = service._collect_input_provenance(farm)

    assert farm.water.irrigation_available.value is None
    assert farm.water.irrigation_available.missing_status == MissingDataStatus.NOT_PROVIDED
    assert farm.water.available_water_m3.value is None
    assert farm.water.available_water_m3.missing_status == MissingDataStatus.NOT_PROVIDED
    assert prov["available_water"].is_available is False
    assert prov["available_budget"].missing_status == MissingDataStatus.NOT_PROVIDED


def test_11_provenance_preserved_across_orchestration():
    req = DecisionPlanRequest(
        **_valid_base_payload(
            water={
                "irrigation_available": True,
                "available_water": 6000.0,
                "water_unit": "m3",
                "effective_rainfall_mm": 300.0,
                "source": "Farm Flow Meter",
                "observation_date": "2026-04-28",
            }
        )
    )
    service = DecisionOrchestrationService()
    farm = service._build_farm_profile_spec(req, authorized_farmer_profile_id=17)

    assert farm.farmer_profile_id == 17
    assert farm.land.total_available_ha.data_quality == DataQuality.FARMER_PROVIDED
    assert farm.land.total_available_ha.observation_date == date(2026, 5, 1)
    assert farm.water.available_water_m3.source == "Farm Flow Meter"
    assert farm.water.available_water_m3.observation_date == date(2026, 4, 28)
    assert farm.water.effective_rainfall_m3_per_ha.value == pytest.approx(3000.0)
    assert farm.water.effective_rainfall_m3_per_ha.original_value == pytest.approx(300.0)
    assert farm.water.effective_rainfall_m3_per_ha.original_unit == "mm"


def test_12_acre_and_cent_area_conversion_accuracy():
    req_acres = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=5.0,
            area_unit="acres",
            crop_bounds={"paddy": {"min_area": 100.0, "area_unit": "cents"}},
        )
    )
    service = DecisionOrchestrationService()
    farm = service._build_farm_profile_spec(req_acres, authorized_farmer_profile_id=None)
    bounds, _, _ = service._normalize_crop_inputs(req_acres)

    # 5 acres / 2.4710538 = 2.023428 ha; 100 cents = 1 acre = 0.404686 ha
    assert farm.land.total_available_ha.value == pytest.approx(2.023428, rel=1e-5)
    assert farm.land.total_available_ha.original_unit == "acres"
    assert bounds["paddy"].min_area_ha == pytest.approx(0.404686, rel=1e-5)


def test_13_per_hectare_budget_scope_preserved_into_engines():
    req = DecisionPlanRequest(
        **_valid_base_payload(
            budget={
                "enforced": True,
                "available_budget": 75000.0,
                "budget_unit": "INR/ha",
                "budget_area_scope": "per_cultivated_ha",
            }
        )
    )
    service = DecisionOrchestrationService()
    farm = service._build_farm_profile_spec(req, authorized_farmer_profile_id=None)

    assert farm.budget is not None
    assert farm.budget.enforced is True
    assert farm.budget.budget_area_scope == ObservationAreaScope.PER_CULTIVATED_HA
    assert farm.budget.available_budget_inr.unit == "INR/ha"
    assert farm.budget.available_budget_inr.value == pytest.approx(75000.0)


def test_14_per_hectare_water_scope_preserved_into_engines():
    req = DecisionPlanRequest(
        **_valid_base_payload(
            water={
                "irrigation_available": True,
                "water_budget_enforced": True,
                "available_water": 450.0,
                "water_unit": "mm",
                "water_area_scope": "per_total_farm_ha",
                "effective_rainfall_mm": 400.0,
            }
        )
    )
    service = DecisionOrchestrationService()
    farm = service._build_farm_profile_spec(req, authorized_farmer_profile_id=None)

    assert farm.water.water_area_scope == ObservationAreaScope.PER_TOTAL_FARM_HA
    assert farm.water.available_water_m3.unit == "m3/ha"
    assert farm.water.available_water_m3.value == pytest.approx(4500.0)


def test_15_ranking_runs_first_and_reused_by_allocation_e2e():
    call_order: list[str] = []
    real_ranking = decision_orchestration_service.ranking_engine
    real_alloc = decision_orchestration_service.allocation_engine

    ranking_spy = MagicMock(wraps=real_ranking)
    alloc_spy = MagicMock(wraps=real_alloc)

    def _tracked_rank_crops(*args, **kwargs):
        call_order.append("rank_crops")
        return real_ranking.rank_crops(*args, **kwargs)

    def _tracked_allocate_land(*args, **kwargs):
        call_order.append("allocate_land")
        assert kwargs.get("ranking_response") is not None
        assert kwargs["ranking_response"].ranking_engine_version == MCDA_ALGORITHM_VERSION
        return real_alloc.allocate_land(*args, **kwargs)

    ranking_spy.rank_crops.side_effect = _tracked_rank_crops
    alloc_spy.allocate_land.side_effect = _tracked_allocate_land

    orch = DecisionOrchestrationService(
        ranking_engine=ranking_spy,
        allocation_engine=alloc_spy,
    )
    req = DecisionPlanRequest(
        **_valid_base_payload(
            farm_area=5.0,
            area_unit="acres",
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
    assert resp.plan_status == SolverStatus.OPTIMAL.value
    assert resp.allocation.solver_status == SolverStatus.OPTIMAL
    assert resp.allocation.independent_validation is not None
    assert resp.allocation.independent_validation.is_valid is True


def test_16_domain_infeasible_preserved_not_hidden():
    # Paddy is conditionally feasible (partial farm area fits within 50,000 INR budget),
    # then including it in MILP with forced min_area=1.5 ha (67,500 INR > 50,000 INR) triggers SolverStatus.INFEASIBLE.
    req = DecisionPlanRequest(
        **_valid_base_payload(
            crops=["paddy"],
            crop_bounds={"paddy": {"min_area": 1.5, "area_unit": "ha", "must_plant": True}},
            budget={
                "enforced": True,
                "available_budget": 50000.0,
                "budget_unit": "INR",
            },
            preferences={
                "risk_preference": "BALANCED",
                "include_conditional_crops": True,
                "run_sensitivity": False,
            },
        )
    )
    resp = decision_orchestration_service.plan_farm_decisions(req)

    assert resp.plan_status == SolverStatus.INFEASIBLE.value
    assert resp.allocation.solver_status == SolverStatus.INFEASIBLE
    assert resp.allocation.allocated_area_ha == pytest.approx(0.0)


def test_17_domain_insufficient_data_preserved_not_hidden():
    # Budget enforced without a monetary value -> M4 must return INSUFFICIENT_DATA, not drop budget
    req = DecisionPlanRequest(
        **_valid_base_payload(
            budget={
                "enforced": True,
                "available_budget": None,
                "budget_unit": "INR",
            }
        )
    )
    resp = decision_orchestration_service.plan_farm_decisions(req)

    assert resp.plan_status == SolverStatus.INSUFFICIENT_DATA.value
    assert resp.allocation.solver_status == SolverStatus.INSUFFICIENT_DATA
    assert "available_budget_inr" in resp.missing_inputs


def test_18_solver_error_preserved_not_hidden():
    req = DecisionPlanRequest(**_valid_base_payload())
    real_ranking = decision_orchestration_service.ranking_engine.rank_crops(
        farm=decision_orchestration_service._build_farm_profile_spec(
            req, authorized_farmer_profile_id=None
        ),
        crops=["Paddy (Rice)"],
        farmer_costs_by_crop={"Paddy (Rice)": [{"category": "land_preparation", "amount": 45000.0, "unit": "INR/ha"}]},
        farmer_prices_by_crop={"Paddy (Rice)": {"price": 2400.0, "unit": "quintal"}},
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

    orch = DecisionOrchestrationService(
        ranking_engine=mock_ranking,
        allocation_engine=mock_alloc,
    )
    resp = orch.plan_farm_decisions(req)

    assert resp.plan_status == SolverStatus.SOLVER_ERROR.value
    assert resp.allocation.solver_status == SolverStatus.SOLVER_ERROR
    assert resp.allocation.allocated_area_ha == pytest.approx(0.0)
    assert any("Numerical solver failure" in w for w in resp.warnings)


def test_19_json_serialization_roundtrip_and_version_fields():
    req = DecisionPlanRequest(**_valid_base_payload())
    resp = decision_orchestration_service.plan_farm_decisions(req, authorized_farmer_profile_id=7)

    as_json_dict = resp.model_dump(mode="json")
    assert as_json_dict["api_schema_version"] == DECISION_API_SCHEMA_VERSION
    assert as_json_dict["ranking_engine_version"] == MCDA_ALGORITHM_VERSION
    assert as_json_dict["allocation_engine_version"] == ALLOCATION_ENGINE_VERSION
    assert "ranking" in as_json_dict and "allocation" in as_json_dict
    assert len(as_json_dict["disclaimers"]) == 2

    roundtrip = DecisionPlanResponse.model_validate_json(resp.model_dump_json())
    assert roundtrip.plan_status == resp.plan_status
    assert roundtrip.farm_context.authorized_farmer_profile_id == 7


def test_20_extra_fields_forbidden_and_authorized_profile_id_validated():
    # Client cannot sneak raw farmer_profile_id onto request DTO
    with pytest.raises(ValidationError):
        DecisionPlanRequest(**_valid_base_payload(farmer_profile_id=999))

    req = DecisionPlanRequest(**_valid_base_payload())
    with pytest.raises(ValueError, match="positive integer"):
        decision_orchestration_service.plan_farm_decisions(
            req, authorized_farmer_profile_id=0
        )
