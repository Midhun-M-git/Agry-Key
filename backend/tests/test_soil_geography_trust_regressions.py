"""Focused regression coverage for soil geography trust and cache validation."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy.sql import operators

from app.core.database import SessionLocal
from app.core.regions import district_registry
from app.intelligence.constants import ValidationStatus
from app.intelligence.ingestion.soil_ingestor import SoilIngestor
from app.models.geography import GeographicLocation
from app.services.geographic_master_service import geographic_master_service, normalize_geo_name


@pytest.fixture()
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


def _geo_node(
    *,
    geo_id: str,
    official_name: str,
    geo_type: str,
    verification_status: str | None,
    parent_geo_id: str | None = None,
    aliases: list[str] | None = None,
) -> GeographicLocation:
    return GeographicLocation(
        geo_id=geo_id,
        official_name=official_name,
        normalized_name=normalize_geo_name(official_name),
        aliases=aliases or [],
        geo_type=geo_type,
        parent_geo_id=parent_geo_id,
        state="Kerala",
        district="Palakkad",
        verification_status=verification_status,
        source_reference="Focused regression test fixture",
    )


def _survey_entry(*, locality: str, geo_id: str | None = None, taluk: str = "Test Taluk") -> dict:
    return {
        "taluk": taluk,
        "village_panchayath": locality,
        "geo_id": geo_id,
        "predominant_soil_type": "LATERITE",
        "ph_level": 6.3,
        "organic_carbon_percent": 0.7,
        "nitrogen_kg_ha": 240.0,
        "phosphorus_kg_ha": 20.0,
        "potassium_kg_ha": 200.0,
    }


def test_contradictory_locality_fields_and_geo_id_do_not_select_another_survey(db_session):
    """An ID for Nallepilly must not override a different requested village/locality."""
    district_key = "focused-geo-conflict"
    district_registry._soil_surveys[district_key] = {
        "state": "Kerala",
        "district": district_key,
        "survey_authority": "Focused regression survey",
        "last_updated": "2026-01-01",
        "panchayaths_and_taluks": [
            _survey_entry(
                locality="Nallepilly Grama Panchayat",
                geo_id="IN-TEST-NALLEPILLY",
                taluk="Chittur Block",
            ),
        ],
    }
    try:
        result = SoilIngestor().resolve_soil_with_provenance(
            db_session,
            state="Kerala",
            district=district_key,
            village="Pudussery",
            panchayat="Pudussery Grama Panchayat",
            block="Malampuzha Block",
            geo_id="IN-TEST-NALLEPILLY",
            allow_remote_soilgrids=False,
        )

        assert result["status"] == "INSUFFICIENT_DATA"
        assert result["source"] is None
        assert result["ph_level"] is None
        assert result["geographic_coverage"]["geo_id"] != "IN-TEST-NALLEPILLY"
    finally:
        district_registry._soil_surveys.pop(district_key, None)


def test_unverified_geo_names_and_aliases_do_not_resolve_or_match_soil(db_session):
    """Unverified canonical names/aliases are not resolvable or survey evidence."""
    node_id = "IN-TEST-UNVERIFIED-GP"
    district_key = "focused-unverified"
    db_session.add(
        _geo_node(
            geo_id=node_id,
            official_name="Unverifiedville Grama Panchayat",
            geo_type="GRAMA_PANCHAYAT",
            aliases=["Unverifiedville"],
            verification_status="UNVERIFIED",
        )
    )
    db_session.flush()
    district_registry._soil_surveys[district_key] = {
        "state": "Kerala",
        "district": district_key,
        "survey_authority": "Focused regression survey",
        "last_updated": "2026-01-01",
        "panchayaths_and_taluks": [
            {
                **_survey_entry(locality="Surveyedville Grama Panchayat"),
                "aliases": ["Unverifiedville"],
            },
        ],
    }
    try:
        resolution = geographic_master_service.resolve_location(
            db_session,
            locality_name="Unverifiedville",
            state="Kerala",
            district="Palakkad",
        )
        assert resolution.status == "UNRESOLVED"
        assert resolution.location is None

        result = SoilIngestor().resolve_soil_with_provenance(
            db_session,
            state="Kerala",
            district=district_key,
            village="Unverifiedville",
            allow_remote_soilgrids=False,
        )
        assert result["status"] == "INSUFFICIENT_DATA"
        assert result["ph_level"] is None
    finally:
        district_registry._soil_surveys.pop(district_key, None)
        db_session.query(GeographicLocation).filter(GeographicLocation.geo_id == node_id).delete(
            synchronize_session=False
        )
        db_session.flush()


def test_unverified_parent_chain_does_not_broaden_soil_survey_scope(db_session):
    """A verified child cannot inherit soil evidence via an unverified parent name."""
    parent_id = "IN-TEST-UNVERIFIED-PARENT"
    child_id = "IN-TEST-VERIFIED-CHILD"
    district_key = "focused-parent-chain"
    db_session.add(
        _geo_node(
            geo_id=parent_id,
            official_name="Unverified Parent Block",
            geo_type="BLOCK",
            verification_status="UNVERIFIED",
        )
    )
    db_session.flush()
    db_session.add(
        _geo_node(
            geo_id=child_id,
            official_name="Verified Child Panchayat",
            geo_type="GRAMA_PANCHAYAT",
            verification_status="VERIFIED",
            parent_geo_id=parent_id,
        )
    )
    db_session.flush()
    district_registry._soil_surveys[district_key] = {
        "state": "Kerala",
        "district": district_key,
        "survey_authority": "Focused regression survey",
        "last_updated": "2026-01-01",
        # Block/taluk-only data would be selected only if the unverified parent
        # name is incorrectly copied into the child's locality hierarchy.
        "panchayaths_and_taluks": [
            {
                "taluk": "Unverified Parent Block",
                "village_panchayath": None,
                "predominant_soil_type": "LATERITE",
                "ph_level": 6.3,
                "organic_carbon_percent": 0.7,
            },
        ],
    }
    try:
        resolution = geographic_master_service.resolve_location(
            db_session,
            locality_name="Verified Child Panchayat",
            state="Kerala",
            district="Palakkad",
        )
        assert resolution.status == "RESOLVED"
        assert resolution.location is not None
        assert all(node.geo_id != parent_id for node in resolution.parent_chain)

        result = SoilIngestor().resolve_soil_with_provenance(
            db_session,
            state="Kerala",
            district=district_key,
            village="Verified Child Panchayat",
            allow_remote_soilgrids=False,
        )
        assert result["status"] == "INSUFFICIENT_DATA"
        assert result["ph_level"] is None
    finally:
        district_registry._soil_surveys.pop(district_key, None)
        db_session.query(GeographicLocation).filter(
            GeographicLocation.geo_id.in_([parent_id, child_id])
        ).delete(synchronize_session=False)
        db_session.flush()


@pytest.mark.parametrize(
    ("validation_status", "expected_cached"),
    [
        (ValidationStatus.VALID.value, True),
        (ValidationStatus.REJECTED.value, False),
        (None, False),
        ("PENDING_REVIEW", False),
    ],
)
def test_soilgrids_cache_only_returns_explicitly_validated_rows(
    validation_status: str | None,
    expected_cached: bool,
):
    """Cache policy covers VALID, REJECTED, NULL legacy values, and unknown statuses."""
    candidate = SimpleNamespace(
        validation_status=validation_status,
        dedupe_key="soilgrids_v2:test",
        fetched_at=datetime.now(timezone.utc),
    )

    class CacheQuery:
        def __init__(self):
            self.criteria = []

        def filter(self, *criteria):
            self.criteria.extend(criteria)
            return self

        def first(self):
            # Keep the fake session faithful to the SQL predicate: only an
            # explicit equality-to-VALID condition can expose this cache row.
            valid_only = any(
                getattr(criterion, "operator", None) is operators.eq
                and getattr(getattr(criterion, "left", None), "name", None) == "validation_status"
                and getattr(getattr(criterion, "right", None), "value", None)
                == ValidationStatus.VALID.value
                for criterion in self.criteria
            )
            return candidate if valid_only and candidate.validation_status == ValidationStatus.VALID.value else None

    class FakeSession:
        def query(self, model):
            return CacheQuery()

    cached = SoilIngestor().get_or_fetch_soilgrids(
        FakeSession(),
        latitude=10.812,
        longitude=76.734,
        allow_remote=False,
    )
    assert (cached is not None) is expected_cached
