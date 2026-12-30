"""Unit tests for Phase 2 Milestone 2: Deterministic Crop Feasibility Engine (Reviewed Rules)."""

from datetime import date
from decimal import Decimal
import pytest

from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality
from app.intelligence.decision import (
    BudgetConstraint,
    CanonicalUnit,
    ClimateObservationScope,
    ClimateWindowInput,
    CropFeasibilityEngine,
    FarmProfileSpec,
    FeasibilityStatus,
    LandAvailability,
    MissingDataStatus,
    ObservationAreaScope,
    ProvenanceObservation,
    WaterAvailability,
    crop_feasibility_engine,
    missing_observation,
)
from app.models.economics import CultivationCostRecord


def _avail(val, unit: CanonicalUnit | str):
    u = unit.value if isinstance(unit, CanonicalUnit) else unit
    return ProvenanceObservation(
        value=val,
        unit=u,
        source="Test Farmer Input",
        data_quality=DataQuality.FARMER_PROVIDED,
        missing_status=MissingDataStatus.AVAILABLE,
    )


def _make_farm(
    *,
    state: str = "Kerala",
    district: str = "Palakkad",
    season: str | None = "VIRIPPU",
    planting_month: int | None = 5,
    max_duration_days: int | None = None,
    area_ha: float = 1.0,
    farmer_min_viable_area_ha: float | None = None,
    soil_type: str | None = "ALLUVIAL",
    soil_ph: float | None = 6.0,
    drainage: str | None = "MODERATE",
    irrigation_available: bool | None = True,
    available_water_m3: float | None = 20000.0,
    water_budget_enforced: bool = False,
    effective_rainfall_m3_per_ha: float | None = 8000.0,
    soil_moisture_m3_per_ha: float | None = None,
    available_budget_inr: float | None = 250000.0,
    budget_enforced: bool = False,
    omit_budget_object: bool = False,
    seasonal_temperature_c: float | None = 28.0,
    seasonal_rainfall_mm: float | None = 1400.0,
    current_temperature_c: float | None = None,
    current_rainfall_mm: float | None = None,
    use_seasonal_normal: bool = True,
) -> FarmProfileSpec:
    water_obs = (
        _avail(available_water_m3, CanonicalUnit.CUBIC_METRE)
        if available_water_m3 is not None
        else missing_observation(unit=CanonicalUnit.CUBIC_METRE)
    )
    eff_rain_obs = (
        _avail(effective_rainfall_m3_per_ha, CanonicalUnit.CUBIC_METRE_PER_HA)
        if effective_rainfall_m3_per_ha is not None
        else missing_observation(unit=CanonicalUnit.CUBIC_METRE_PER_HA)
    )
    soil_moist_obs = (
        _avail(soil_moisture_m3_per_ha, CanonicalUnit.CUBIC_METRE_PER_HA)
        if soil_moisture_m3_per_ha is not None
        else missing_observation(unit=CanonicalUnit.CUBIC_METRE_PER_HA)
    )
    budget_obs = (
        _avail(available_budget_inr, CanonicalUnit.INR)
        if available_budget_inr is not None
        else missing_observation(unit=CanonicalUnit.INR)
    )
    irrig_obs = (
        _avail(irrigation_available, "bool")
        if irrigation_available is not None
        else missing_observation(unit="bool")
    )
    seasonal_normal = (
        ClimateWindowInput(
            scope=ClimateObservationScope.HISTORICAL_SEASONAL_NORMAL,
            temperature_c=seasonal_temperature_c,
            rainfall_mm=seasonal_rainfall_mm,
            period_label=season or "Cycle",
            source="IMD Seasonal Normal",
        )
        if use_seasonal_normal and (seasonal_temperature_c is not None or seasonal_rainfall_mm is not None)
        else None
    )
    current_weather = (
        ClimateWindowInput(
            scope=ClimateObservationScope.CURRENT_WEATHER,
            temperature_c=current_temperature_c,
            rainfall_mm=current_rainfall_mm,
            source="Current Weather Station",
        )
        if current_temperature_c is not None or current_rainfall_mm is not None
        else None
    )
    budget_obj = (
        None
        if omit_budget_object
        else BudgetConstraint(
            enforced=budget_enforced,
            available_budget_inr=budget_obs,
        )
    )
    return FarmProfileSpec(
        state=state,
        district=district,
        season=season,
        planting_month=planting_month,
        max_duration_days=max_duration_days,
        land=LandAvailability(
            total_available_ha=_avail(area_ha, CanonicalUnit.HECTARE),
            farmer_min_viable_area_ha=farmer_min_viable_area_ha,
        ),
        water=WaterAvailability(
            irrigation_available=irrig_obs,
            water_budget_enforced=water_budget_enforced,
            available_water_m3=water_obs,
            effective_rainfall_m3_per_ha=eff_rain_obs,
            soil_moisture_contribution_m3_per_ha=soil_moist_obs,
        ),
        budget=budget_obj,
        soil_type=soil_type,
        soil_ph=soil_ph,
        drainage=drainage,
        seasonal_climate_normal=seasonal_normal,
        current_weather=current_weather,
    )


