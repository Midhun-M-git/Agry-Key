"""Verified Regional Crop Metadata Adapter (Milestone 1).

Reuses KERALA_PALAKKAD_CROP_CATALOG and AgriculturalDataService without duplicating them.
Attaches only verifiable KAU Package of Practices / ICAR / DES metadata for crop duration,
seasonal planting/harvest windows, and volumetric water requirements (m3/ha).
Unknown or unverified parameters remain explicitly None (UNVERIFIED_IN_LITERATURE / COMPOSITE_UNSPECIFIED).
"""

from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from app.intelligence.constants import DataQuality
from app.intelligence.decision.models import (
    Crop,
    CropAgronomicRequirements,
    CropSeasonSpec,
    ExpectedYieldSpec,
    MissingDataStatus,
    ProvenanceObservation,
    ReferenceVerificationStatus,
    SoilSuitabilitySpec,
    SourceReferenceMetadata,
    WaterRequirementSpec,
    missing_observation,
)
from app.intelligence.decision.units import CanonicalUnit, millimetres_to_m3_per_ha
from app.services.agricultural_data_service import (
    AgriculturalDataService,
    CropAgronomicProfile,
    agricultural_data_service,
)

# Verified KAU Package of Practices (15th Ed. / celkau.in) & ICAR-IIGR supplementary agronomic facts.
# Fields left None here indicate that authoritative literature does not provide a single reliable constant
# (e.g. composite Vegetables category, perennial Coconut, or primarily rainfed schedule-based crops).
KAU_ICAR_SUPPLEMENTAL_METADATA: Dict[str, Dict[str, Any]] = {
    "paddy": {
        "is_perennial": False,
        "is_composite_group": False,
        "duration_days_min": 90,
        "duration_days_max": 150,
        "duration_days_typical": 120,  # Medium-duration Palakkad Virippu/Mundakan standard
        "duration_source": "KAU Package of Practices Recommendations: Crops (Rice: short 90-100d, medium 100-120d, long 120-150d)",
        "duration_source_id": "kau_pop",
        # KAU Rice water requirement: 900 - 2500 mm total wetland crop water requirement (including puddling/percolation)
        "water_mm_min": 900.0,
        "water_mm_max": 2500.0,
        "water_mm_typical": None,  # Varies widely by soil percolation and season; avoid inventing a universal point figure
        "water_source": "KAU Package of Practices / Karshika Keralam (Rice flooded wetland requirement: 900-2,500 mm)",
        "water_notes": "Total wetland field water requirement varies from 900 to 2,500 mm (9,000-25,000 m3/ha) depending on soil percolation, puddling, and variety duration; intermittent irrigation saves 20-36%.",
        "seasons": [
            CropSeasonSpec(
                season_name="VIRIPPU",
                suitability_tier="PRIMARY",
                planting_months=(4, 5),
                harvest_months=(9, 10),
                source="KAU Package of Practices (Rice — Virippu / Autumn)",
                region="Kerala",
                notes="First crop sown Apr-May with pre-monsoon showers; harvested Sep-Oct.",
            ),
            CropSeasonSpec(
                season_name="MUNDAKAN",
                suitability_tier="PRIMARY",
                planting_months=(9, 10),
                harvest_months=(12, 1),
                source="KAU Package of Practices (Rice — Mundakan / Winter)",
                region="Kerala",
                notes="Second crop transplanted Sep-Oct; harvested Dec-Jan.",
            ),
            CropSeasonSpec(
                season_name="PUNCHA",
                suitability_tier="SECONDARY",
                planting_months=(12, 1),
                harvest_months=(3, 4),
                source="KAU Package of Practices (Rice — Puncha / Summer)",
                region="Kerala",
                notes="Third irrigated summer crop planted Dec-Jan; requires assured irrigation.",
            ),
            CropSeasonSpec(
                season_name="KHARIF",
                suitability_tier="PRIMARY",
                planting_months=(5, 6, 7),
                harvest_months=(9, 10, 11),
                source="KAU / ICAR Seasonal Mapping (Virippu / Kharif overlap)",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="RABI",
                suitability_tier="PRIMARY",
                planting_months=(9, 10, 11),
                harvest_months=(1, 2, 3),
                source="KAU / ICAR Seasonal Mapping (Mundakan / Rabi overlap)",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="SUMMER",
                suitability_tier="SECONDARY",
                planting_months=(12, 1, 2),
                harvest_months=(3, 4, 5),
                source="KAU / ICAR Seasonal Mapping (Puncha / Summer overlap)",
                region="Kerala",
            ),
        ],
    },
    "banana": {
        "is_perennial": False,
        "is_composite_group": False,
        "duration_days_min": 330,
        "duration_days_max": 450,
        "duration_days_typical": 360,  # Nendran standard ~11-12 months
        "duration_source": "KAU Package of Practices Recommendations: Crops (Banana: 11-15 months; Nendran ~11-12 months)",
        "duration_source_id": "kau_pop",
        "water_mm_min": None,
        "water_mm_max": None,
        "water_mm_typical": None,
        "water_source": "KAU Package of Practices (Banana: interval-based 40 L/plant per 2-3 days in summer)",
        "water_notes": "KAU PoP prescribes ~40 L/plant once every 2-3 days during summer dry spells rather than a universal m3/ha seasonal volume across varieties/soils; volumetric demand remains explicitly unavailable without planting density and ETo.",
        "seasons": [
            CropSeasonSpec(
                season_name="VIRIPPU",
                suitability_tier="PRIMARY",
                planting_months=(4, 5),
                harvest_months=(3, 4, 5),
                source="KAU Package of Practices (Banana — Rainfed Apr-May planting)",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="MUNDAKAN",
                suitability_tier="PRIMARY",
                planting_months=(8, 9),
                harvest_months=(7, 8, 9),
                source="KAU Package of Practices (Banana — Irrigated Aug-Sep planting)",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="ALL_SEASON",
                suitability_tier="PRIMARY",
                planting_months=None,
                harvest_months=None,
                source="KAU Package of Practices (Banana irrigated multi-slot planting)",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="KHARIF",
                suitability_tier="PRIMARY",
                planting_months=(4, 5, 6),
                harvest_months=None,
                source="KAU Package of Practices",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="PUNCHA",
                suitability_tier="SECONDARY",
                planting_months=(12, 1),
                harvest_months=None,
                source="KAU Package of Practices (Irrigated summer management needed)",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="SUMMER",
                suitability_tier="SECONDARY",
                planting_months=(1, 2, 3),
                harvest_months=None,
                source="KAU Package of Practices (Heat/drought stress precautions)",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="RABI",
                suitability_tier="SECONDARY",
                planting_months=(9, 10, 11),
                harvest_months=None,
                source="KAU Package of Practices",
                region="Kerala",
            ),
        ],
    },
    "coconut": {
        "is_perennial": True,
        "is_composite_group": False,
        "duration_days_min": None,
        "duration_days_max": None,
        "duration_days_typical": None,
        "duration_source": "KAU Package of Practices (Coconut: multi-decade perennial plantation palm)",
        "duration_source_id": "kau_pop",
        "water_mm_min": None,
        "water_mm_max": None,
        "water_mm_typical": None,
        "water_source": "KAU Package of Practices (Coconut: perennial annual cycle)",
        "water_notes": "Perennial crop without single seasonal m3/ha field water requirement constant in current dataset.",
        "seasons": [
            CropSeasonSpec(
                season_name="PERENNIAL",
                suitability_tier="PRIMARY",
                planting_months=(5, 6, 9, 10),
                harvest_months=None,
                source="KAU Package of Practices (Coconut — May-Jun & Sep-Oct planting)",
                region="Kerala",
            ),
        ],
    },
    "groundnut": {
        "is_perennial": False,
        "is_composite_group": False,
        "duration_days_min": 100,
        "duration_days_max": 120,
        "duration_days_typical": 105,
        "duration_source": "KAU Package of Practices / ICAR-IIOR (Groundnut: 100-120 days)",
        "duration_source_id": "kau_pop",
        # ICAR / KAU groundnut seasonal water requirement: 400 - 450 mm
        "water_mm_min": 400.0,
        "water_mm_max": 450.0,
        "water_mm_typical": 425.0,
        "water_source": "ICAR-IIOR / KAU Package of Practices (Groundnut seasonal water requirement: 400-450 mm)",
        "water_notes": "Critical stages: flowering, peg penetration, and pod development (~8-9 irrigations totaling 400-450 mm = 4,000-4,500 m3/ha).",
        "seasons": [
            CropSeasonSpec(
                season_name="PUNCHA",
                suitability_tier="PRIMARY",
                planting_months=(12, 1, 2),
                harvest_months=(3, 4, 5),
                source="KAU / KVK Palakkad Rice-Fallow & Chittur Summer Groundnut",
                region="Kerala / Palakkad",
            ),
            CropSeasonSpec(
                season_name="SUMMER",
                suitability_tier="PRIMARY",
                planting_months=(1, 2),
                harvest_months=(4, 5),
                source="KAU / KVK Rice-Fallow Groundnut",
                region="Kerala / Palakkad",
            ),
            CropSeasonSpec(
                season_name="RABI",
                suitability_tier="PRIMARY",
                planting_months=(10, 11, 12),
                harvest_months=(1, 2, 3),
                source="KAU / ICAR Seasonal Mapping",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="VIRIPPU",
                suitability_tier="SECONDARY",
                planting_months=(5, 6),
                harvest_months=(8, 9),
                source="KAU Chittur rainfed Kharif tract (well-drained soils only)",
                region="Kerala / Palakkad",
            ),
            CropSeasonSpec(
                season_name="KHARIF",
                suitability_tier="SECONDARY",
                planting_months=(5, 6),
                harvest_months=(9, 10),
                source="KAU / ICAR",
                region="Kerala",
            ),
        ],
    },
    "vegetables": {
        "is_perennial": False,
        "is_composite_group": True,
        "duration_days_min": None,
        "duration_days_max": None,
        "duration_days_typical": None,
        "duration_source": "KAU Package of Practices (Composite Vegetables category; species-dependent cycles)",
        "duration_source_id": "kau_pop",
        "water_mm_min": None,
        "water_mm_max": None,
        "water_mm_typical": None,
        "water_source": "KAU Package of Practices (Composite category — species-specific ETc not aggregated)",
        "water_notes": "Composite group (cowpea, brinjal, bhindi, amaranthus, cucumber); duration and exact m3/ha vary by species.",
        "seasons": [],
    },
    "tapioca": {
        "is_perennial": False,
        "is_composite_group": False,
        "duration_days_min": 180,
        "duration_days_max": 300,
        "duration_days_typical": 270,
        "duration_source": "KAU Package of Practices (Cassava/Tapioca: short-duration 6-7 mo, main 9-10 mo)",
        "duration_source_id": "kau_pop",
        "water_mm_min": None,
        "water_mm_max": None,
        "water_mm_typical": None,
        "water_source": "KAU Package of Practices (Predominantly rainfed in Kerala; supplemental furrow irrigation only during dry spells)",
        "water_notes": "Grown mainly rainfed in Kerala per KAU PoP; exact volumetric m3/ha requirement is not standardized as a mandatory irrigation figure.",
        "seasons": [
            CropSeasonSpec(
                season_name="VIRIPPU",
                suitability_tier="PRIMARY",
                planting_months=(4, 5),
                harvest_months=(1, 2, 3),
                source="KAU Package of Practices (Tapioca — SW monsoon planting Apr-May)",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="KHARIF",
                suitability_tier="PRIMARY",
                planting_months=(4, 5, 6),
                harvest_months=(1, 2, 3),
                source="KAU Package of Practices",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="MUNDAKAN",
                suitability_tier="SECONDARY",
                planting_months=(9, 10),
                harvest_months=(6, 7),
                source="KAU Package of Practices (Second NE monsoon slot Sep-Oct)",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="RABI",
                suitability_tier="SECONDARY",
                planting_months=(9, 10, 11),
                harvest_months=None,
                source="KAU Package of Practices",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="ALL_SEASON",
                suitability_tier="PRIMARY",
                planting_months=(2, 3, 4, 5, 9, 10),
                harvest_months=None,
                source="KAU Package of Practices (Apr-May/Sep-Oct rainfed or Feb-Apr irrigated)",
                region="Kerala",
            ),
        ],
    },
    "ginger": {
        "is_perennial": False,
        "is_composite_group": False,
        "duration_days_min": 240,
        "duration_days_max": 270,
        "duration_days_typical": 255,
        "duration_source": "KAU Package of Practices (Ginger: 8-9 months / 240-270 days)",
        "duration_source_id": "kau_pop",
        "water_mm_min": None,
        "water_mm_max": None,
        "water_mm_typical": None,
        "water_source": "KAU Package of Practices (Rainfed pre-monsoon + frequent light pre-monsoon irrigations)",
        "water_notes": "Requires light frequent irrigation before monsoon onset and strict drainage thereafter; no single seasonal m3/ha benchmark in KAU PoP.",
        "seasons": [
            CropSeasonSpec(
                season_name="VIRIPPU",
                suitability_tier="PRIMARY",
                planting_months=(4, 5),
                harvest_months=(1, 2),
                source="KAU Package of Practices (Ginger — Rainfed April pre-monsoon planting)",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="KHARIF",
                suitability_tier="PRIMARY",
                planting_months=(4, 5),
                harvest_months=(1, 2),
                source="KAU Package of Practices",
                region="Kerala",
            ),
            CropSeasonSpec(
                season_name="MUNDAKAN",
                suitability_tier="SECONDARY",
                planting_months=(2, 3),
                harvest_months=(10, 11),
                source="KAU Package of Practices (Irrigated Feb planting for green/vegetable ginger)",
                region="Kerala",
            ),
        ],
    },
}

