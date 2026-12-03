"""Comprehensive tests for Phase 3: Crop Suitability Assessment & Regional Yield Estimation.

All synthetic soil/climate fixtures are explicitly labeled as test fixtures and never
presented as live field observations.
"""

from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.models.economics import CropCost
from app.services.crop_suitability_service import (
    MISSING_FACTOR_SCORE,
    SuitabilityWeights,
    crop_suitability_service,
)
from app.services.yield_estimation_service import yield_estimation_service

client = TestClient(app)


# Synthetic Palakkad test fixtures (not live farm measurements)
PALAKKAD_ALLUVIAL_VIRIPPU_FIXTURE = {
    "state": "Kerala",
    "district": "Palakkad",
    "taluk": "Palakkad",
    "season": "VIRIPPU",
    "soil_type": "ALLUVIAL",
    "soil_ph": 6.1,
    "nitrogen_kg_ha": 320.0,
    "phosphorus_kg_ha": 22.0,
    "potassium_kg_ha": 220.0,
    "organic_carbon_pct": 0.72,
    "drainage": "MODERATE",
    "irrigation_available": True,
    "rainfall_mm": 1550.0,
    "temperature_c": 27.5,
    "humidity_pct": 78.0,
    "area_ha": 2.0,
}


def test_soil_suitability_palakkad_profiles():
    """1. Verifies soil compatibility differentiation across Palakkad crops."""
    # Alluvial soil matches Paddy strongly, while Chittur black cotton matches Groundnut better than Hill Soil
    res_alluvial = crop_suitability_service.assess_all(**PALAKKAD_ALLUVIAL_VIRIPPU_FIXTURE)
    by_id = {a["crop_id"]: a for a in res_alluvial["assessments"]}
    assert by_id["paddy"]["factor_scores"]["soil_type"]["score"] == 100.0
    assert by_id["banana"]["factor_scores"]["soil_type"]["score"] == 100.0

    # Black cotton dry/well-drained soil for Groundnut vs Ginger (suboptimal in Black Cotton)
    res_chittur = crop_suitability_service.assess_all(
        state="Kerala",
        district="Palakkad",
        soil_type="BLACK_COTTON_SOIL",
        drainage="WELL_DRAINED",
        irrigation_available=False,
        season="PUNCHA",
    )
    by_chittur = {a["crop_id"]: a for a in res_chittur["assessments"]}
    assert by_chittur["groundnut"]["factor_scores"]["soil_type"]["score"] == 100.0
    assert by_chittur["ginger"]["factor_scores"]["soil_type"]["score"] < by_chittur["groundnut"]["factor_scores"]["soil_type"]["score"]


def test_ph_compatibility_and_acidity_guidance():
    """2. Verifies pH optimal scoring, linear decay, and KAU acidity advisories."""
    # Optimal pH 6.0 vs strongly acidic pH 4.5 for Paddy & Groundnut
    res_opt = crop_suitability_service.assess_all(crop="Groundnut", soil_ph=6.5)
    res_acid = crop_suitability_service.assess_all(crop="Groundnut", soil_ph=4.5)

    opt_ph = res_opt["assessments"][0]["factor_scores"]["soil_ph"]["score"]
    acid_ph = res_acid["assessments"][0]["factor_scores"]["soil_ph"]["score"]
    assert opt_ph == 100.0
    assert acid_ph < 50.0
    assert any("lime" in msg.lower() for msg in res_acid["assessments"][0]["negative_factors"])


