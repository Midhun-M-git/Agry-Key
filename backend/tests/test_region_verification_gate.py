"""Acceptance tests for Task 1: Unverified-region fail-closed gate across feasibility, ranking, and allocation."""

from decimal import Decimal
import pytest

from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality
from app.intelligence.decision import (
    CanonicalUnit,
    ClimateObservationScope,
    ClimateWindowInput,
    FarmProfileSpec,
    FeasibilityStatus,
    LandAvailability,
    MissingDataStatus,
    ProvenanceObservation,
    WaterAvailability,
    crop_feasibility_engine,
    farm_allocation_engine,
    mcda_crop_ranking_engine,
)
from app.models.economics import CropSuitability


def _avail(val, unit: CanonicalUnit | str) -> ProvenanceObservation:
    u = unit.value if isinstance(unit, CanonicalUnit) else unit
    return ProvenanceObservation(
        value=val,
        unit=u,
        source="Test Farmer Input",
        data_quality=DataQuality.FARMER_PROVIDED,
        missing_status=MissingDataStatus.AVAILABLE,
    )


def _make_farm(*, state: str, district: str) -> FarmProfileSpec:
    return FarmProfileSpec(
        state=state,
        district=district,
        season="VIRIPPU",
        planting_month=5,
        land=LandAvailability(total_available_ha=_avail(1.5, CanonicalUnit.HECTARE)),
        water=WaterAvailability(
            irrigation_available=_avail(True, "bool"),
            water_source="Canal",
        ),
        soil_type="ALLUVIAL",
        soil_ph=6.0,
        drainage="MODERATE",
        seasonal_climate_normal=ClimateWindowInput(
            scope=ClimateObservationScope.HISTORICAL_SEASONAL_NORMAL,
            temperature_c=27.0,
            rainfall_mm=1500.0,
            humidity_pct=78.0,
            period_label="Kharif normal",
            source="Test IMD Normal",
        ),
    )


def test_unverified_tamil_nadu_blocked_in_feasibility_ranking_and_allocation():
    db = SessionLocal()
    try:
        farm = _make_farm(state="Tamil Nadu", district="Coimbatore")
        feas = crop_feasibility_engine.evaluate_crop(crop_name="Paddy", farm=farm, db=db)

        assert feas.status == FeasibilityStatus.INSUFFICIENT_DATA
        assert feas.region_verification == "UNVERIFIED"
        assert "Coimbatore" in feas.region
        assert "Tamil Nadu" in feas.region
        assert "regional_crop_validation" in feas.missing_inputs
        assert any("Tamil Nadu" in r for r in feas.reasons)
        # Must fail closed before evaluating Kerala parameters
        assert feas.passed_constraints == []
        assert feas.hard_failures == []
        assert feas.conditional_requirements == []
        assert feas.suitability_score is None

        ranking = mcda_crop_ranking_engine.rank_crops(
            farm=farm,
            crops=["Paddy", "Banana", "Coconut"],
            farmer_costs_by_crop={"Paddy": [{"category": "seeds", "amount": 35000.0, "unit": "INR/hectare"}]},
            farmer_prices_by_crop={"Paddy": {"price": 2800.0, "unit": "quintal"}},
            db=db,
        )
        assert ranking.primary_ranked_crops == []
        assert ranking.conditional_ranked_crops == []
        assert len(ranking.excluded_crops) == 3
        assert all(ex.feasibility.region_verification == "UNVERIFIED" for ex in ranking.excluded_crops)

        alloc = farm_allocation_engine.allocate_land(
            farm=farm,
            crops=["Paddy", "Banana"],
            farmer_costs_by_crop={"Paddy": [{"category": "seeds", "amount": 35000.0, "unit": "INR/hectare"}]},
            farmer_prices_by_crop={"Paddy": {"price": 2800.0, "unit": "quintal"}},
            db=db,
        )
        assert alloc.crop_allocations == []
        assert all(ex.feasibility_status == FeasibilityStatus.INSUFFICIENT_DATA.value for ex in alloc.excluded_crops)
    finally:
        db.close()


def test_verified_palakkad_kerala_preserved():
    db = SessionLocal()
    try:
        farm = _make_farm(state="Kerala", district="Palakkad")
        feas = crop_feasibility_engine.evaluate_crop(crop_name="Paddy", farm=farm, db=db)

        assert feas.region_verification == "VERIFIED"
        assert feas.region == "Palakkad, Kerala"
        assert feas.status == FeasibilityStatus.FEASIBLE
    finally:
        db.close()


def test_db_suitability_row_escape_hatch_verifies_tamil_nadu_for_that_crop():
    db = SessionLocal()
    row = CropSuitability(
        crop_name="Paddy",
        state="Tamil Nadu",
        district="Coimbatore",
        soil_type="ALLUVIAL",
        water_source="Canal",
        min_ph=Decimal("5.5"),
        max_ph=Decimal("7.5"),
        growing_season="VIRIPPU",
        source_reference="TNAU Crop Production Guide",
    )
    db.add(row)
    db.commit()
    try:
        farm = _make_farm(state="Tamil Nadu", district="Coimbatore")
        feas_paddy = crop_feasibility_engine.evaluate_crop(crop_name="Paddy", farm=farm, db=db)
        feas_banana = crop_feasibility_engine.evaluate_crop(crop_name="Banana", farm=farm, db=db)

        assert feas_paddy.region_verification == "VERIFIED"
        assert "regional_crop_validation" not in feas_paddy.missing_inputs
        assert feas_paddy.status != FeasibilityStatus.INSUFFICIENT_DATA

        # Crop without a DB row remains unverified
        assert feas_banana.region_verification == "UNVERIFIED"
        assert feas_banana.status == FeasibilityStatus.INSUFFICIENT_DATA
    finally:
        db.delete(row)
        db.commit()
        db.close()