VERIFIED_REGIONS_IN_CATALOG = {"kerala"}
CATALOG_REFERENCE_DATE = date(2026, 3, 25)

SOURCE_METADATA_BY_ID: Dict[str, SourceReferenceMetadata] = {
    "kau_pop": SourceReferenceMetadata(
        document_title="Package of Practices Recommendations: Crops",
        publisher="Kerala Agricultural University (KAU)",
        publication_edition_or_year="15th Edition",
        section_or_table="Crops (crop-wise agronomic, season, duration & water sections)",
        page_number=None,  # Exact page numbers vary by print/HTML edition and are not hardcoded without page lookup
        url="https://kau.in",
        verification_status=ReferenceVerificationStatus.DOCUMENT_VERIFIED_PAGE_UNVERIFIED,
    ),
    "des_kerala_ecostat": SourceReferenceMetadata(
        document_title="Agricultural Statistics / Area, Production and Productivity Report (EARAS)",
        publisher="Department of Economics & Statistics, Government of Kerala",
        publication_edition_or_year="Annual EARAS series",
        section_or_table="District-wise Area, Production & Productivity (Palakkad)",
        page_number=None,
        url="https://ecostat.kerala.gov.in",
        verification_status=ReferenceVerificationStatus.DOCUMENT_VERIFIED_PAGE_UNVERIFIED,
    ),
    "icar_iior": SourceReferenceMetadata(
        document_title="Groundnut Crop Water Requirement & Irrigation Scheduling Advisory",
        publisher="ICAR — Directorate / Indian Institute of Groundnut Research (ICAR-DGR / IIGR)",
        publication_edition_or_year=None,
        section_or_table="Irrigation management (400-450 mm crop water requirement)",
        page_number=None,
        url="https://icar.org.in",
        verification_status=ReferenceVerificationStatus.DOCUMENT_VERIFIED_PAGE_UNVERIFIED,
    ),
    "icar_research": SourceReferenceMetadata(
        document_title="ICAR Regional Crop Productivity & Soil Acidity Research Bulletins",
        publisher="Indian Council of Agricultural Research (ICAR)",
        publication_edition_or_year=None,
        section_or_table="Rice & tuber regional productivity benchmarks",
        page_number=None,
        url="https://icar.org.in",
        verification_status=ReferenceVerificationStatus.DOCUMENT_VERIFIED_PAGE_UNVERIFIED,
    ),
}