def test_nutrient_compatibility_icar_shc_thresholds():
    """3. Verifies ICAR SHC critical thresholds and partial vs complete nutrient scoring."""
    # High-demand Banana with low N/P/K/OC should score poorly vs balanced fertility
    low_fert = crop_suitability_service.assess_all(
        crop="Banana",
        nitrogen_kg_ha=140.0,
        phosphorus_kg_ha=6.0,
        potassium_kg_ha=80.0,
        organic_carbon_pct=0.35,
    )["assessments"][0]

    high_fert = crop_suitability_service.assess_all(
        crop="Banana",
        nitrogen_kg_ha=580.0,
        phosphorus_kg_ha=30.0,
        potassium_kg_ha=300.0,
        organic_carbon_pct=0.85,
    )["assessments"][0]

    assert low_fert["factor_scores"]["nutrients"]["score"] == 45.0
    assert high_fert["factor_scores"]["nutrients"]["score"] == 100.0

    # Partial N-only input must NOT receive 100 (missing P, K, OC default to conservative baseline)
    partial_fert = crop_suitability_service.assess_all(
        crop="Banana",
        nitrogen_kg_ha=600.0,
    )["assessments"][0]
    assert partial_fert["factor_scores"]["nutrients"]["status"] == "PARTIAL"
    assert partial_fert["factor_scores"]["nutrients"]["score"] < 100.0
    assert "phosphorus_kg_ha" in partial_fert["missing_inputs"]


def test_water_availability_and_drainage_compatibility():
    """4. Verifies irrigation requirement vs rainfed risk and drainage constraints (Ginger waterlogging)."""
    ginger_poor = crop_suitability_service.assess_all(
        crop="Ginger",
        drainage="POOR",
        irrigation_available=False,
    )["assessments"][0]

    ginger_good = crop_suitability_service.assess_all(
        crop="Ginger",
        drainage="WELL_DRAINED",
        irrigation_available=True,
    )["assessments"][0]

    paddy_rainfed = crop_suitability_service.assess_all(
        crop="Paddy",
        drainage="MODERATE",
        irrigation_available=False,
    )["assessments"][0]

    assert ginger_poor["factor_scores"]["water_availability"]["score"] < 55.0
    assert ginger_good["factor_scores"]["water_availability"]["score"] == 100.0
    assert paddy_rainfed["factor_scores"]["water_availability"]["score"] < 70.0


def test_seasonal_suitability_palakkad_seasons():
    """5. Verifies Kerala cropping seasons (Virippu, Mundakan, Puncha) score accurately."""
    paddy_virippu = crop_suitability_service.assess_all(crop="Paddy", season="VIRIPPU")["assessments"][0]
    paddy_puncha = crop_suitability_service.assess_all(crop="Paddy", season="PUNCHA")["assessments"][0]
    groundnut_puncha = crop_suitability_service.assess_all(crop="Groundnut", season="PUNCHA")["assessments"][0]
    ginger_puncha = crop_suitability_service.assess_all(crop="Ginger", season="PUNCHA")["assessments"][0]

    assert paddy_virippu["factor_scores"]["season"]["score"] == 100.0
    assert paddy_puncha["factor_scores"]["season"]["score"] == 68.0
    assert groundnut_puncha["factor_scores"]["season"]["score"] == 100.0
    assert ginger_puncha["factor_scores"]["season"]["score"] == 30.0


def test_missing_inputs_never_get_perfect_score_and_confidence_scales():
    """6 & 9. Missing data must never receive 100 and must downgrade confidence."""
    sparse = crop_suitability_service.assess_all(crop="Paddy")["assessments"][0]
    assert sparse["confidence_level"] == "INSUFFICIENT"
    assert sparse["evidence_coverage_pct"] == 0.0
    assert sparse["suitability_score"] == MISSING_FACTOR_SCORE
    assert all(f["score"] == MISSING_FACTOR_SCORE and f["is_missing"] for f in sparse["factor_scores"].values())
    assert len(sparse["missing_inputs"]) == 13

    medium = crop_suitability_service.assess_all(
        crop="Paddy",
        soil_type="ALLUVIAL",
        soil_ph=6.0,
        irrigation_available=True,
        drainage="MODERATE",
    )["assessments"][0]
    assert medium["confidence_level"] == "MEDIUM"

    full = crop_suitability_service.assess_all(crop="Paddy", **PALAKKAD_ALLUVIAL_VIRIPPU_FIXTURE)["assessments"][0]
    assert full["confidence_level"] == "HIGH"
    assert full["evidence_coverage_pct"] == 100.0
    assert full["suitability_score"] > 90.0


