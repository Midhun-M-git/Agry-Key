"""Unit tests for Phase 2 Milestone 1: Canonical Units, Provenance, and Regional Crop Metadata."""

from datetime import date
import math
import pytest

from app.intelligence.constants import DataQuality
from app.intelligence.decision import (
    BudgetConstraint,
    CanonicalUnit,
    CropCatalogAdapter,
    CropSeasonSpec,
    LandAvailability,
    MissingDataStatus,
    ProvenanceObservation,
    ReferenceVerificationStatus,
    UnitConversionError,
    area_to_hectares,
    cost_to_inr_per_ha,
    crop_catalog_adapter,
    duration_to_days,
    hectares_to_acres,
    mass_to_tonnes,
    millimetres_to_m3_per_ha,
    missing_observation,
    price_to_inr_per_tonne,
    water_to_m3,
    yield_to_tonnes_per_ha,
)


def test_area_conversions_between_acres_cents_and_hectares():
    assert area_to_hectares(2.4710538, "acres") == pytest.approx(1.0, abs=1e-5)
    assert area_to_hectares(1.5, "ha") == 1.5
    assert area_to_hectares(100, "cents") == pytest.approx(0.404686, abs=1e-5)
    assert hectares_to_acres(1.0) == pytest.approx(2.4710538, abs=1e-5)


def test_water_unit_conversions_and_missing_area_guard():
    assert millimetres_to_m3_per_ha(100) == 1000.0
    assert water_to_m3(2500, "m3") == 2500.0
    assert water_to_m3(5000, "liters") == 5.0
    assert water_to_m3(100, "mm", area_ha=2.0) == 2000.0
    with pytest.raises(UnitConversionError):
        water_to_m3(100, "mm")


def test_yield_mass_price_cost_and_duration_conversions():
    assert yield_to_tonnes_per_ha(10.0, "quintal/acre") == pytest.approx(2.471054, abs=1e-5)
    assert yield_to_tonnes_per_ha(2500.0, "kg/ha") == 2.5
    assert mass_to_tonnes(25, "quintal") == 2.5
    assert mass_to_tonnes(1500, "kg") == 1.5

    assert price_to_inr_per_tonne(2800.0, "quintal") == 28000.0
    assert price_to_inr_per_tonne(35.0, "kg") == 35000.0
    assert price_to_inr_per_tonne(45000.0, "INR/tonne") == 45000.0

    assert cost_to_inr_per_ha(50000.0, "INR/acre") == pytest.approx(123552.69, abs=0.01)
    assert cost_to_inr_per_ha(100000.0, "INR", area_ha=2.0) == 50000.0

    assert duration_to_days(120, "days") == 120
    assert duration_to_days(3, "months") == 90
    assert duration_to_days(2, "weeks") == 14


def test_unit_conversions_reject_incompatible_and_invalid_values():
    with pytest.raises(UnitConversionError):
        price_to_inr_per_tonne(32.0, "piece")
    with pytest.raises(UnitConversionError):
        yield_to_tonnes_per_ha(8000, "nuts/ha")
    with pytest.raises(UnitConversionError):
        cost_to_inr_per_ha(10000.0, "INR")  # Missing area_ha for total INR
    with pytest.raises(UnitConversionError):
        area_to_hectares(0, "ha")
    with pytest.raises(UnitConversionError):
        area_to_hectares(-1.0, "ha")
    with pytest.raises(UnitConversionError):
        price_to_inr_per_tonne(float("nan"), "kg")
    with pytest.raises(UnitConversionError):
        water_to_m3(float("inf"), "m3")
    with pytest.raises(UnitConversionError):
        mass_to_tonnes(True, "kg")  # type: ignore[arg-type]


def test_provenance_observation_enforces_missing_vs_available_consistency():
    obs = ProvenanceObservation[float](
        value=2.85,
        unit=CanonicalUnit.TONNE_PER_HA.value,
        source="DES Kerala",
        region="Palakkad, Kerala",
        applicable_season="VIRIPPU",
        observation_date=date(2026, 3, 25),
        data_quality=DataQuality.HISTORICAL,
        missing_status=MissingDataStatus.AVAILABLE,
    )
    assert obs.is_available is True

    miss = missing_observation(
        unit=CanonicalUnit.CUBIC_METRE_PER_HA,
        missing_status=MissingDataStatus.UNVERIFIED_IN_LITERATURE,
        region="Kerala",
    )
    assert miss.value is None
    assert miss.is_available is False

    # Cannot mark None as AVAILABLE or concrete value as NOT_PROVIDED
    with pytest.raises(ValueError):
        ProvenanceObservation[float](
            value=None,
            unit="t/ha",
            missing_status=MissingDataStatus.AVAILABLE,
        )
    with pytest.raises(ValueError):
        ProvenanceObservation[float](
            value=0.0,
            unit="t/ha",
            missing_status=MissingDataStatus.NOT_PROVIDED,
        )
    with pytest.raises(ValueError):
        ProvenanceObservation[float](
            value=math.nan,
            unit="t/ha",
            missing_status=MissingDataStatus.AVAILABLE,
        )