def _build_crop_source_meta(base_id: str, section_override: Optional[str] = None) -> SourceReferenceMetadata:
    base = SOURCE_METADATA_BY_ID.get(base_id)
    if base is None:
        return SourceReferenceMetadata(
            document_title="Unverified Regional Reference",
            verification_status=ReferenceVerificationStatus.UNVERIFIED,
        )
    if section_override:
        return base.model_copy(update={"section_or_table": section_override})
    return base


class CropCatalogAdapter:
    """Builds canonical Phase 1 Crop domain models directly from KERALA_PALAKKAD_CROP_CATALOG."""

    def __init__(self, data_service: Optional[AgriculturalDataService] = None):
        self.data_service = data_service or agricultural_data_service

    @staticmethod
    def is_region_verified(state: str) -> bool:
        return (state or "").strip().lower() in VERIFIED_REGIONS_IN_CATALOG

    def to_canonical_crop(self, crop_name: str, *, state: str = "Kerala", district: str = "Palakkad") -> Optional[Crop]:
        """Adapts an existing CropAgronomicProfile into a strongly typed canonical Crop model."""
        profile: Optional[CropAgronomicProfile] = self.data_service.get_crop_profile(crop_name)
        if profile is None:
            return None

        supp = KAU_ICAR_SUPPLEMENTAL_METADATA.get(profile.crop_id, {})
        primary_citation = "; ".join(profile.source_citations) if profile.source_citations else "KAU Package of Practices"
        is_composite = bool(supp.get("is_composite_group", False))
        is_perennial = bool(supp.get("is_perennial", False))

        # 1. Total Crop Water Demand Observation (strictly m3/ha; distinct from net irrigation requirement)
        w_min_mm = supp.get("water_mm_min")
        w_max_mm = supp.get("water_mm_max")
        w_typ_mm = supp.get("water_mm_typical")
        w_min_m3 = millimetres_to_m3_per_ha(w_min_mm) if w_min_mm is not None else None
        w_max_m3 = millimetres_to_m3_per_ha(w_max_mm) if w_max_mm is not None else None
        water_meta = _build_crop_source_meta(
            "icar_iior" if profile.crop_id == "groundnut" else "kau_pop",
            section_override=f"Crops — {profile.crop_name}: Water & Irrigation Management",
        )
        w_min_obs = (
            ProvenanceObservation[float](
                value=w_min_m3,
                unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                source=supp.get("water_source", primary_citation),
                source_id=water_meta.publisher,
                region="Kerala",
                observation_date=CATALOG_REFERENCE_DATE,
                data_quality=DataQuality.HISTORICAL,
                missing_status=MissingDataStatus.AVAILABLE,
                original_value=w_min_mm,
                original_unit="mm",
                conversion_method="1 mm water depth over 1 ha = 10 m3/ha (mm * 10)",
                source_metadata=water_meta,
            )
            if w_min_mm is not None
            else None
        )
        w_max_obs = (
            ProvenanceObservation[float](
                value=w_max_m3,
                unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                source=supp.get("water_source", primary_citation),
                source_id=water_meta.publisher,
                region="Kerala",
                observation_date=CATALOG_REFERENCE_DATE,
                data_quality=DataQuality.HISTORICAL,
                missing_status=MissingDataStatus.AVAILABLE,
                original_value=w_max_mm,
                original_unit="mm",
                conversion_method="1 mm water depth over 1 ha = 10 m3/ha (mm * 10)",
                source_metadata=water_meta,
            )
            if w_max_mm is not None
            else None
        )

        if w_typ_mm is not None:
            water_obs = ProvenanceObservation[float](
                value=millimetres_to_m3_per_ha(w_typ_mm),
                unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                source=supp.get("water_source", primary_citation),
                source_id="icar_iior" if profile.crop_id == "groundnut" else "kau_pop",
                region="Kerala",
                observation_date=CATALOG_REFERENCE_DATE,
                data_quality=DataQuality.HISTORICAL,
                missing_status=MissingDataStatus.AVAILABLE,
                original_value=f"{w_min_mm}-{w_max_mm} (midpoint {w_typ_mm})" if w_min_mm and w_max_mm else w_typ_mm,
                original_unit="mm",
                conversion_method="Arithmetic midpoint of verified mm range * 10 = m3/ha (1 mm * 1 ha = 10 m3)",
                source_metadata=water_meta,
                notes=supp.get("water_notes"),
            )
        else:
            m_stat = (
                MissingDataStatus.COMPOSITE_UNSPECIFIED
                if is_composite
                else MissingDataStatus.UNVERIFIED_IN_LITERATURE
            )
            water_obs = missing_observation(
                unit=CanonicalUnit.CUBIC_METRE_PER_HA,
                missing_status=m_stat,
                source=supp.get("water_source"),
                source_id="kau_pop",
                region="Kerala",
                source_metadata=water_meta,
                notes=supp.get("water_notes"),
            )

        # 2. Duration Observation (days; None for perennial Coconut and composite Vegetables)
        dur_typ = supp.get("duration_days_typical")
        dur_meta = _build_crop_source_meta(
            "kau_pop",
            section_override=f"Crops — {profile.crop_name}: Growth Duration & Varieties",
        )
        if dur_typ is not None:
            dur_obs = ProvenanceObservation[int](
                value=int(dur_typ),
                unit=CanonicalUnit.DAYS.value,
                source=supp.get("duration_source", primary_citation),
                source_id=supp.get("duration_source_id", "kau_pop"),
                region="Kerala",
                observation_date=CATALOG_REFERENCE_DATE,
                data_quality=DataQuality.HISTORICAL,
                missing_status=MissingDataStatus.AVAILABLE,
                original_value=f"{supp.get('duration_days_min')}-{supp.get('duration_days_max')} (representative {dur_typ})",
                original_unit="days",
                conversion_method="Direct canonical unit (days); representative typical variety cycle",
                source_metadata=dur_meta,
            )
        else:
            dur_obs = missing_observation(
                unit=CanonicalUnit.DAYS,
                missing_status=(
                    MissingDataStatus.COMPOSITE_UNSPECIFIED
                    if is_composite
                    else MissingDataStatus.UNVERIFIED_IN_LITERATURE
                ),
                source=supp.get("duration_source"),
                source_id="kau_pop",
                region="Kerala",
                source_metadata=dur_meta,
            )

        # 3. Expected Yield Observation (t/ha)
        yield_src_id = profile.source_ids[0] if profile.source_ids else "des_kerala_ecostat"
        yield_meta = _build_crop_source_meta(
            yield_src_id,
            section_override=f"District Productivity Benchmark — {profile.crop_name} (Palakkad, Kerala)",
        )
        if profile.baseline_yield_point_t_ha is not None:
            yield_obs = ProvenanceObservation[float](
                value=float(profile.baseline_yield_point_t_ha),
                unit=CanonicalUnit.TONNE_PER_HA.value,
                source=primary_citation,
                source_id=yield_src_id,
                region="Kerala / Palakkad",
                observation_date=CATALOG_REFERENCE_DATE,
                data_quality=DataQuality.HISTORICAL,
                missing_status=MissingDataStatus.AVAILABLE,
                original_value=float(profile.baseline_yield_point_t_ha),
                original_unit="t/ha",
                conversion_method="Direct canonical unit (tonnes/hectare)",
                source_metadata=yield_meta,
                notes=profile.yield_notes,
            )
        else:
            yield_obs = missing_observation(
                unit=CanonicalUnit.TONNE_PER_HA,
                missing_status=MissingDataStatus.UNIT_INCOMPATIBLE,
                source=primary_citation,
                source_id=yield_src_id,
                region="Kerala / Palakkad",
                source_metadata=yield_meta,
                notes=profile.yield_notes,
            )

        # 4. Recommended field plot area vs verified biological minimum viable area
        rec_area_obs = ProvenanceObservation[float](
            value=float(profile.min_recommended_area_ha),
            unit=CanonicalUnit.HECTARE.value,
            source="Agry-Key Catalog Advisory Plot Guideline (derived from KAU/DES typical farm plot scale)",
            source_id="kau_pop",
            region="Kerala / Palakkad",
            observation_date=CATALOG_REFERENCE_DATE,
            data_quality=DataQuality.ESTIMATED,
            missing_status=MissingDataStatus.AVAILABLE,
            original_value=float(profile.min_recommended_area_ha),
            original_unit="ha",
            conversion_method="Direct canonical unit (ha); advisory field-plot benchmark, NOT a biological hard limit",
            source_metadata=_build_crop_source_meta(
                "kau_pop",
                section_override="Field-plot scale reference (page unverified; advisory only)",
            ),
        )
        min_viable_obs = missing_observation(
            unit=CanonicalUnit.HECTARE,
            missing_status=MissingDataStatus.UNVERIFIED_IN_LITERATURE,
            region="Kerala / Palakkad",
            notes="No verified biological or statutory minimum viable planting area threshold is documented in catalog.",
        )

        agronomic = CropAgronomicRequirements(
            crop_id=profile.crop_id,
            crop_name=profile.crop_name,
            canonical_market_name=profile.canonical_market_name,
            category=profile.category,
            region_scope="Kerala / Palakkad",
            is_perennial=is_perennial,
            is_composite_group=is_composite,
            soil_suitability=SoilSuitabilitySpec(
                preferred_soils=profile.preferred_soils,
                tolerable_soils=profile.tolerable_soils,
                ph_optimal=profile.ph_optimal,
                ph_tolerable=profile.ph_tolerable,
                nutrient_demand=profile.nutrient_demand,
                drainage_preference=profile.drainage_preference,
                acidity_management_note=profile.acidity_management_note,
                source=primary_citation,
                region="Kerala / Palakkad",
            ),
            water_requirement=WaterRequirementSpec(
                qualitative_demand=profile.water_requirement,
                irrigation_essential=profile.irrigation_essential,
                total_crop_water_demand_m3_per_ha=water_obs,
                min_total_water_m3_per_ha=w_min_m3,
                max_total_water_m3_per_ha=w_max_m3,
                min_water_range_observation=w_min_obs,
                max_water_range_observation=w_max_obs,
                rainfall_optimal_mm=profile.rainfall_optimal_mm,
                rainfall_tolerable_mm=profile.rainfall_tolerable_mm,
                notes=supp.get("water_notes"),
            ),
            season_specs=list(supp.get("seasons", [])),
            suitable_seasons=profile.suitable_seasons,
            secondary_seasons=profile.secondary_seasons,
            temp_optimal_c=profile.temp_optimal_c,
            temp_tolerable_c=profile.temp_tolerable_c,
            humidity_optimal_pct=profile.humidity_optimal_pct,
            duration_days=dur_obs,
            duration_days_min=supp.get("duration_days_min"),
            duration_days_max=supp.get("duration_days_max"),
            min_viable_area_ha=min_viable_obs,
            recommended_min_area_ha=rec_area_obs,
            source_ids=profile.source_ids,
            source_citations=profile.source_citations,
        )

        expected_yield = ExpectedYieldSpec(
            expected_yield_t_ha=yield_obs,
            min_t_ha=profile.baseline_yield_min_t_ha,
            max_t_ha=profile.baseline_yield_max_t_ha,
            sufficiency=profile.yield_data_sufficiency,
            notes=profile.yield_notes,
        )

        return Crop(
            crop_id=profile.crop_id,
            crop_name=profile.crop_name,
            canonical_market_name=profile.canonical_market_name,
            category=profile.category,
            region=f"{district}, {state}",
            agronomic_requirements=agronomic,
            expected_yield=expected_yield,
        )

    def list_canonical_crops(self, *, state: str = "Kerala", district: str = "Palakkad") -> List[Crop]:
        out: List[Crop] = []
        for profile in self.data_service.list_supported_crops():
            crop = self.to_canonical_crop(profile.crop_name, state=state, district=district)
            if crop is not None:
                out.append(crop)
        return out


crop_catalog_adapter = CropCatalogAdapter()