def test_soil_colour_alone_does_not_establish_texture_or_financial_feasibility():
    for colour in ("RED", "Black"):
        farm = _make_farm(
            soil_type=colour, area_ha=1.5, available_water_m3=5000.0,
            effective_rainfall_m3_per_ha=7000.0, available_budget_inr=250000.0,
        )
        result = crop_feasibility_engine.evaluate_crop(
            crop_name="Paddy", farm=farm, cost_per_ha_inr=130000.0,
        )
        assert result.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
        assert "soil_type" in result.missing_inputs


def test_all_material_constraints_verified_returns_feasible():
    farm = _make_farm(
        area_ha=1.5,
        available_water_m3=5000.0,
        effective_rainfall_m3_per_ha=7000.0,  # Paddy min 9000 - 7000 = 2000 m3/ha * 1.5 = 3000 m3 <= 5000 m3
        available_budget_inr=250000.0,
    )
    res = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=farm,
        cost_per_ha_inr=130000.0,
    )
    assert res.status == FeasibilityStatus.FEASIBLE
    assert res.hard_failures == []
    assert res.conditional_requirements == []
    assert res.feasible_max_area_ha == 1.5
    assert res.water_balance is not None
    assert res.water_balance.actual_irrigation_requirement_m3_per_ha.value == 2000.0


def test_water_demand_vs_net_irrigation_requirement_and_soil_moisture():
    # Groundnut total demand = 4250 m3/ha. Effective rainfall = 2000 m3/ha, soil moisture = 250 m3/ha.
    # Actual net irrigation requirement = 4250 - 2000 - 250 = 2000 m3/ha.
    # On 1.0 ha with 1000 m3 farm irrigation supply, feasible_max_area_ha = 1000 / 2000 = 0.5 ha.
    farm = _make_farm(
        season="PUNCHA",
        planting_month=1,
        soil_type="RED_LOAMY",
        soil_ph=6.4,
        drainage="WELL_DRAINED",
        seasonal_rainfall_mm=650.0,
        area_ha=1.0,
        available_water_m3=1000.0,
        effective_rainfall_m3_per_ha=2000.0,
        soil_moisture_m3_per_ha=250.0,
        available_budget_inr=200000.0,
    )
    res = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=farm,
        cost_per_ha_inr=80000.0,
    )
    assert res.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert res.water_balance is not None
    assert res.water_balance.total_crop_water_demand_m3_per_ha.value == 4250.0
    assert res.water_balance.effective_rainfall_m3_per_ha.value == 2000.0
    assert res.water_balance.soil_moisture_contribution_m3_per_ha.value == 250.0
    assert res.water_balance.actual_irrigation_requirement_m3_per_ha.value == 2000.0
    assert res.feasible_max_area_ha == pytest.approx(0.5, abs=1e-4)

    # Zero net irrigation needed even without farm water volume when effective rainfall >= demand
    rainfed_covered = _make_farm(
        season="PUNCHA",
        planting_month=1,
        soil_type="RED_LOAMY",
        soil_ph=6.4,
        drainage="WELL_DRAINED",
        irrigation_available=False,
        available_water_m3=None,
        effective_rainfall_m3_per_ha=4500.0,
        seasonal_rainfall_mm=650.0,
        available_budget_inr=200000.0,
    )
    res_zero_net = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=rainfed_covered,
        cost_per_ha_inr=80000.0,
    )
    assert res_zero_net.status == FeasibilityStatus.FEASIBLE
    assert res_zero_net.water_balance.actual_irrigation_requirement_m3_per_ha.value == 0.0