def test_configurable_weights_validation_and_custom_weighting():
    """Verifies weights are configurable and reject negative or zero configurations."""
    with pytest.raises(ValueError):
        SuitabilityWeights(soil_type=-0.1).normalized()
    with pytest.raises(ValueError):
        SuitabilityWeights(0, 0, 0, 0, 0, 0, 0).normalized()

    pH_heavy = SuitabilityWeights(
        soil_type=0.05, soil_ph=0.70, nutrients=0.05, water_availability=0.05,
        rainfall=0.05, temperature=0.05, season=0.05,
    )
    bad_ph_res = crop_suitability_service.assess_all(
        crop="Banana", soil_type="ALLUVIAL", soil_ph=3.8, weights=pH_heavy
    )["assessments"][0]
    assert bad_ph_res["suitability_score"] < 40.0


def test_yield_estimation_separation_adjustments_and_insufficient_cases():
    """7 & 8. Verifies Regional Baseline × Adjustment Factors, tonnes/ha & total tonnes, DB override, and Coconut/unknown limits."""
    # A. Well-observed Palakkad Paddy estimate (2.0 ha)
    est_good = yield_estimation_service.estimate_crop_yield("Paddy", **PALAKKAD_ALLUVIAL_VIRIPPU_FIXTURE)
    assert est_good["status"] == "estimated"
    assert est_good["yield_unit"] == "tonnes/hectare"
    assert est_good["total_production_unit"] == "tonnes"
    assert est_good["confidence_level"] == "HIGH"
    assert est_good["expected_yield_range"]["expected"] != est_good["suitability_score"]
    assert est_good["expected_yield_range"]["min"] <= est_good["expected_yield_range"]["expected"] <= est_good["expected_yield_range"]["max"]
    assert est_good["total_expected_production"]["expected"] == round(
        est_good["expected_yield_range"]["expected"] * 2.0, 2
    )

    # B. Stressed rainfed off-season Paddy reduces expected yield vs optimal conditions
    est_stressed = yield_estimation_service.estimate_crop_yield(
        "Paddy",
        state="Kerala",
        district="Palakkad",
        soil_type="RED_LOAMY",
        soil_ph=4.6,
        drainage="WELL_DRAINED",
        irrigation_available=False,
        season="PUNCHA",
        rainfall_mm=500.0,
        temperature_c=36.0,
        area_ha=2.0,
    )
    assert est_stressed["combined_adjustment_multiplier"] < est_good["combined_adjustment_multiplier"]
    assert est_stressed["expected_yield_range"]["expected"] < est_good["expected_yield_range"]["expected"]
    assert len(est_stressed["limiting_factors"]) >= 2

    # C. Sparse inputs mark yield LOW confidence and use neutral 1.00x for missing factors
    est_sparse = yield_estimation_service.estimate_crop_yield("Tapioca", state="Kerala", district="Palakkad")
    assert est_sparse["confidence_level"] == "LOW"
    assert est_sparse["combined_adjustment_multiplier"] == 1.0
    assert est_sparse["total_expected_production"] is None
    assert "area_ha" in est_sparse["missing_inputs"]

    # D. Coconut DES nuts/ha unit gap refuses to fabricate tonnes/ha
    est_coconut = yield_estimation_service.estimate_crop_yield("Coconut", state="Kerala", district="Palakkad")
    assert est_coconut["status"] == "insufficient_yield_unit_data"
    assert est_coconut["expected_yield_range"] is None
    assert est_coconut["confidence_level"] == "LOW"

    # E. Unsupported crop fails closed
    est_unknown = yield_estimation_service.estimate_crop_yield("Saffron", state="Kerala", district="Palakkad")
    assert est_unknown["status"] == "insufficient_data"
    assert est_unknown["confidence_level"] == "INSUFFICIENT"
    assert est_unknown["expected_yield_range"] is None


