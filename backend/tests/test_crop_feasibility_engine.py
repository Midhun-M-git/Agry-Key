"""Unit tests for Phase 2 Milestone 2: Deterministic Crop Feasibility Engine."""

from datetime import date
from decimal import Decimal
import pytest

from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality
from app.intelligence.decision import (
    BudgetConstraint,
    CanonicalUnit,
    CropFeasibilityEngine,
    FarmProfileSpec,
    FeasibilityStatus,
    LandAvailability,
    MissingDataStatus,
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
    soil_type: str | None = "ALLUVIAL",
    soil_ph: float | None = 6.0,
    drainage: str | None = "MODERATE",
    irrigation_available: bool | None = True,
    available_water_m3: float | None = None,
    available_budget_inr: float | None = None,
    temperature_c: float | None = 28.0,
    rainfall_mm: float | None = 1400.0,
) -> FarmProfileSpec:
    water_obs = (
        _avail(available_water_m3, CanonicalUnit.CUBIC_METRE)
        if available_water_m3 is not None
        else missing_observation(unit=CanonicalUnit.CUBIC_METRE)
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
    return FarmProfileSpec(
        state=state,
        district=district,
        season=season,
        planting_month=planting_month,
        max_duration_days=max_duration_days,
        land=LandAvailability(total_available_ha=_avail(area_ha, CanonicalUnit.HECTARE)),
        water=WaterAvailability(irrigation_available=irrig_obs, available_water_m3=water_obs),
        budget=BudgetConstraint(available_budget_inr=budget_obs),
        soil_type=soil_type,
        soil_ph=soil_ph,
        drainage=drainage,
        temperature_c=temperature_c,
        rainfall_mm=rainfall_mm,
    )


def test_ideal_paddy_conditions_return_feasible():
    farm = _make_farm(
        area_ha=1.5,
        available_water_m3=25000.0,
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
    assert res.suitability_score is not None and res.suitability_score >= 70.0


def test_secondary_season_and_manageable_soil_return_conditionally_feasible():
    farm = _make_farm(
        season="PUNCHA",
        planting_month=12,
        soil_type="LATERITE",
        soil_ph=5.1,  # tolerable (>=4.8) but below optimal 5.5
    )
    res = crop_feasibility_engine.evaluate_crop(crop_name="Paddy", farm=farm)
    assert res.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert res.hard_failures == []
    cond_names = {c.constraint_name for c in res.conditional_requirements}
    assert {"growing_season", "soil_type", "soil_ph"}.issubset(cond_names)
    assert any("lime" in r.lower() or "pH" in r for r in res.reasons)


def test_hard_agronomic_rejections_return_infeasible():
    # 1. Wrong season for Ginger
    res_season = crop_feasibility_engine.evaluate_crop(
        crop_name="Ginger",
        farm=_make_farm(season="PUNCHA", soil_type="RED_LOAMY", drainage="WELL_DRAINED", planting_month=None),
    )
    assert res_season.status == FeasibilityStatus.INFEASIBLE
    assert any(f.constraint_name == "growing_season" for f in res_season.hard_failures)

    # 2. Waterlogged soil fatal to Ginger
    res_drain = crop_feasibility_engine.evaluate_crop(
        crop_name="Ginger",
        farm=_make_farm(season="VIRIPPU", soil_type="RED_LOAMY", drainage="WATERLOGGED"),
    )
    assert res_drain.status == FeasibilityStatus.INFEASIBLE
    assert any(f.constraint_name == "soil_drainage" for f in res_drain.hard_failures)

    # 3. Soil pH outside biological tolerable bounds
    res_ph = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=_make_farm(soil_ph=3.8),
    )
    assert res_ph.status == FeasibilityStatus.INFEASIBLE
    assert any(f.constraint_name == "soil_ph" for f in res_ph.hard_failures)

    # 4. Rainfed plot rejected for irrigation-essential Banana
    res_irrig = crop_feasibility_engine.evaluate_crop(
        crop_name="Banana",
        farm=_make_farm(irrigation_available=False, drainage="MODERATE"),
    )
    assert res_irrig.status == FeasibilityStatus.INFEASIBLE
    assert any(f.constraint_name == "irrigation_essential" for f in res_irrig.hard_failures)

    # 5. Incompatible temperature
    res_temp = crop_feasibility_engine.evaluate_crop(
        crop_name="Vegetables",
        farm=_make_farm(season="RABI", soil_type="ALLUVIAL", drainage="WELL_DRAINED", temperature_c=42.0),
    )
    assert res_temp.status == FeasibilityStatus.INFEASIBLE
    assert any(f.constraint_name == "temperature_c" for f in res_temp.hard_failures)


def test_missing_soil_ph_and_missing_crop_water_never_reject_or_assume_zero():
    # Missing soil_ph for Paddy -> NOT rejected; reported in missing_inputs
    farm_no_ph = _make_farm(soil_ph=None)
    res_paddy = crop_feasibility_engine.evaluate_crop(crop_name="Paddy", farm=farm_no_ph)
    assert res_paddy.status == FeasibilityStatus.FEASIBLE
    assert "soil_ph" in res_paddy.missing_inputs
    assert not any(f.constraint_name == "soil_ph" for f in res_paddy.hard_failures)

    # Tapioca lacks volumetric m3/ha in literature -> providing tight water budget must NOT assume 0 m3/ha
    farm_tapioca = _make_farm(
        soil_type="LATERITE",
        drainage="WELL_DRAINED",
        irrigation_available=False,
        available_water_m3=50.0,
        rainfall_mm=1200.0,
    )
    res_tapioca = crop_feasibility_engine.evaluate_crop(crop_name="Tapioca", farm=farm_tapioca)
    assert res_tapioca.status == FeasibilityStatus.FEASIBLE
    assert "crop_water_m3_per_ha" in res_tapioca.missing_inputs
    assert not any(p.constraint_name == "volumetric_water_budget" for p in res_tapioca.passed_constraints)


def test_insufficient_data_for_unknown_crop_or_sparse_context():
    res_unknown = crop_feasibility_engine.evaluate_crop(
        crop_name="Dragonfruit",
        farm=_make_farm(),
    )
    assert res_unknown.status == FeasibilityStatus.INSUFFICIENT_DATA

    sparse_farm = _make_farm(
        season=None,
        planting_month=None,
        soil_type=None,
        soil_ph=None,
        drainage=None,
        irrigation_available=None,
        temperature_c=None,
        rainfall_mm=None,
    )
    res_sparse = crop_feasibility_engine.evaluate_crop(crop_name="Paddy", farm=sparse_farm)
    assert res_sparse.status == FeasibilityStatus.INSUFFICIENT_DATA


def test_duration_land_water_and_budget_constraints():
    # Duration: 100-day window -> Banana (330-450d) INFEASIBLE, Paddy (90-150d) CONDITIONALLY_FEASIBLE
    short_window_farm = _make_farm(max_duration_days=100, soil_type="ALLUVIAL", drainage="MODERATE")
    res_banana = crop_feasibility_engine.evaluate_crop(crop_name="Banana", farm=short_window_farm)
    assert res_banana.status == FeasibilityStatus.INFEASIBLE
    assert any(f.constraint_name == "cultivation_duration_days" for f in res_banana.hard_failures)

    res_paddy_dur = crop_feasibility_engine.evaluate_crop(crop_name="Paddy", farm=short_window_farm)
    assert res_paddy_dur.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert any(c.constraint_name == "cultivation_duration_days" for c in res_paddy_dur.conditional_requirements)

    # Land below min_recommended_area_ha (Paddy min = 0.10 ha)
    tiny_farm = _make_farm(area_ha=0.05)
    assert crop_feasibility_engine.evaluate_crop(crop_name="Paddy", farm=tiny_farm).status == FeasibilityStatus.INFEASIBLE

    # Volumetric water cap on Groundnut (verified 4250 m3/ha): 2125 m3 caps 1.0 ha to 0.5 ha
    water_tight = _make_farm(
        season="PUNCHA",
        planting_month=1,
        soil_type="RED_LOAMY",
        soil_ph=6.5,
        drainage="WELL_DRAINED",
        rainfall_mm=700.0,
        area_ha=1.0,
        available_water_m3=2125.0,
    )
    res_gn = crop_feasibility_engine.evaluate_crop(crop_name="Groundnut", farm=water_tight)
    assert res_gn.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert res_gn.feasible_max_area_ha == pytest.approx(0.5, abs=1e-4)

    # Budget below min viable area cost -> INFEASIBLE
    poor_budget = _make_farm(area_ha=1.0, available_budget_inr=5000.0)
    res_budget = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=poor_budget,
        cost_per_ha_inr=100000.0,  # 0.10 ha * 100k = 10,000 > 5,000
    )
    assert res_budget.status == FeasibilityStatus.INFEASIBLE
    assert any(f.constraint_name == "budget_inr" for f in res_budget.hard_failures)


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
                dedupe_key="test_feas_paddy_seed_cost_1",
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


def test_evaluate_all_crops_returns_distinct_statuses():
    farm = _make_farm(
        season="PUNCHA",
        planting_month=12,
        soil_type="RED_LOAMY",
        soil_ph=6.4,
        drainage="WELL_DRAINED",
        rainfall_mm=650.0,
        area_ha=1.0,
        available_water_m3=12000.0,
    )
    results = crop_feasibility_engine.evaluate_all_crops(farm=farm)
    by_id = {r.crop_id: r.status for r in results}
    assert by_id["ginger"] == FeasibilityStatus.INFEASIBLE  # PUNCHA incompatible with Ginger
    assert by_id["paddy"] == FeasibilityStatus.CONDITIONALLY_FEASIBLE  # Secondary season & tolerable soil
    assert by_id["groundnut"] == FeasibilityStatus.FEASIBLE  # Primary PUNCHA, preferred soil/pH/drainage/water
    assert len(results) == 7