def test_missing_effective_rainfall_never_assumes_demand_equals_irrigation():
    # Groundnut demand is 4250 m3/ha; farm has 1000 m3 irrigation, but effective_rainfall is UNKNOWN.
    # Engine must NOT reject INFEASIBLE by equating total demand (4250) with irrigation requirement!
    farm = _make_farm(
        season="PUNCHA",
        planting_month=1,
        soil_type="RED_LOAMY",
        soil_ph=6.4,
        drainage="WELL_DRAINED",
        seasonal_rainfall_mm=650.0,
        area_ha=1.0,
        farmer_min_viable_area_ha=0.5,
        available_water_m3=1000.0,
        effective_rainfall_m3_per_ha=None,
    )
    res = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=farm,
        cost_per_ha_inr=80000.0,
    )
    assert res.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert res.hard_failures == []
    assert res.water_balance.actual_irrigation_requirement_m3_per_ha.value is None
    assert "effective_rainfall_m3_per_ha" in res.missing_inputs


def test_missing_crop_water_requirement_never_assumed_zero():
    # Tapioca has no standardized volumetric water demand constant -> stays None, not 0
    farm = _make_farm(
        soil_type="LATERITE",
        drainage="WELL_DRAINED",
        irrigation_available=False,
        available_water_m3=50.0,
        effective_rainfall_m3_per_ha=None,
        seasonal_rainfall_mm=1200.0,
    )
    res = crop_feasibility_engine.evaluate_crop(
        crop_name="Tapioca",
        farm=farm,
        cost_per_ha_inr=70000.0,
    )
    assert res.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert res.water_balance.total_crop_water_demand_m3_per_ha.value is None
    assert res.water_balance.actual_irrigation_requirement_m3_per_ha.value is None
    assert "total_crop_water_demand_m3_per_ha" in res.missing_inputs
    assert not any(p.constraint_name == "actual_irrigation_water_balance" for p in res.passed_constraints)


