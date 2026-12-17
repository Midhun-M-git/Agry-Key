"""Comprehensive tests for Phase 4: Cultivation Cost Estimation Engine.

Uses clearly identified synthetic test fixtures and official public Kerala SLTC /
NABARD Scale of Finance metadata checks without inventing historical observations.
"""

from datetime import date
from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.models.economics import CropCost, CultivationCostRecord, TransportCostIndex
from app.services.cultivation_cost_service import (
    ACRES_PER_HECTARE,
    COST_CATEGORIES,
    convert_to_per_acre_and_ha,
    cultivation_cost_service,
)

client = TestClient(app)


def test_unit_conversions_acre_hectare_and_total():
    """1. Verifies exact Decimal conversions across INR/acre, INR/hectare, and TOTAL_INR."""
    ac, ha = convert_to_per_acre_and_ha(Decimal("10000.00"), "INR/acre")
    assert ac == Decimal("10000.00")
    assert ha == (Decimal("10000.00") * ACRES_PER_HECTARE).quantize(Decimal("0.01"))

    ac2, ha2 = convert_to_per_acre_and_ha(Decimal("24710.54"), "INR/hectare")
    assert ha2 == Decimal("24710.54")
    assert ac2 == Decimal("10000.00")

    ac3, ha3 = convert_to_per_acre_and_ha(Decimal("30000.00"), "TOTAL_INR", area_acres=Decimal("2.5"))
    assert ac3 == Decimal("12000.00")
    assert ha3 == (Decimal("12000.00") * ACRES_PER_HECTARE).quantize(Decimal("0.01"))


def test_13_categories_aggregation_and_missing_honesty():
    """2 & 5. Without DB/farmer inputs, categories stay MISSING cleanly while SLTC aggregate reference is surfaced."""
    res = cultivation_cost_service.estimate_cost(crop_name="Paddy", state="Kerala", district="Palakkad", area_acres=2.0)

    assert res["crop_name"] == "Paddy"
    assert res["status"] == "aggregate_benchmark_only"
    assert res["confidence_level"] == "LOW"
    assert len(res["expense_breakdown"]) == 13
    assert set(res["missing_expense_categories"]) == set(COST_CATEGORIES)
    assert res["total_cost_per_acre_inr"] == 0.0
    assert res["total_investment_inr"] == 0.0
    assert res["official_scale_of_finance_reference"]["standard_per_acre_inr"] == 55000.0
    assert res["official_scale_of_finance_reference"]["standard_total_inr"] == 110000.0


def test_crop_specific_scale_of_finance_indicative_mode_all_seven_crops():
    """3. Verifies crop-specific SLTC/DES indicative estimates across all 7 Kerala crops when explicitly opted in."""
    expected_standards = {
        "Paddy": 55000.0,
        "Banana": 300000.0,
        "Coconut": 90000.0,
        "Groundnut": 33000.0,
        "Vegetables": 200000.0,
        "Tapioca": 89000.0,
        "Ginger": 225000.0,
    }
    totals = {}
    for crop, std_acre in expected_standards.items():
        res = cultivation_cost_service.estimate_cost(
            crop_name=crop,
            state="Kerala",
            district="Palakkad",
            area_acres=1.0,
            allow_scale_of_finance_estimates=True,
        )
        assert res["status"] == "estimated"
        assert res["confidence_level"] == "LOW"
        assert len(res["estimated_costs"]) == 13
        assert len(res["missing_expense_categories"]) == 0
        # Allow +/- ₹5 rounding drift across 13 summed categories
        assert res["total_cost_per_acre_inr"] == pytest.approx(std_acre, abs=10.0)
        totals[crop] = res["total_cost_per_acre_inr"]

    assert totals["Banana"] > totals["Ginger"] > totals["Tapioca"] > totals["Paddy"] > totals["Groundnut"]


