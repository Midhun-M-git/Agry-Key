"""Acceptance & honest-gating tests for Task 6: Catalog Coverage & Price-Only Disclosure."""

from datetime import date
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.security import create_access_token
from app.intelligence.decision import (
    CanonicalUnit,
    CropAgronomicRequirements,
    FarmProfileSpec,
    FeasibilityStatus,
    LandAvailability,
    MissingDataStatus,
    ProvenanceObservation,
    WaterAvailability,
    crop_catalog_adapter,
    crop_feasibility_engine,
    farm_allocation_engine,
    mcda_crop_ranking_engine,
)
from app.main import app
from app.models.economics import MarketPriceTrend
from app.models.user import FarmerProfile, User, UserRole
from app.services.agricultural_data_service import KERALA_PALAKKAD_CROP_CATALOG
from app.services.financial_decision_service import financial_decision_service
from app.services.crop_advice_availability import crop_advice_availability


def _avail(val, unit: str) -> ProvenanceObservation:
    return ProvenanceObservation(
        value=val,
        unit=unit,
        source="Test Fixture",
        missing_status=MissingDataStatus.AVAILABLE,
    )


def _palakkad_farm() -> FarmProfileSpec:
    return FarmProfileSpec(
        state="Kerala",
        district="Palakkad",
        season="VIRIPPU",
        land=LandAvailability(total_available_ha=_avail(1.5, CanonicalUnit.HECTARE.value)),
        water=WaterAvailability(irrigation_available=_avail(True, "bool")),
    )


def test_all_catalog_crops_round_trip_and_cite_sources():
    assert len(KERALA_PALAKKAD_CROP_CATALOG) >= 7
    for crop_id, profile in KERALA_PALAKKAD_CROP_CATALOG.items():
        assert profile.source_ids, f"{crop_id} must define non-empty source_ids"
        assert profile.source_citations, f"{crop_id} must define non-empty source_citations"

        canonical = crop_catalog_adapter.to_canonical_crop(
            profile.crop_name, state="Kerala", district="Palakkad"
        )
        assert canonical is not None, f"{crop_id} failed round-trip conversion"
        req = canonical.agronomic_requirements
        assert isinstance(req, CropAgronomicRequirements)
        assert req.crop_id == crop_id
        assert req.soil_suitability is not None
        assert req.water_requirement is not None
        assert req.temp_optimal_c is not None
        for field_name, field in req.__class__.model_fields.items():
            annotation_args = getattr(field.annotation, "__args__", ())
            allows_none = type(None) in annotation_args
            if not allows_none:
                assert getattr(req, field_name) is not None, f"{crop_id}.{field_name} is required"
        assert req.source_ids
        assert req.source_citations

    veg = crop_catalog_adapter.to_canonical_crop("Vegetables", state="Kerala", district="Palakkad")
    assert veg is not None
    assert veg.agronomic_requirements.is_composite_group is True
    assert veg.agronomic_requirements.duration_days.value is None
    assert veg.agronomic_requirements.duration_days.missing_status == MissingDataStatus.COMPOSITE_UNSPECIFIED
    assert veg.agronomic_requirements.water_requirement.total_crop_water_demand_m3_per_ha.value is None
    assert (
        veg.agronomic_requirements.water_requirement.total_crop_water_demand_m3_per_ha.missing_status
        == MissingDataStatus.COMPOSITE_UNSPECIFIED
    )


def test_absent_crops_fail_honestly_without_crashing_or_entering_ranking_allocation():
    db = SessionLocal()
    try:
        farm = _palakkad_farm()
        absent_crops = ["Cotton", "Maize", "Pulses", "Wheat"]
        for cname in absent_crops:
            feas = crop_feasibility_engine.evaluate_crop(crop_name=cname, farm=farm, db=db)
            assert feas.status == FeasibilityStatus.INSUFFICIENT_DATA
            assert "documented_crop_profile" in feas.missing_inputs

            fin = financial_decision_service.evaluate_crop_financials(
                crop_name=cname,
                state="Kerala",
                district="Palakkad",
                area_ha=1.0,
                farmer_price_per_unit=5000.0,
                farmer_price_unit="quintal",
                db=db,
            )
            assert fin["status"] == "unsupported_crop"
            assert fin["expected_net_profit_inr"] is None

        rank_res = mcda_crop_ranking_engine.rank_crops(
            farm=farm, crops=absent_crops, run_sensitivity=False, db=db
        )
        assert rank_res.primary_ranked_crops == []
        assert rank_res.conditional_ranked_crops == []
        assert {e.crop_id for e in rank_res.excluded_crops} == {"cotton", "maize", "pulses", "wheat"}

        alloc_res = farm_allocation_engine.allocate_land(
            farm=farm, crops=absent_crops, run_sensitivity=False, db=db
        )
        assert alloc_res.crop_allocations == []
        assert {e.crop_id for e in alloc_res.excluded_crops} == {"cotton", "maize", "pulses", "wheat"}
    finally:
        db.close()