def test_optional_unconfigured_constraints_do_not_block_feasible_while_configured_missing_do():
    # 1. Farm with NO configured budget, NO volumetric water cap, and NO duration deadline
    # should still reach FEASIBLE when core agronomy + seasonal climate pass.
    unconfigured_farm = _make_farm(
        omit_budget_object=True,
        available_budget_inr=None,
        available_water_m3=None,
        water_budget_enforced=False,
        effective_rainfall_m3_per_ha=None,
        max_duration_days=None,
    )
    res_unconf = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=unconfigured_farm,
        cost_per_ha_inr=None,
    )
    assert res_unconf.status == FeasibilityStatus.FEASIBLE
    assert "budget_inr" in res_unconf.optional_unconfigured_constraints
    assert "volumetric_water_budget" in res_unconf.optional_unconfigured_constraints

    # 2. Budget configured/enforced WITHOUT INR amount -> CONDITIONALLY_FEASIBLE, never FEASIBLE
    enforced_missing_budget = _make_farm(
        budget_enforced=True,
        available_budget_inr=None,
        available_water_m3=None,
        effective_rainfall_m3_per_ha=None,
    )
    res_enf_missing = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=enforced_missing_budget,
        cost_per_ha_inr=120000.0,
    )
    assert res_enf_missing.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "available_budget_inr" in res_enf_missing.missing_inputs

    # 3. Budget configured with INR amount, but crop cost is missing -> CONDITIONALLY_FEASIBLE
    budget_without_cost = _make_farm(
        available_budget_inr=250000.0,
        available_water_m3=None,
        effective_rainfall_m3_per_ha=None,
    )
    res_no_cost = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=budget_without_cost,
        cost_per_ha_inr=None,
    )
    assert res_no_cost.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "cultivation_cost_per_ha_inr" in res_no_cost.missing_inputs

    # 4. Volumetric water budget configured/enforced WITHOUT farm water volume -> CONDITIONALLY_FEASIBLE
    water_enforced_missing = _make_farm(
        omit_budget_object=True,
        available_water_m3=None,
        water_budget_enforced=True,
    )
    res_water_missing = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=water_enforced_missing,
    )
    assert res_water_missing.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "available_irrigation_water_m3" in res_water_missing.missing_inputs

    # 5. Rainfed farm with positive net irrigation deficit -> CONDITIONALLY_FEASIBLE
    rainfed_deficit = _make_farm(
        omit_budget_object=True,
        season="PUNCHA",
        planting_month=1,
        soil_type="RED_LOAMY",
        soil_ph=6.4,
        drainage="WELL_DRAINED",
        seasonal_rainfall_mm=650.0,
        irrigation_available=False,
        available_water_m3=None,
        effective_rainfall_m3_per_ha=2000.0,  # Groundnut 4250 - 2000 = 2250 m3/ha deficit
    )
    res_deficit = crop_feasibility_engine.evaluate_crop(crop_name="Groundnut", farm=rainfed_deficit)
    assert res_deficit.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert any(c.constraint_name == "actual_irrigation_water_balance" for c in res_deficit.conditional_requirements)


def test_current_weather_vs_seasonal_climate_distinction():
    # Single hot current weather snapshot (43°C) must NOT reject an entire season as INFEASIBLE
    snap_farm = _make_farm(
        soil_type="ALLUVIAL",
        drainage="WELL_DRAINED",
        season="RABI",
        planting_month=11,
        use_seasonal_normal=False,
        seasonal_temperature_c=None,
        seasonal_rainfall_mm=None,
        current_temperature_c=43.0,
        current_rainfall_mm=5.0,
    )
    res_snap = crop_feasibility_engine.evaluate_crop(
        crop_name="Vegetables",
        farm=snap_farm,
        cost_per_ha_inr=90000.0,
    )
    assert res_snap.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert res_snap.hard_failures == []
    assert any(c.constraint_name == "current_weather_temperature_c" for c in res_snap.conditional_requirements)

    # Verified seasonal climate normal outside biological tolerable range (43°C) DOES reject INFEASIBLE
    seasonal_farm = _make_farm(
        soil_type="ALLUVIAL",
        drainage="WELL_DRAINED",
        season="RABI",
        planting_month=11,
        seasonal_temperature_c=43.0,
    )
    res_seasonal = crop_feasibility_engine.evaluate_crop(
        crop_name="Vegetables",
        farm=seasonal_farm,
        cost_per_ha_inr=90000.0,
    )
    assert res_seasonal.status == FeasibilityStatus.INFEASIBLE
    assert any(f.constraint_name == "seasonal_temperature_c" for f in res_seasonal.hard_failures)


def test_recommended_area_is_conditional_while_verified_min_viable_is_hard():
    # 0.05 ha is smaller than Paddy's advisory recommended_min_area_ha (0.10 ha),
    # which must be CONDITIONALLY_FEASIBLE rather than biologically INFEASIBLE
    micro_farm = _make_farm(area_ha=0.05)
    res_rec = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=micro_farm,
        cost_per_ha_inr=120000.0,
    )
    assert res_rec.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert res_rec.hard_failures == []
    assert any(c.constraint_name == "recommended_plot_area_ha" for c in res_rec.conditional_requirements)

    # Verified operational minimum viable area override triggers INFEASIBLE
    res_viable = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=micro_farm,
        cost_per_ha_inr=120000.0,
        min_viable_area_override_ha=0.10,
    )
    assert res_viable.status == FeasibilityStatus.INFEASIBLE
    assert any(f.constraint_name == "min_viable_area_ha" for f in res_viable.hard_failures)