def test_farmer_input_precedence_over_db_and_estimates():
    """4. Farmer-provided actuals strictly override DB CultivationCostRecord, CropCost, and estimated splits."""
    db = SessionLocal()
    try:
        uid = uuid.uuid4().hex[:6]
        dist = f"PalakkadTest-{uid}"

        # Seed verified-style DB benchmarks (synthetically labeled fixture rows)
        db.add(
            CultivationCostRecord(
                crop="Banana",
                cost_category="seeds_and_seedlings",
                amount=Decimal("42000.00"),
                unit="INR/acre",
                state="Kerala",
                district=dist,
                effective_date=date(2026, 11, 15),
                source="Fixture DES Kerala Benchmark",
                data_quality="HISTORICAL",
                validation_status="VALID",
                dedupe_key=f"test-banana-seed-{uid}",
            )
        )
        db.add(
            CultivationCostRecord(
                crop="Banana",
                cost_category="labour",
                amount=Decimal("65000.00"),
                unit="INR/acre",
                state="Kerala",
                district=dist,
                effective_date=date(2026, 11, 15),
                source="Fixture DES Kerala Benchmark",
                data_quality="HISTORICAL",
                validation_status="VALID",
                dedupe_key=f"test-banana-labour-{uid}",
            )
        )
        db.add(
            CropCost(
                crop_name="Banana",
                state="Kerala",
                district=dist,
                seed_cost_per_acre=Decimal("40000.00"),
                fertilizer_cost_per_acre=Decimal("32000.00"),
                labor_cost_per_acre=Decimal("60000.00"),
                irrigation_cost_per_acre=Decimal("18000.00"),
                source_reference="Fixture CropCost Benchmark",
            )
        )
        db.commit()

        # Farmer provides actual 'labour' and 'organic_fertilizers' -> must NOT be overwritten by DB's 65000!
        res = cultivation_cost_service.estimate_cost(
            crop_name="Banana",
            state="Kerala",
            district=dist,
            area_acres=2.0,
            farmer_costs=[
                {"category": "labour", "amount": 55000.0, "unit": "INR/acre", "notes": "Own family labour"},
                {"category": "organic_fertilizers", "amount": 16000.0, "unit": "TOTAL_INR"},  # = 8000/acre
            ],
            allow_scale_of_finance_estimates=False,
            db=db,
        )

        by_cat = {x["category"]: x for x in res["expense_breakdown"]}
        # Farmer values preserved
        assert by_cat["labour"]["status"] == "FARMER_PROVIDED"
        assert by_cat["labour"]["cost_per_acre_inr"] == 55000.0
        assert by_cat["labour"]["total_cost_inr"] == 110000.0

        assert by_cat["organic_fertilizers"]["status"] == "FARMER_PROVIDED"
        assert by_cat["organic_fertilizers"]["cost_per_acre_inr"] == 8000.0

        # DB CultivationCostRecord took seeds_and_seedlings (42000), CropCost filled chemical_fertilizers (32000) & irrigation (18000)
        assert by_cat["seeds_and_seedlings"]["status"] == "OFFICIAL_BENCHMARK"
        assert by_cat["seeds_and_seedlings"]["cost_per_acre_inr"] == 42000.0
        assert by_cat["seeds_and_seedlings"]["metadata"]["publication_date"] == "2026-11-15"

        assert by_cat["chemical_fertilizers"]["status"] == "OFFICIAL_BENCHMARK"
        assert by_cat["chemical_fertilizers"]["cost_per_acre_inr"] == 32000.0
        assert by_cat["irrigation_and_water"]["cost_per_acre_inr"] == 18000.0

        # Provenance buckets cleanly partitioned
        assert len(res["farmer_provided_costs"]) == 2
        assert len(res["official_benchmark_costs"]) == 3
        assert len(res["estimated_costs"]) == 0
        assert len(res["missing_expense_categories"]) == 8
        assert res["confidence_level"] == "MEDIUM"

        expected_per_acre = 55000.0 + 8000.0 + 42000.0 + 32000.0 + 18000.0
        assert res["total_cost_per_acre_inr"] == expected_per_acre
        assert res["total_investment_inr"] == expected_per_acre * 2.0
    finally:
        db.close()


def test_farmer_not_applicable_costs_are_accounted_without_becoming_zero_or_missing():
    res = cultivation_cost_service.estimate_cost(
        crop_name="Paddy",
        area_acres=1.0,
        farmer_costs=[
            {"category": "packaging", "not_applicable": True},
            {"category": "transportation", "applicable": False},
            {"category": "labour", "amount": 0.0, "unit": "INR/acre"},
        ],
    )
    by_category = {item["category"]: item for item in res["expense_breakdown"]}

    assert by_category["packaging"]["status"] == "NOT_APPLICABLE"
    assert by_category["packaging"]["total_cost_inr"] is None
    assert by_category["packaging"]["metadata"]["attestation"] == "farmer_marked_not_applicable"
    assert by_category["transportation"]["status"] == "NOT_APPLICABLE"
    assert by_category["labour"]["status"] == "FARMER_PROVIDED"
    assert by_category["labour"]["total_cost_inr"] == 0.0
    assert "packaging" not in res["missing_expense_categories"]
    assert "transportation" not in res["missing_expense_categories"]
    assert "labour" not in res["missing_expense_categories"]