def test_farm_domain_validators():
    with pytest.raises(ValueError):
        LandAvailability(
            total_available_ha=ProvenanceObservation[float](
                value=0.0,
                unit="ha",
                missing_status=MissingDataStatus.AVAILABLE,
            )
        )
    with pytest.raises(ValueError):
        BudgetConstraint(
            available_budget_inr=ProvenanceObservation[float](
                value=-500.0,
                unit="INR",
                missing_status=MissingDataStatus.AVAILABLE,
            )
        )
    with pytest.raises(ValueError):
        CropSeasonSpec(
            season_name="VIRIPPU",
            suitability_tier="PRIMARY",
            planting_months=(0, 13),
            source="KAU",
        )


def test_catalog_adapter_reuses_catalog_and_keeps_unknowns_explicit():
    crops = crop_catalog_adapter.list_canonical_crops(state="Kerala", district="Palakkad")
    by_id = {c.crop_id: c for c in crops}
    assert set(by_id.keys()) == {"paddy", "banana", "coconut", "groundnut", "vegetables", "tapioca", "ginger"}

    # Paddy has verified duration range and min/max water bounds from KAU (900-2500 mm)
    paddy = by_id["paddy"]
    assert paddy.agronomic_requirements.duration_days.value == 120
    assert paddy.agronomic_requirements.duration_days_min == 90
    assert paddy.agronomic_requirements.duration_days_max == 150
    assert paddy.agronomic_requirements.water_requirement.min_water_m3_per_ha == 9000.0
    assert paddy.agronomic_requirements.water_requirement.max_water_m3_per_ha == 25000.0
    assert paddy.expected_yield.expected_yield_t_ha.value == 2.85
    assert paddy.agronomic_requirements.min_viable_area_ha.is_available is False
    assert paddy.agronomic_requirements.recommended_min_area_ha.value == 0.10

    # Groundnut has verified ICAR/KAU volumetric water range (400-450 mm -> 4250 m3/ha midpoint)
    groundnut = by_id["groundnut"]
    gn_water = groundnut.agronomic_requirements.water_requirement.total_crop_water_demand_m3_per_ha
    assert gn_water.value == 4250.0
    assert gn_water.unit == "m3/ha"
    assert gn_water.original_unit == "mm"
    assert "400" in str(gn_water.original_value)
    assert "mm * 10" in (gn_water.conversion_method or "").lower() or "1 mm" in (gn_water.conversion_method or "").lower()
    assert gn_water.source_metadata is not None
    assert gn_water.source_metadata.document_title
    assert gn_water.source_metadata.page_number is None  # Never fabricates unverified page numbers
    assert gn_water.source_metadata.verification_status == ReferenceVerificationStatus.DOCUMENT_VERIFIED_PAGE_UNVERIFIED

    # Composite Vegetables & perennial Coconut must NOT have fabricated duration/water/tonnage
    veg = by_id["vegetables"]
    assert veg.agronomic_requirements.is_composite_group is True
    assert veg.agronomic_requirements.duration_days.value is None
    assert veg.agronomic_requirements.duration_days.missing_status == MissingDataStatus.COMPOSITE_UNSPECIFIED
    assert veg.agronomic_requirements.water_requirement.water_requirement_m3_per_ha.value is None

    coconut = by_id["coconut"]
    assert coconut.agronomic_requirements.is_perennial is True
    assert coconut.agronomic_requirements.duration_days.value is None
    assert coconut.expected_yield.expected_yield_t_ha.value is None
    assert coconut.expected_yield.expected_yield_t_ha.missing_status == MissingDataStatus.UNIT_INCOMPATIBLE

    # Regional applicability guard
    assert CropCatalogAdapter.is_region_verified("Kerala") is True
    assert CropCatalogAdapter.is_region_verified("Tamil Nadu") is False