def test_missing_critical_inputs_prevent_unqualified_feasible():
    # Missing soil_ph, cost, or seasonal climate must downgrade to CONDITIONALLY_FEASIBLE, never FEASIBLE or INFEASIBLE
    no_ph_res = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=_make_farm(soil_ph=None),
        cost_per_ha_inr=120000.0,
    )
    assert no_ph_res.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "soil_ph" in no_ph_res.missing_inputs

    no_cost_res = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=_make_farm(),
        cost_per_ha_inr=None,
    )
    assert no_cost_res.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "cultivation_cost_per_ha_inr" in no_cost_res.missing_inputs


def test_hard_agronomic_rejections_and_insufficient_data():
    assert crop_feasibility_engine.evaluate_crop(
        crop_name="Ginger",
        farm=_make_farm(season="PUNCHA", soil_type="RED_LOAMY", drainage="WELL_DRAINED", planting_month=None),
    ).status == FeasibilityStatus.INFEASIBLE

    assert crop_feasibility_engine.evaluate_crop(
        crop_name="Ginger",
        farm=_make_farm(season="VIRIPPU", soil_type="RED_LOAMY", drainage="WATERLOGGED"),
    ).status == FeasibilityStatus.INFEASIBLE

    assert crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=_make_farm(soil_ph=3.8),
    ).status == FeasibilityStatus.INFEASIBLE

    assert crop_feasibility_engine.evaluate_crop(
        crop_name="Banana",
        farm=_make_farm(irrigation_available=False, drainage="MODERATE"),
    ).status == FeasibilityStatus.INFEASIBLE

    assert crop_feasibility_engine.evaluate_crop(
        crop_name="Dragonfruit",
        farm=_make_farm(),
    ).status == FeasibilityStatus.INSUFFICIENT_DATA

    sparse_farm = _make_farm(
        season=None,
        planting_month=None,
        soil_type=None,
        soil_ph=None,
        drainage=None,
        irrigation_available=None,
        use_seasonal_normal=False,
        seasonal_temperature_c=None,
        seasonal_rainfall_mm=None,
    )
    assert crop_feasibility_engine.evaluate_crop(crop_name="Paddy", farm=sparse_farm).status == FeasibilityStatus.INSUFFICIENT_DATA


def test_budget_evaluation_reuses_db_cultivation_cost_records():
    db = SessionLocal()
    try:
        db.add(
            CultivationCostRecord(
                crop="Paddy",
                cost_category="seeds",
                amount=Decimal("40000.00"),
                unit="INR/hectare",
                state="Kerala",
                district="Palakkad",
                effective_date=date(2026, 3, 1),
                source="DES Kerala Test",
                dedupe_key="test_feas_paddy_seed_cost_v2",
            )
        )
        db.commit()

        farm = _make_farm(area_ha=2.0, available_budget_inr=40000.0)
        res = CropFeasibilityEngine().evaluate_crop(crop_name="Paddy", farm=farm, db=db)
        assert res.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
        assert res.feasible_max_area_ha == pytest.approx(1.0, abs=1e-3)
        assert any(c.constraint_name == "budget_inr" for c in res.conditional_requirements)
    finally:
        db.close()