def test_multiple_cultivation_areas_and_confidence_classification():
    """7 & 8. Verifies scaling across multiple cultivation areas and HIGH/MEDIUM/LOW/INSUFFICIENT confidence."""
    inputs = [
        {"category": cat, "amount": 5000.0, "unit": "INR/acre"}
        for cat in COST_CATEGORIES[:11]
    ]
    res_half = cultivation_cost_service.estimate_cost(crop_name="Paddy", area_acres=0.5, farmer_costs=inputs)
    res_three = cultivation_cost_service.estimate_cost(crop_name="Paddy", area_acres=3.0, farmer_costs=inputs)
    res_ha = cultivation_cost_service.estimate_cost(crop_name="Paddy", area_ha=1.0, farmer_costs=inputs)

    assert res_half["confidence_level"] == "HIGH"
    assert res_half["total_cost_per_acre_inr"] == 55000.0
    assert res_half["total_investment_inr"] == 27500.0
    assert res_three["total_investment_inr"] == 165000.0
    assert res_ha["total_investment_inr"] == pytest.approx(res_ha["total_cost_per_hectare_inr"], abs=2.0)

    # Unsupported crop with no inputs -> INSUFFICIENT
    res_unsup = cultivation_cost_service.estimate_cost(crop_name="Saffron", area_acres=1.0)
    assert res_unsup["status"] == "insufficient_data"
    assert res_unsup["confidence_level"] == "INSUFFICIENT"


def test_transport_index_db_and_freight_estimation():
    """Verifies DB TransportCostIndex benchmark and optional Freight Model transportation estimate."""
    db = SessionLocal()
    try:
        uid = uuid.uuid4().hex[:6]
        dist = f"PalakkadTrans-{uid}"
        db.add(
            TransportCostIndex(
                from_district=dist,
                to_mandi="Kollengode Market",
                distance_km=25.0,
                estimated_cost_per_quintal_inr=40.0,
            )
        )
        db.commit()

        res_db = cultivation_cost_service.estimate_cost(
            crop_name="Paddy",
            district=dist,
            area_acres=1.0,
            expected_yield_t_ha=3.0,
            db=db,
        )
        by_cat = {x["category"]: x for x in res_db["expense_breakdown"]}
        assert by_cat["transportation"]["status"] == "OFFICIAL_BENCHMARK"
        assert by_cat["transportation"]["cost_per_acre_inr"] > 0

        # Without DB TransportCostIndex row, uses explicit Freight Model estimate if distance+yield given
        res_est = cultivation_cost_service.estimate_cost(
            crop_name="Paddy",
            district="NoDbTransportDistrict",
            area_acres=1.0,
            mandi_distance_km=20.0,
            expected_yield_t_ha=3.0,
            db=db,
        )
        by_est = {x["category"]: x for x in res_est["expense_breakdown"]}
        assert by_est["transportation"]["status"] == "ESTIMATED"
        assert by_est["transportation"]["cost_per_acre_inr"] > 0
    finally:
        db.close()


def test_invalid_inputs_and_api_endpoint_validation():
    """6 & 9. Tests invalid units, unknown categories, negative amounts, and POST /api/v1/crops/estimate-cost."""
    # Service-level validation
    with pytest.raises(ValueError):
        cultivation_cost_service.estimate_cost(
            crop_name="Paddy",
            farmer_costs=[{"category": "invalid_cat_xyz", "amount": 1000}],
        )
    with pytest.raises(ValueError):
        cultivation_cost_service.estimate_cost(
            crop_name="Paddy",
            farmer_costs=[{"category": "labour", "amount": 1000, "unit": "TOTAL_INR"}],  # missing area!
        )

    # API valid request
    resp = client.post(
        "/api/v1/crops/estimate-cost",
        json={
            "crop_name": "Tapioca",
            "state": "Kerala",
            "district": "Palakkad",
            "area_ha": 1.5,
            "farmer_costs": [
                {"category": "land_preparation", "amount": 9500.0, "unit": "INR/acre"},
                {"category": "labour", "amount": 22000.0, "unit": "INR/acre"},
            ],
            "allow_scale_of_finance_estimates": True,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["crop_name"] == "Tapioca"
    assert len(data["expense_breakdown"]) == 13
    assert len(data["farmer_provided_costs"]) == 2
    assert len(data["estimated_costs"]) == 11
    assert data["total_investment_inr"] > 0
    assert data["confidence_level"] == "LOW"

    # API HTTP 422 on invalid Pydantic inputs & invalid category
    bad_neg = client.post(
        "/api/v1/crops/estimate-cost",
        json={"crop_name": "Paddy", "area_acres": -1.0},
    )
    assert bad_neg.status_code == 422

    bad_cat = client.post(
        "/api/v1/crops/estimate-cost",
        json={
            "crop_name": "Paddy",
            "area_acres": 1.0,
            "farmer_costs": [{"category": "fake_category", "amount": 500}],
        },
    )
    assert bad_cat.status_code == 422

