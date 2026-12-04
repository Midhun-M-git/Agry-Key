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
    SoilSuitabilitySpec,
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

        # 1. Volumetric Water Observation (strictly m3/ha; NEVER defaulted to 0 if unverified)
        w_min_mm = supp.get("water_mm_min")
        w_max_mm = supp.get("water_mm_max")
        w_typ_mm = supp.get("water_mm_typical")
        w_min_m3 = millimetres_to_m3_per_ha(w_min_mm) if w_min_mm is not None else None
        w_max_m3 = millimetres_to_m3_per_ha(w_max_mm) if w_max_mm is not None else None

        if w_typ_mm is not None:
            water_obs = ProvenanceObservation[float](
                value=millimetres_to_m3_per_ha(w_typ_mm),
                unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                source=supp.get("water_source", primary_citation),
                source_id="kau_pop",
                region="Kerala",
                observation_date=CATALOG_REFERENCE_DATE,
                data_quality=DataQuality.HISTORICAL,
                missing_status=MissingDataStatus.AVAILABLE,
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
                region="Kerala",
                notes=supp.get("water_notes"),
            )

        # 2. Duration Observation (days; None for perennial Coconut and composite Vegetables)
        dur_typ = supp.get("duration_days_typical")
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
                region="Kerala",
            )

        # 3. Expected Yield Observation (t/ha)
        if profile.baseline_yield_point_t_ha is not None:
            yield_obs = ProvenanceObservation[float](
                value=float(profile.baseline_yield_point_t_ha),
                unit=CanonicalUnit.TONNE_PER_HA.value,
                source=primary_citation,
                source_id=profile.source_ids[0] if profile.source_ids else None,
                region="Kerala / Palakkad",
                observation_date=CATALOG_REFERENCE_DATE,
                data_quality=DataQuality.HISTORICAL,
                missing_status=MissingDataStatus.AVAILABLE,
                notes=profile.yield_notes,
            )
        else:
            yield_obs = missing_observation(
                unit=CanonicalUnit.TONNE_PER_HA,
                missing_status=MissingDataStatus.UNIT_INCOMPATIBLE,
                source=primary_citation,
                region="Kerala / Palakkad",
                notes=profile.yield_notes,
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
                water_requirement_m3_per_ha=water_obs,
                min_water_m3_per_ha=w_min_m3,
                max_water_m3_per_ha=w_max_m3,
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
            min_recommended_area_ha=profile.min_recommended_area_ha,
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