def test_budget_inr_per_ha_scopes_total_vs_cultivated():
    def _farm_with_budget(val: float, unit: CanonicalUnit, scope: ObservationAreaScope) -> FarmProfileSpec:
        base = _make_farm(area_ha=2.0, budget_enforced=True, available_budget_inr=val)
        return base.model_copy(
            update={
                "budget": BudgetConstraint(
                    enforced=True,
                    budget_area_scope=scope,
                    available_budget_inr=_avail(val, unit),
                )
            }
        )

    # 1. PER_TOTAL_FARM_HA: 60,000 INR/ha * 2.0 ha = 120,000 INR covers 2.0 ha * 45,000 INR/ha = 90,000 INR -> FEASIBLE
    res_farm_ok = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=_farm_with_budget(60000.0, CanonicalUnit.INR_PER_HA, ObservationAreaScope.PER_TOTAL_FARM_HA),
        cost_per_ha_inr=45000.0,
    )
    assert res_farm_ok.status == FeasibilityStatus.FEASIBLE
    assert any(p.constraint_name == "budget_inr" and p.observed_value == pytest.approx(120000.0) for p in res_farm_ok.passed_constraints)

    # 2. PER_TOTAL_FARM_HA: 30,000 INR/ha * 2.0 ha = 60,000 INR supports 60,000/45,000 = 1.3333 ha -> CONDITIONALLY_FEASIBLE
    res_farm_partial = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=_farm_with_budget(30000.0, CanonicalUnit.INR_PER_HA, ObservationAreaScope.PER_TOTAL_FARM_HA),
        cost_per_ha_inr=45000.0,
    )
    assert res_farm_partial.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert res_farm_partial.feasible_max_area_ha == pytest.approx(1.3333, abs=1e-3)

    # 3. PER_CULTIVATED_HA: compares per-ha cost directly against allowance without multiplying by farm_area
    res_cult_ok = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=_farm_with_budget(60000.0, CanonicalUnit.INR_PER_HA, ObservationAreaScope.PER_CULTIVATED_HA),
        cost_per_ha_inr=45000.0,
    )
    assert res_cult_ok.status == FeasibilityStatus.FEASIBLE
    assert any(p.constraint_name == "budget_inr" and p.unit == "INR/ha" for p in res_cult_ok.passed_constraints)

    # 4. PER_CULTIVATED_HA positive cap below cost -> portfolio-dependent CONDITIONALLY_FEASIBLE (never INFEASIBLE or FEASIBLE)
    res_cult_portfolio = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=_farm_with_budget(40000.0, CanonicalUnit.INR_PER_HA, ObservationAreaScope.PER_CULTIVATED_HA),
        cost_per_ha_inr=45000.0,
    )
    assert res_cult_portfolio.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert any(
        c.constraint_name == "budget_inr"
        and c.unit == "INR/ha"
        and "Portfolio-dependent" in c.reason
        for c in res_cult_portfolio.conditional_requirements
    )
    assert "budget_inr" in res_cult_portfolio.data_provenance["portfolio_dependent_constraints"]

    # 5. PER_CULTIVATED_HA zero cap -> hard FAIL / INFEASIBLE (cannot be blended meaningfully)
    res_cult_zero = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=_farm_with_budget(0.0, CanonicalUnit.INR_PER_HA, ObservationAreaScope.PER_CULTIVATED_HA),
        cost_per_ha_inr=45000.0,
    )
    assert res_cult_zero.status == FeasibilityStatus.INFEASIBLE
    assert any(f.constraint_name == "budget_inr" and f.unit == "INR/ha" for f in res_cult_zero.hard_failures)

    # 6. UNSPECIFIED scope with INR/ha refuses to assume farm area
    res_unspec = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=_farm_with_budget(60000.0, CanonicalUnit.INR_PER_HA, ObservationAreaScope.UNSPECIFIED),
        cost_per_ha_inr=45000.0,
    )
    assert res_unspec.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "budget_area_scope" in res_unspec.missing_inputs