def test_yield_estimation_uses_verified_db_crop_cost_fixture_when_present():
    """Verifies DB CropCost yield row takes priority over static regional literature when populated."""
    db = SessionLocal()
    try:
        uid = uuid.uuid4().hex[:6]
        row = CropCost(
            crop_name="Tapioca",
            state="Kerala",
            district=f"FixtureDist-{uid}",
            expected_yield_quintals_per_acre=Decimal("160.00"),  # 160 * 0.24710538 = 39.54 t/ha
            source_reference="Synthetic Test Fixture CropCost",
        )
        db.add(row)
        db.commit()

        est = yield_estimation_service.estimate_crop_yield(
            "Tapioca",
            db=db,
            state="Kerala",
            district=f"FixtureDist-{uid}",
            soil_type="LATERITE",
            soil_ph=5.8,
            irrigation_available=False,
            drainage="WELL_DRAINED",
            season="VIRIPPU",
        )
        assert est["baseline_yield_per_ha"]["source_type"] == "DATABASE_CROP_COST_BENCHMARK"
        assert est["baseline_yield_per_ha"]["point"] == pytest.approx(39.54, abs=0.05)
        assert any(s["source_id"] == "crop_costs_db" for s in est["evidence_sources"])
    finally:
        db.close()


def test_api_endpoints_and_invalid_input_validation():
    """8 & 10. Verifies /api/v1/crops/* FastAPI contracts and Pydantic validation errors."""
    # 1. Catalog endpoint
    cat_resp = client.get("/api/v1/crops/catalog")
    assert cat_resp.status_code == 200
    cat_data = cat_resp.json()
    crop_ids = {c["crop_id"] for c in cat_data["crops"]}
    assert {"paddy", "banana", "coconut", "groundnut", "vegetables", "tapioca", "ginger"}.issubset(crop_ids)
    assert len(cat_data["data_sources"]) >= 5

    # 2. Suitability GET endpoint (realistic Palakkad Alathur Laterite + regional survey opt-in)
    suit_resp = client.get(
        "/api/v1/crops/suitability",
        params={
            "state": "Kerala",
            "district": "Palakkad",
            "taluk": "Alathur",
            "season": "VIRIPPU",
            "drainage": "WELL_DRAINED",
            "irrigation_available": "false",
            "rainfall_mm": 1500,
            "temperature_c": 27.5,
            "use_regional_soil_estimate": "true",
        },
    )
    assert suit_resp.status_code == 200
    suit_data = suit_resp.json()
    assert suit_data["district"] == "Palakkad"
    assert len(suit_data["assessments"]) == 7
    assert any("ESTIMATED" in v for v in suit_data["input_provenance"].values())

    # 3. Yield estimation POST endpoint
    y_resp = client.post(
        "/api/v1/crops/estimate-yield",
        json={
            "crop_name": "Banana",
            **PALAKKAD_ALLUVIAL_VIRIPPU_FIXTURE,
        },
    )
    assert y_resp.status_code == 200
    y_data = y_resp.json()
    assert y_data["crop_name"] == "Banana"
    assert y_data["yield_unit"] == "tonnes/hectare"
    assert y_data["total_production_unit"] == "tonnes"
    assert y_data["expected_yield_range"]["expected"] > 15.0
    assert y_data["total_expected_production"]["expected"] > 30.0
    assert len(y_data["evidence_sources"]) >= 1

    # 4. Invalid inputs return HTTP 422 cleanly
    bad_suit = client.get("/api/v1/crops/suitability", params={"soil_ph": 16.5})
    assert bad_suit.status_code == 422

    bad_yield = client.post(
        "/api/v1/crops/estimate-yield",
        json={"crop_name": "Paddy", "area_ha": -2.0, "humidity_pct": 140.0},
    )
    assert bad_yield.status_code == 422