def test_market_price_endpoint_flags_price_only_for_unsupported_crops():
    db = SessionLocal()
    client = TestClient(app)
    uid = uuid.uuid4().hex[:6]
    dist = f"MktCov-{uid}"
    try:
        for comm, st in (("Cotton", "Tamil Nadu"), ("Paddy", "Kerala")):
            db.add(
                MarketPriceTrend(
                    commodity_name=comm,
                    sector="CROP",
                    state=st,
                    district=dist,
                    mandi_name=f"{dist} Mandi",
                    variety="FAQ",
                    grade="FAQ",
                    arrival_date=date.today(),
                    observation_date=date.today(),
                    modal_price=Decimal("6500.00"),
                    min_price=Decimal("6200.00"),
                    max_price=Decimal("6800.00"),
                    price_unit="quintal",
                    official_source="Agmarknet Official Feed",
                    source_id=f"agm-{uid}-{comm}",
                    data_quality="HISTORICAL",
                    validation_status="VALID",
                    is_live=False,
                    dedupe_key=f"cov-{uid}-{comm}",
                )
            )
        db.commit()

        cotton_res = client.get(f"/api/v1/market/prices?district={dist}&crop=Cotton")
        assert cotton_res.status_code == 200
        cotton_rows = cotton_res.json()
        assert len(cotton_rows) == 1
        assert cotton_rows[0]["agronomic_advice_available"] is False
        assert cotton_rows[0]["advisory_status"] == "PRICE_ONLY_NO_AGRONOMIC_ADVICE"
        assert "no verified agronomic profile" in cotton_rows[0]["advisory_note"].lower()

        paddy_res = client.get(f"/api/v1/market/prices?district={dist}&crop=Paddy")
        assert paddy_res.status_code == 200
        paddy_rows = paddy_res.json()
        assert len(paddy_rows) == 1
        assert paddy_rows[0]["agronomic_advice_available"] is True
        assert paddy_rows[0]["advisory_status"] == "SUPPORTED"

        hist_res = client.get(f"/api/v1/market/history?crop=Cotton&district={dist}")
        assert hist_res.status_code == 200
        history = hist_res.json()
        assert history["price_available"] is True
        assert history["advice_available"] is False
        assert history["advice_unavailable_reason"]
        assert history["advisory_status"] == "PRICE_ONLY_NO_AGRONOMIC_ADVICE"

        assert cotton_rows[0]["price_available"] is True
        assert cotton_rows[0]["advice_available"] is False
        assert cotton_rows[0]["advice_unavailable_reason"]

        search = client.get(f"/api/v1/market/search?query=Cotton")
        assert search.status_code == 200
        assert any(row["advice_available"] is False and row["advice_unavailable_reason"] for row in search.json())

        catalog_res = client.get("/api/v1/crops/catalog")
        assert catalog_res.status_code == 200
        catalog = catalog_res.json()
        price_only = {row["crop_id"]: row for row in catalog["price_only_crops"]}
        assert set(price_only) >= {"cotton", "maize", "pulses", "wheat"}
        assert all(not price_only[crop]["advice_available"] for crop in ("cotton", "maize", "pulses", "wheat"))
        assert all(price_only[crop]["advice_unavailable_reason"] for crop in ("cotton", "maize", "pulses", "wheat"))

        suitability = client.get(
            f"/api/v1/crops/suitability?state=Tamil%20Nadu&district={dist}&crop=Cotton"
        )
        assert suitability.status_code == 200
        unsupported_assessment = suitability.json()["assessments"][0]
        assert unsupported_assessment["advice_available"] is False
        assert unsupported_assessment["advice_unavailable_reason"]
        assert "price_only_crops" in suitability.json()

        yield_result = client.post(
            "/api/v1/crops/estimate-yield",
            json={"crop_name": "Cotton", "state": "Tamil Nadu", "district": dist, "area_ha": 1.0},
        )
        assert yield_result.status_code == 200, yield_result.text
        assert yield_result.json()["advice_available"] is False
        assert yield_result.json()["advice_unavailable_reason"]

        cost_result = client.post(
            "/api/v1/crops/estimate-cost",
            json={
                "crop_name": "Cotton",
                "state": "Tamil Nadu",
                "district": dist,
                "area_acres": 1.0,
            },
        )
        assert cost_result.status_code == 200, cost_result.text
        assert cost_result.json()["advice_available"] is False
        assert cost_result.json()["advice_unavailable_reason"]

        # Decision plans surface the same coverage instead of making unsupported crops disappear.
        user = User(phone_number=f"+9198765{uid[:5]}", full_name="Coverage Farmer", role=UserRole.FARMER)
        db.add(user)
        db.flush()
        profile = FarmerProfile(user_id=user.id, state="Kerala", district="Palakkad")
        db.add(profile)
        db.commit()
        token = create_access_token(subject=str(user.id))
        decision = client.post(
            "/api/v1/decision/plan",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "state": "Kerala",
                "district": "Palakkad",
                "season": "VIRIPPU",
                "farm_area": 1.0,
                "area_unit": "ha",
                "crops": ["Cotton"],
                "preferences": {"run_sensitivity": False},
            },
        )
        assert decision.status_code == 200, decision.text
        decision_body = decision.json()
        decision_cotton = next(
            row for row in decision_body["crop_advice_availability"] if row["crop_id"] == "cotton"
        )
        assert decision_cotton["advice_available"] is False
        assert decision_cotton["advice_unavailable_reason"]
        assert all(row["crop_id"] != "cotton" for row in decision_body["ranking"]["primary_ranked_crops"])
        excluded_cotton = next(
            row for row in decision_body["ranking"]["excluded_crops"] if row["crop_id"] == "cotton"
        )
        assert excluded_cotton["feasibility_status"] == "INSUFFICIENT_DATA"
        assert decision_body["allocation"]["crop_allocations"] == []

        forecast = client.get(f"/api/v1/market/forecast?crop=Cotton&district={dist}")
        assert forecast.status_code == 200
        assert forecast.json()["advice_available"] is False
        assert forecast.json()["advice_unavailable_reason"]

        disclosure = crop_advice_availability("Cotton", db=db, state="Tamil Nadu", district=dist)
        assert disclosure.price_available is True
        assert disclosure.advice_available is False
        assert disclosure.advice_unavailable_reason
    finally:
        db.close()