def test_water_per_cultivated_ha_portfolio_dependent_vs_hard_fail():
    def _farm_with_water(val: float, scope: ObservationAreaScope) -> FarmProfileSpec:
        base = _make_farm(
            season="PUNCHA",
            planting_month=1,
            soil_type="RED_LOAMY",
            soil_ph=6.4,
            drainage="WELL_DRAINED",
            seasonal_rainfall_mm=650.0,
            effective_rainfall_m3_per_ha=2000.0,  # Groundnut net req = 4250 - 2000 = 2250 m3/ha
            water_budget_enforced=True,
            omit_budget_object=True,
        )
        return base.model_copy(
            update={
                "water": base.water.model_copy(
                    update={
                        "water_area_scope": scope,
                        "available_water_m3": _avail(val, CanonicalUnit.CUBIC_METRE_PER_HA),
                    }
                )
            }
        )

    # 1. PER_CULTIVATED_HA above requirement -> FEASIBLE
    res_ok = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=_farm_with_water(3000.0, ObservationAreaScope.PER_CULTIVATED_HA),
        cost_per_ha_inr=50000.0,
    )
    assert res_ok.status == FeasibilityStatus.FEASIBLE

    # 2. PER_CULTIVATED_HA below requirement (> 0) -> portfolio-dependent CONDITIONALLY_FEASIBLE
    res_port = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=_farm_with_water(1500.0, ObservationAreaScope.PER_CULTIVATED_HA),
        cost_per_ha_inr=50000.0,
    )
    assert res_port.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "actual_irrigation_water_balance" in res_port.data_provenance["portfolio_dependent_constraints"]

    # 3. Zero cap remains hard INFEASIBLE
    res_zero = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=_farm_with_water(0.0, ObservationAreaScope.PER_CULTIVATED_HA),
        cost_per_ha_inr=50000.0,
    )
    assert res_zero.status == FeasibilityStatus.INFEASIBLE

    # 4. PER_TOTAL_FARM_HA below full-farm rate (> min_viable) -> partial fixed-pool CONDITIONALLY_FEASIBLE (NOT portfolio-dependent)
    res_farm_scope = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=_farm_with_water(1500.0, ObservationAreaScope.PER_TOTAL_FARM_HA),
        cost_per_ha_inr=50000.0,
    )
    assert res_farm_scope.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert res_farm_scope.feasible_max_area_ha == pytest.approx(1500.0 / 2250.0, abs=1e-3)
    assert res_farm_scope.data_provenance["portfolio_dependent_constraints"] == []


def test_water_per_total_farm_ha_partial_min_viable_and_edge_cases():
    def _build_farm(
        *,
        area_ha: float | None = 1.0,
        irrig_avail: bool | None = True,
        water_val: float | None = 1500.0,
        water_unit: str = CanonicalUnit.CUBIC_METRE_PER_HA.value,
        water_scope: ObservationAreaScope = ObservationAreaScope.PER_TOTAL_FARM_HA,
        min_viable_ha: float | None = 0.1,
    ) -> FarmProfileSpec:
        base = _make_farm(
            area_ha=area_ha or 1.0,
            farmer_min_viable_area_ha=min_viable_ha,
            season="PUNCHA",
            planting_month=1,
            soil_type="RED_LOAMY",
            soil_ph=6.4,
            drainage="WELL_DRAINED",
            seasonal_rainfall_mm=650.0,
            irrigation_available=irrig_avail,
            effective_rainfall_m3_per_ha=2000.0,  # Groundnut net req = 4250 - 2000 = 2250 m3/ha
            water_budget_enforced=True,
            omit_budget_object=True,
        )
        land_obs = (
            _avail(area_ha, CanonicalUnit.HECTARE)
            if area_ha is not None
            else missing_observation(unit=CanonicalUnit.HECTARE)
        )
        water_obs = (
            ProvenanceObservation[float].model_construct(
                value=water_val,
                unit=water_unit,
                source="Test Farmer Input",
                data_quality=DataQuality.FARMER_PROVIDED,
                missing_status=MissingDataStatus.AVAILABLE,
            )
            if water_val is not None
            else missing_observation(unit=water_unit)
        )
        return base.model_copy(
            update={
                "land": base.land.model_copy(update={"total_available_ha": land_obs}),
                "water": base.water.model_copy(
                    update={"water_area_scope": water_scope, "available_water_m3": water_obs}
                ),
            }
        )

    # Test A1: 1 ha farm, 1500 m3/total_farm_ha -> 1500 m3 pool, max area 0.6667 ha, CONDITIONALLY_FEASIBLE, not portfolio-dependent
    res_partial = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=_build_farm(area_ha=1.0, water_val=1500.0, min_viable_ha=0.1),
        cost_per_ha_inr=50000.0,
    )
    assert res_partial.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert res_partial.feasible_max_area_ha == pytest.approx(0.6667, abs=1e-3)
    assert res_partial.hard_failures == []
    assert res_partial.data_provenance["portfolio_dependent_constraints"] == []
    norm_meta = res_partial.data_provenance["water_supply_normalization"]
    assert norm_meta["derived_total_water_m3"] == pytest.approx(1500.0)
    assert norm_meta["water_area_scope"] == ObservationAreaScope.PER_TOTAL_FARM_HA.value

    # Test A2: min_viable_area (0.8 ha) > max feasible area (0.6667 ha) -> INFEASIBLE
    res_too_small = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=_build_farm(area_ha=1.0, water_val=1500.0, min_viable_ha=0.8),
        cost_per_ha_inr=50000.0,
    )
    assert res_too_small.status == FeasibilityStatus.INFEASIBLE
    assert any(f.constraint_name == "actual_irrigation_water_balance" for f in res_too_small.hard_failures)

    # Test F: Missing/conflicting edge cases (no zero-fill, no inferred scope)
    # 1. Missing total farm area with PER_TOTAL_FARM_HA water
    res_no_area = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=_build_farm(area_ha=None, water_val=1500.0),
        cost_per_ha_inr=50000.0,
    )
    assert res_no_area.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "total_available_ha" in res_no_area.missing_inputs

    # 2. Missing irrigation availability
    res_no_irrig = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=_build_farm(area_ha=1.0, irrig_avail=None, water_val=1500.0),
        cost_per_ha_inr=50000.0,
    )
    assert res_no_irrig.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "irrigation_available" in res_no_irrig.missing_inputs

    # 3. Unspecified scope for m3/ha observation -> refuses to infer PER_TOTAL_FARM_HA
    res_unspec = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=_build_farm(area_ha=1.0, water_val=1500.0, water_scope=ObservationAreaScope.UNSPECIFIED),
        cost_per_ha_inr=50000.0,
    )
    assert res_unspec.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "water_area_scope" in res_unspec.missing_inputs

    # 4. Conflicting total-volume m3 unit with PER_TOTAL_FARM_HA scope
    res_conflict = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=_build_farm(area_ha=1.0, water_val=1500.0, water_unit="m3", water_scope=ObservationAreaScope.PER_TOTAL_FARM_HA),
        cost_per_ha_inr=50000.0,
    )
    assert res_conflict.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "water_area_scope" in res_conflict.missing_inputs

    # 5. Zero & negative water allowance
    res_zero_tot = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=_build_farm(area_ha=1.0, water_val=0.0),
        cost_per_ha_inr=50000.0,
    )
    assert res_zero_tot.status == FeasibilityStatus.INFEASIBLE

    res_neg = crop_feasibility_engine.evaluate_crop(
        crop_name="Groundnut",
        farm=_build_farm(area_ha=1.0, water_val=-100.0),
        cost_per_ha_inr=50000.0,
    )
    assert res_neg.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "available_irrigation_water_m3" in res_neg.missing_inputs

    # 6. Missing crop water requirement (Tapioca lacks standardized volumetric water demand) with enforced water
    res_miss_crop_demand = crop_feasibility_engine.evaluate_crop(
        crop_name="Tapioca",
        farm=_build_farm(area_ha=1.0, water_val=1500.0).model_copy(
            update={"season": "VIRIPPU", "planting_month": 5, "soil_type": "LATERITE", "drainage": "WELL_DRAINED", "soil_ph": 6.0}
        ),
        cost_per_ha_inr=70000.0,
    )
    assert res_miss_crop_demand.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "total_crop_water_demand_m3_per_ha" in res_miss_crop_demand.missing_inputs


@pytest.mark.parametrize("texture", ["LOAM", "LOAMY"])
def test_banana_accepts_generic_loam_without_waiving_irrigation(texture):
    from app.services.agricultural_data_service import KERALA_PALAKKAD_CROP_CATALOG

    banana = KERALA_PALAKKAD_CROP_CATALOG["banana"]
    assert texture in banana.tolerable_soils
    assert banana.irrigation_essential
