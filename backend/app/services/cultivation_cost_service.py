"""Modular Cultivation Cost Estimation Service (Phase 4).

Computes crop-specific cultivation expenses across 13 standardized categories with strict
provenance separation:
1. Farmer-provided actual costs (strict precedence; never overwritten)
2. Verified official DB benchmarks (CultivationCostRecord, CropCost, TransportCostIndex)
3. Optional indicative Scale-of-Finance estimates (SLTC Kerala / NABARD + DES Kerala cost
   structure; only computed when explicitly requested and clearly marked ESTIMATED / LOW confidence)
4. Missing expense categories (tracked explicitly; never silently fabricated)

Supports exact Decimal conversions across INR/acre, INR/hectare, and total farm area.
"""

from decimal import Decimal, ROUND_HALF_UP
import logging
from typing import Any, Dict, List, Literal, Optional, Tuple

from sqlalchemy.orm import Session

from sqlalchemy import func
from app.intelligence.processing.evidence import today_ist
from app.intelligence.constants import DataQuality
from app.intelligence.ingestion.fuel_ingestor import calculate_transport_cost, fuel_ingestor
from app.intelligence.processing.normalizer import normalize_district_name, normalize_state_name
from app.models.economics import CropCost, CultivationCostRecord, TransportCostIndex
from app.services.agricultural_data_service import agricultural_data_service
from app.services.financial_crop_optimizer import FinancialCropOptimizer

logger = logging.getLogger(__name__)

ACRES_PER_HECTARE = Decimal("2.4710538")
HECTARES_PER_ACRE = Decimal("0.40468564")
TWO_PLACES = Decimal("0.01")

# 13 Standardized Paid-out Cultivation Cost Categories (CACP Cost A2 convention)
COST_CATEGORIES: Tuple[str, ...] = (
    "land_preparation",
    "seeds_and_seedlings",
    "sowing_and_planting",
    "organic_fertilizers",
    "chemical_fertilizers",
    "irrigation_and_water",
    "labour",
    "pest_and_disease_management",
    "equipment_and_machinery",
    "harvesting",
    "packaging",
    "transportation",
    "miscellaneous",
)
A2_COST_CATEGORIES: Tuple[str, ...] = COST_CATEGORIES
FAMILY_LABOUR_CATEGORIES: Tuple[str, ...] = ("family_labour_imputed",)
C2_FIXED_CATEGORIES: Tuple[str, ...] = ("land_rent_opportunity", "interest_on_working_capital")
OPTIONAL_COST_CATEGORIES: Tuple[str, ...] = (
    "family_labour_imputed",
    "land_rent_opportunity",
    "interest_on_working_capital",
    "crop_insurance",
)
ALL_COST_CATEGORIES: Tuple[str, ...] = A2_COST_CATEGORIES + OPTIONAL_COST_CATEGORIES
CostBasisType = Literal["A2", "A2+FL", "C2"]
VALID_COST_BASES: Tuple[str, ...] = ("A2", "A2+FL", "C2")

COST_CATEGORY_LABELS: Dict[str, str] = {
    "land_preparation": "Land preparation",
    "seeds_and_seedlings": "Seeds and seedlings",
    "sowing_and_planting": "Sowing and planting",
    "organic_fertilizers": "Organic fertilizers",
    "chemical_fertilizers": "Chemical fertilizers",
    "irrigation_and_water": "Irrigation and water",
    "labour": "Labour",
    "pest_and_disease_management": "Pest and disease management",
    "equipment_and_machinery": "Equipment and machinery",
    "harvesting": "Harvesting",
    "packaging": "Packaging",
    "transportation": "Transportation",
    "miscellaneous": "Miscellaneous expenses",
    "family_labour_imputed": "Imputed family labour",
    "land_rent_opportunity": "Land rent / opportunity cost",
    "interest_on_working_capital": "Interest on working / fixed capital",
    "crop_insurance": "Crop insurance premium",
}

# Aliases mapping DB/legacy category names cleanly into the 13 standard categories
COST_CATEGORY_ALIASES: Dict[str, str] = {
    "land_preparation": "land_preparation",
    "land_prep": "land_preparation",
    "ploughing": "land_preparation",
    "seed": "seeds_and_seedlings",
    "seeds": "seeds_and_seedlings",
    "seeds_and_seedlings": "seeds_and_seedlings",
    "planting_material": "seeds_and_seedlings",
    "suckers": "seeds_and_seedlings",
    "sowing": "sowing_and_planting",
    "planting": "sowing_and_planting",
    "transplanting": "sowing_and_planting",
    "sowing_and_planting": "sowing_and_planting",
    "organic_fertilizer": "organic_fertilizers",
    "organic_fertilizers": "organic_fertilizers",
    "manure": "organic_fertilizers",
    "fym": "organic_fertilizers",
    "fertilizer": "chemical_fertilizers",
    "fertilizers": "chemical_fertilizers",
    "chemical_fertilizer": "chemical_fertilizers",
    "chemical_fertilizers": "chemical_fertilizers",
    "npk": "chemical_fertilizers",
    "irrigation": "irrigation_and_water",
    "irrigation_and_water": "irrigation_and_water",
    "water": "irrigation_and_water",
    "labor": "labour",
    "labour": "labour",
    "hired_labour": "labour",
    "human_labour": "labour",
    "weeding": "labour",
    "pesticide": "pest_and_disease_management",
    "plant_protection": "pest_and_disease_management",
    "pest_and_disease_management": "pest_and_disease_management",
    "equipment": "equipment_and_machinery",
    "machinery": "equipment_and_machinery",
    "machine_labour": "equipment_and_machinery",
    "equipment_and_machinery": "equipment_and_machinery",
    "harvest": "harvesting",
    "harvesting": "harvesting",
    "threshing": "harvesting",
    "packaging": "packaging",
    "packing": "packaging",
    "bags": "packaging",
    "transport": "transportation",
    "transportation": "transportation",
    "freight": "transportation",
    "misc": "miscellaneous",
    "miscellaneous": "miscellaneous",
    "miscellaneous_expenses": "miscellaneous",
    "family_labour": "family_labour_imputed",
    "family_labour_imputed": "family_labour_imputed",
    "imputed_family_labour": "family_labour_imputed",
    "own_labour": "family_labour_imputed",
    "land_rent": "land_rent_opportunity",
    "land_rent_opportunity": "land_rent_opportunity",
    "rental_value_of_land": "land_rent_opportunity",
    "opportunity_cost": "land_rent_opportunity",
    "interest": "interest_on_working_capital",
    "interest_on_working_capital": "interest_on_working_capital",
    "interest_on_fixed_capital": "interest_on_working_capital",
    "working_capital_interest": "interest_on_working_capital",
    "insurance": "crop_insurance",
    "crop_insurance": "crop_insurance",
    "pmfby": "crop_insurance",
}


# Official Kerala SLTC / NABARD-aligned Scale of Finance Aggregate Reference Benchmarks (INR / acre)
# Strictly aggregate credit benchmarks published via Kerala State Co-operative Bank (kerala.bank.in) & NABARD SLTC Kerala.
OFFICIAL_SCALE_OF_FINANCE_KERALA: Dict[str, Dict[str, Any]] = {
    "paddy": {
        "crop_name": "Paddy",
        "amount_per_acre_inr": Decimal("55000.00"),
        "range_per_acre_inr": {"min": 45000.0, "standard": 55000.0, "max": 65000.0},
        "variants_note": "HYV Virippu/Mundakan ₹50,000/acre; Local/General ₹55,000/acre; Puncha high-input ₹65,000/acre",
        "source": "SLTC Kerala / NABARD KCC Scale of Finance (Kerala State Co-operative Bank)",
        "url": "https://kerala.bank.in",
        "publication_date": "2025-2026",
        "geographic_applicability": "Kerala (Statewide SLTC benchmark)",
        "unit": "INR/acre",
        "reference_period": "Per crop season (Virippu / Mundakan / Puncha)",
    },
    "banana": {
        "crop_name": "Banana",
        "amount_per_acre_inr": Decimal("300000.00"),
        "range_per_acre_inr": {"min": 210000.0, "standard": 300000.0, "max": 320000.0},
        "variants_note": "Nendran/Red ₹3,00,000/acre; Other varieties ₹2,90,000/acre; Ratoon ₹2,10,000/acre",
        "source": "SLTC Kerala / NABARD KCC Scale of Finance (Kerala State Co-operative Bank)",
        "url": "https://kerala.bank.in",
        "publication_date": "2025-2026",
        "geographic_applicability": "Kerala (Statewide SLTC benchmark)",
        "unit": "INR/acre",
        "reference_period": "Per crop cycle (10-12 months)",
    },
    "coconut": {
        "crop_name": "Coconut",
        "amount_per_acre_inr": Decimal("90000.00"),
        "range_per_acre_inr": {"min": 80000.0, "standard": 90000.0, "max": 100000.0},
        "variants_note": "Rain-fed maintenance ₹80,000/acre; Irrigated ₹1,00,000/acre",
        "source": "SLTC Kerala / NABARD KCC Scale of Finance (Kerala State Co-operative Bank)",
        "url": "https://kerala.bank.in",
        "publication_date": "2025-2026",
        "geographic_applicability": "Kerala (Statewide SLTC benchmark)",
        "unit": "INR/acre",
        "reference_period": "Annual maintenance cycle (bearing palms)",
    },
    "groundnut": {
        "crop_name": "Groundnut",
        "amount_per_acre_inr": Decimal("33000.00"),
        "range_per_acre_inr": {"min": 27500.0, "standard": 33000.0, "max": 38500.0},
        "variants_note": "Rain-fed ₹27,500/acre; Irrigated ₹38,500/acre",
        "source": "SLTC Kerala / NABARD KCC Scale of Finance (Kerala State Co-operative Bank)",
        "url": "https://kerala.bank.in",
        "publication_date": "2025-2026",
        "geographic_applicability": "Kerala (Statewide SLTC benchmark)",
        "unit": "INR/acre",
        "reference_period": "Per crop season",
    },
    "vegetables": {
        "crop_name": "Vegetables",
        "amount_per_acre_inr": Decimal("200000.00"),
        "range_per_acre_inr": {"min": 183000.0, "standard": 200000.0, "max": 300000.0},
        "variants_note": "Cool season ₹1,83,000/acre; General ₹2,00,000/acre; Pandal vegetables ₹3,00,000/acre",
        "source": "SLTC Kerala / NABARD KCC Scale of Finance (Kerala State Co-operative Bank)",
        "url": "https://kerala.bank.in",
        "publication_date": "2025-2026",
        "geographic_applicability": "Kerala (Statewide SLTC benchmark)",
        "unit": "INR/acre",
        "reference_period": "Per crop cycle",
    },
    "tapioca": {
        "crop_name": "Tapioca",
        "amount_per_acre_inr": Decimal("89000.00"),
        "range_per_acre_inr": {"min": 75000.0, "standard": 89000.0, "max": 100000.0},
        "variants_note": "Rain-fed ₹75,000-78,000/acre; Standard/Irrigated ₹1,00,000/acre",
        "source": "SLTC Kerala / NABARD KCC Scale of Finance (Kerala State Co-operative Bank)",
        "url": "https://kerala.bank.in",
        "publication_date": "2025-2026",
        "geographic_applicability": "Kerala (Statewide SLTC benchmark)",
        "unit": "INR/acre",
        "reference_period": "Per crop cycle (8-10 months)",
    },
    "ginger": {
        "crop_name": "Ginger",
        "amount_per_acre_inr": Decimal("225000.00"),
        "range_per_acre_inr": {"min": 110000.0, "standard": 225000.0, "max": 225000.0},
        "variants_note": "Intercrop/mulched ₹1,10,000/acre; Standard monocrop ₹2,25,000/acre",
        "source": "SLTC Kerala / NABARD KCC Scale of Finance (Kerala State Co-operative Bank)",
        "url": "https://kerala.bank.in",
        "publication_date": "2025-2026",
        "geographic_applicability": "Kerala (Statewide SLTC benchmark)",
        "unit": "INR/acre",
        "reference_period": "Per crop cycle (8-9 months)",
    },
}

# Structural indicative category shares derived from DES Kerala Cost of Cultivation framework
# (Human labour ~40-50%, fertilizers/manures ~10-20%, crop-specific planting material & protection).
# Used ONLY when caller explicitly sets `allow_scale_of_finance_estimates=True` and marked ESTIMATED / LOW confidence.
DES_STRUCTURAL_SHARES: Dict[str, Dict[str, Decimal]] = {
    "paddy": {
        "land_preparation": Decimal("0.10"), "seeds_and_seedlings": Decimal("0.06"),
        "sowing_and_planting": Decimal("0.11"), "organic_fertilizers": Decimal("0.05"),
        "chemical_fertilizers": Decimal("0.09"), "irrigation_and_water": Decimal("0.04"),
        "labour": Decimal("0.22"), "pest_and_disease_management": Decimal("0.06"),
        "equipment_and_machinery": Decimal("0.10"), "harvesting": Decimal("0.11"),
        "packaging": Decimal("0.02"), "transportation": Decimal("0.02"),
        "miscellaneous": Decimal("0.02"),
    },
    "banana": {
        "land_preparation": Decimal("0.08"), "seeds_and_seedlings": Decimal("0.16"),
        "sowing_and_planting": Decimal("0.06"), "organic_fertilizers": Decimal("0.08"),
        "chemical_fertilizers": Decimal("0.12"), "irrigation_and_water": Decimal("0.07"),
        "labour": Decimal("0.20"), "pest_and_disease_management": Decimal("0.07"),
        "equipment_and_machinery": Decimal("0.03"), "harvesting": Decimal("0.05"),
        "packaging": Decimal("0.02"), "transportation": Decimal("0.03"),
        "miscellaneous": Decimal("0.03"),
    },
    "coconut": {
        "land_preparation": Decimal("0.04"), "seeds_and_seedlings": Decimal("0.02"),
        "sowing_and_planting": Decimal("0.02"), "organic_fertilizers": Decimal("0.14"),
        "chemical_fertilizers": Decimal("0.12"), "irrigation_and_water": Decimal("0.09"),
        "labour": Decimal("0.24"), "pest_and_disease_management": Decimal("0.07"),
        "equipment_and_machinery": Decimal("0.03"), "harvesting": Decimal("0.16"),
        "packaging": Decimal("0.01"), "transportation": Decimal("0.03"),
        "miscellaneous": Decimal("0.03"),
    },
    "groundnut": {
        "land_preparation": Decimal("0.11"), "seeds_and_seedlings": Decimal("0.15"),
        "sowing_and_planting": Decimal("0.09"), "organic_fertilizers": Decimal("0.06"),
        "chemical_fertilizers": Decimal("0.08"), "irrigation_and_water": Decimal("0.06"),
        "labour": Decimal("0.20"), "pest_and_disease_management": Decimal("0.06"),
        "equipment_and_machinery": Decimal("0.05"), "harvesting": Decimal("0.09"),
        "packaging": Decimal("0.02"), "transportation": Decimal("0.02"),
        "miscellaneous": Decimal("0.01"),
    },
    "vegetables": {
        "land_preparation": Decimal("0.08"), "seeds_and_seedlings": Decimal("0.10"),
        "sowing_and_planting": Decimal("0.07"), "organic_fertilizers": Decimal("0.10"),
        "chemical_fertilizers": Decimal("0.10"), "irrigation_and_water": Decimal("0.07"),
        "labour": Decimal("0.23"), "pest_and_disease_management": Decimal("0.08"),
        "equipment_and_machinery": Decimal("0.03"), "harvesting": Decimal("0.07"),
        "packaging": Decimal("0.02"), "transportation": Decimal("0.03"),
        "miscellaneous": Decimal("0.02"),
    },
    "tapioca": {
        "land_preparation": Decimal("0.12"), "seeds_and_seedlings": Decimal("0.09"),
        "sowing_and_planting": Decimal("0.08"), "organic_fertilizers": Decimal("0.09"),
        "chemical_fertilizers": Decimal("0.09"), "irrigation_and_water": Decimal("0.04"),
        "labour": Decimal("0.24"), "pest_and_disease_management": Decimal("0.04"),
        "equipment_and_machinery": Decimal("0.04"), "harvesting": Decimal("0.10"),
        "packaging": Decimal("0.02"), "transportation": Decimal("0.03"),
        "miscellaneous": Decimal("0.02"),
    },
    "ginger": {
        "land_preparation": Decimal("0.09"), "seeds_and_seedlings": Decimal("0.24"),
        "sowing_and_planting": Decimal("0.07"), "organic_fertilizers": Decimal("0.11"),
        "chemical_fertilizers": Decimal("0.07"), "irrigation_and_water": Decimal("0.04"),
        "labour": Decimal("0.17"), "pest_and_disease_management": Decimal("0.07"),
        "equipment_and_machinery": Decimal("0.02"), "harvesting": Decimal("0.06"),
        "packaging": Decimal("0.02"), "transportation": Decimal("0.02"),
        "miscellaneous": Decimal("0.02"),
    },
}


def _round_money(val: Decimal) -> Decimal:
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def normalize_cost_category(raw_category: Optional[str]) -> Optional[str]:
    if not raw_category:
        return None
    key = raw_category.strip().lower().replace(" ", "_").replace("-", "_")
    return COST_CATEGORY_ALIASES.get(key)


def normalize_cost_basis(raw_basis: Optional[str]) -> CostBasisType:
    """Normalizes requested CACP cost basis ('A2', 'A2+FL', 'C2'), defaulting to 'A2'."""
    if raw_basis is None:
        return "A2"
    cleaned = str(raw_basis).strip().upper().replace(" ", "")
    if cleaned in ("A2", "A2+FL", "C2"):
        return cleaned  # type: ignore[return-value]
    raise ValueError(f"Unsupported cost_basis '{raw_basis}'. Expected one of: {', '.join(VALID_COST_BASES)}.")


def build_default_optional_cost_observations() -> Dict[str, Any]:
    """Returns empty NOT_PROVIDED ProvenanceObservation entries for extended CACP cost categories."""
    from app.intelligence.decision.models import MissingDataStatus, ProvenanceObservation

    return {
        cat: ProvenanceObservation(
            value=None,
            unit="INR/ha",
            source="Not provided (human-owned CACP extended category)",
            source_id="CACP_OPTIONAL_COST_NOT_PROVIDED",
            missing_status=MissingDataStatus.NOT_PROVIDED,
        )
        for cat in OPTIONAL_COST_CATEGORIES
    }


def convert_to_per_acre_and_ha(
    amount: Decimal,
    unit: str,
    area_acres: Optional[Decimal] = None,
) -> Tuple[Decimal, Decimal]:
    """Converts an expense amount from INR/acre, INR/hectare, or TOTAL_INR into (per_acre, per_ha)."""
    u = (unit or "INR/acre").strip().lower().replace(" ", "")
    if u in ("inr/acre", "rs/acre", "acre", "per_acre"):
        per_acre = amount
        per_ha = amount * ACRES_PER_HECTARE
    elif u in ("inr/hectare", "inr/ha", "rs/hectare", "rs/ha", "hectare", "ha", "per_hectare"):
        per_ha = amount
        per_acre = amount / ACRES_PER_HECTARE
    elif u in ("total_inr", "total", "inr", "rs"):
        if area_acres is None or area_acres <= Decimal("0"):
            raise ValueError("Cultivation area > 0 is required to convert 'TOTAL_INR' costs to per-acre/hectare.")
        per_acre = amount / area_acres
        per_ha = per_acre * ACRES_PER_HECTARE
    else:
        raise ValueError(f"Unsupported cost unit '{unit}'. Use 'INR/acre', 'INR/hectare', or 'TOTAL_INR'.")

    return _round_money(per_acre), _round_money(per_ha)


class CultivationCostService:
    """Computes transparent 13-category cultivation cost breakdowns for Kerala / Palakkad crops."""

    COST_DATA_SOURCES: List[Dict[str, Any]] = [
        {
            "source_id": "sltc_kerala_nabard",
            "name": "SLTC Kerala / NABARD-aligned Scale of Finance (Kerala State Co-operative Bank)",
            "url": "https://kerala.bank.in",
            "publication_date": "2025-2026",
            "geographic_applicability": "Kerala",
            "licensing": "Public KCC institutional scale benchmark; attribution required",
        },
        {
            "source_id": "des_kerala_cost",
            "name": "DES Kerala — Report on the Cost of Cultivation of Important Crops in Kerala",
            "url": "https://ecostat.kerala.gov.in",
            "publication_date": "Annual EARAS series",
            "geographic_applicability": "Kerala state & districts",
            "licensing": "Government of Kerala / Crown copyright; attribution required; bulk redistribution restricted",
        },
        {
            "source_id": "kau_pop_cost",
            "name": "Kerala Agricultural University (KAU) — Package of Practices & Input Norms",
            "url": "https://kau.in",
            "publication_date": "15th Ed. / current",
            "geographic_applicability": "Kerala agro-climatic zones",
            "licensing": "CC BY-SA 4.0; mandatory KAU citation",
        },
        {
            "source_id": "cultivation_cost_records_db",
            "name": "Verified Database Cost Benchmarks (cultivation_cost_records / crop_costs / transport_cost_index)",
            "url": "",
            "publication_date": "Observation effective_date / last_updated",
            "geographic_applicability": "State & District specific",
            "licensing": "Internal verified database store",
        },
    ]

    @staticmethod
    def _resolve_area(
        area_acres: Optional[float],
        area_ha: Optional[float],
    ) -> Tuple[Optional[Decimal], Optional[Decimal], Optional[str]]:
        if area_acres is not None:
            ac = Decimal(str(area_acres))
            ha = ac * HECTARES_PER_ACRE
            return ac, ha, "acres"
        if area_ha is not None:
            ha = Decimal(str(area_ha))
            ac = ha * ACRES_PER_HECTARE
            return ac, ha, "hectares"
        return None, None, None

    @staticmethod
    def _load_db_category_benchmarks(
        db: Optional[Session],
        crop_names: List[str],
        state: str,
        district: str,
        season: Optional[str] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """Loads verified category benchmarks from CultivationCostRecord and CropCost tables."""
        benchmarks: Dict[str, Dict[str, Any]] = {}
        if db is None:
            return benchmarks

        # 1. CultivationCostRecord (granular per-category records, prioritized highest)
        rows = (
            db.query(CultivationCostRecord)
            .filter(
                func.lower(CultivationCostRecord.state) == state.strip().lower(),
                func.lower(CultivationCostRecord.district) == district.strip().lower(),
                CultivationCostRecord.active_on(today_ist()),
            )
            .order_by(func.coalesce(CultivationCostRecord.effective_from, CultivationCostRecord.effective_date).desc(),
                      CultivationCostRecord.fetched_at.desc(), CultivationCostRecord.id.desc())
            .all()
        )
        lower_names = {n.lower() for n in crop_names if n}
        target_season = season.strip().upper() if season else None
        # Sort so exact season matches come before season-agnostic (None); skip mismatched seasons
        def _season_rank(r: CultivationCostRecord) -> Optional[int]:
            r_season = r.season.strip().upper() if r.season else None
            if target_season:
                if r_season == target_season:
                    return 0
                if r_season is None:
                    return 1
                return None
            return 0 if r_season is None else 1

        ranked_rows: List[Tuple[int, CultivationCostRecord]] = []
        for r in rows:
            if r.crop.strip().lower() not in lower_names:
                continue
            rank = _season_rank(r)
            if rank is not None:
                ranked_rows.append((rank, r))
        ranked_rows.sort(key=lambda item: item[0])

        for _, r in ranked_rows:
            std_cat = normalize_cost_category(r.cost_category)
            if not std_cat or std_cat in benchmarks:
                continue
            if (r.unit or "").strip().lower() not in ("inr/acre", "rs/acre", "inr/hectare", "rs/hectare", "inr/ha"):
                continue
            per_acre, per_ha = convert_to_per_acre_and_ha(Decimal(str(r.amount)), r.unit)
            benchmarks[std_cat] = {
                "category": std_cat,
                "label": COST_CATEGORY_LABELS[std_cat],
                "per_acre_inr": per_acre,
                "per_hectare_inr": per_ha,
                "provenance_type": "OFFICIAL_BENCHMARK",
                "metadata": {
                    "source": r.source,
                    "effective_from": (r.effective_from or r.effective_date).isoformat(),
                    "effective_to": r.effective_to.isoformat() if r.effective_to else None,
                    "publication_date": r.effective_date.isoformat() if r.effective_date else None,
                    "geographic_applicability": f"{r.district}, {r.state}",
                    "crop": r.crop,
                    "season": r.season,
                    "cost_category": std_cat,
                    "unit": r.unit,
                    "reference_period": r.effective_date.isoformat() if r.effective_date else "Recorded observation",
                    "data_quality": r.data_quality,
                },
            }

        # 2. Legacy/summary CropCost table (seed, chemical fertilizer, labour, irrigation)
        cost_row = None
        for cname in crop_names:
            cost_row = (
                db.query(CropCost)
                .filter(
                    CropCost.crop_name.ilike(cname),
                    CropCost.state.ilike(f"%{state}%"),
                    CropCost.district.ilike(f"%{district}%"),
                )
                .order_by(CropCost.created_at.desc())
                .first()
            )
            if cost_row:
                break

        if cost_row:
            ref_date = cost_row.last_updated.date().isoformat() if cost_row.last_updated else None
            src = cost_row.source_reference or "Database CropCost Benchmark"
            legacy_pairs = [
                ("seeds_and_seedlings", cost_row.seed_cost_per_acre),
                ("chemical_fertilizers", cost_row.fertilizer_cost_per_acre),
                ("labour", cost_row.labor_cost_per_acre),
                ("irrigation_and_water", cost_row.irrigation_cost_per_acre),
            ]
            for cat_key, val in legacy_pairs:
                if cat_key in benchmarks or val is None or Decimal(str(val)) <= Decimal("0"):
                    continue
                per_acre, per_ha = convert_to_per_acre_and_ha(Decimal(str(val)), "INR/acre")
                benchmarks[cat_key] = {
                    "category": cat_key,
                    "label": COST_CATEGORY_LABELS[cat_key],
                    "per_acre_inr": per_acre,
                    "per_hectare_inr": per_ha,
                    "provenance_type": "OFFICIAL_BENCHMARK",
                    "metadata": {
                        "source": src,
                        "publication_date": ref_date,
                        "geographic_applicability": f"{cost_row.district}, {cost_row.state}",
                        "crop": cost_row.crop_name,
                        "cost_category": cat_key,
                        "unit": "INR/acre",
                        "reference_period": ref_date or "Crop cycle",
                        "data_quality": DataQuality.HISTORICAL.value,
                    },
                }

        return benchmarks

    def estimate_cost(
        self,
        *,
        crop_name: str,
        state: str = "Kerala",
        district: str = "Palakkad",
        area_acres: Optional[float] = None,
        area_ha: Optional[float] = None,
        farmer_costs: Optional[List[Dict[str, Any]]] = None,
        mandi_distance_km: Optional[float] = None,
        expected_yield_t_ha: Optional[float] = None,
        vehicle_efficiency_km_per_litre: Optional[float] = None,
        vehicle_capacity_tonnes: Optional[float] = None,
        tolls_inr: float = 0.0,
        driver_charges_inr: float = 0.0,
        loading_unloading_inr: float = 0.0,
        season: Optional[str] = None,
        allow_scale_of_finance_estimates: bool = False,
        scale_variant_multiplier: float = 1.0,
        cost_basis: Optional[str] = None,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        """
        Calculates transparent 13-category cultivation costs with strict precedence:
        Farmer-Provided > Official DB Benchmark > Optional Estimated Split (if opted in) > Missing.
        """
        norm_state = normalize_state_name(state) if state else "Kerala"
        norm_district = normalize_district_name(district) if district else "Palakkad"
        profile = agricultural_data_service.get_crop_profile(crop_name)

        resolved_crop_name = profile.crop_name if profile else crop_name.strip()
        crop_id = profile.crop_id if profile else resolved_crop_name.lower().replace(" ", "_")
        lookup_names = (
            [profile.crop_name, profile.canonical_market_name, crop_name.strip()]
            if profile
            else [crop_name.strip()]
        )

        ac_dec, ha_dec, area_unit_orig = self._resolve_area(area_acres, area_ha)
        sof_ref = OFFICIAL_SCALE_OF_FINANCE_KERALA.get(crop_id)

        # Parse & normalize farmer-provided costs first (strict precedence)
        farmer_map: Dict[str, Dict[str, Any]] = {}
        farmer_not_applicable: set = set()
        invalid_farmer_entries: List[str] = []
        for entry in farmer_costs or []:
            raw_cat = entry.get("category")
            std_cat = normalize_cost_category(raw_cat)
            if not std_cat:
                invalid_farmer_entries.append(str(raw_cat))
                continue
            # Explicit farmer attestation that a category does not apply to this
            # crop/cycle (e.g. "packaging" for a crop sold loose). Counted as
            # accounted-for, never as a silent zero and never as missing.
            if entry.get("not_applicable") is True or entry.get("applicable") is False:
                farmer_not_applicable.add(std_cat)
                continue
            amt = Decimal(str(entry["amount"]))
            if amt < Decimal("0"):
                raise ValueError(f"Farmer cost for '{std_cat}' cannot be negative.")
            unit = entry.get("unit") or "INR/acre"
            daily = unit.strip().lower() in ("inr/day", "rs/day")
            if daily:
                days = Decimal(str(entry.get("person_days_per_acre") or "NaN"))
                if std_cat != "labour" or not days.is_finite() or days <= 0:
                    raise ValueError("Daily labour requires positive person_days_per_acre")
                amt *= days
            per_acre, per_ha = convert_to_per_acre_and_ha(amt, "INR/acre" if daily else unit, area_acres=ac_dec)
            farmer_map[std_cat] = {
                "category": std_cat,
                "label": COST_CATEGORY_LABELS[std_cat],
                "per_acre_inr": per_acre,
                "per_hectare_inr": per_ha,
                "provenance_type": "FARMER_PROVIDED",
                "metadata": {
                    "source": "Farmer Input",
                    "publication_date": None,
                    "geographic_applicability": f"{norm_district}, {norm_state}",
                    "crop": resolved_crop_name,
                    "cost_category": std_cat,
                    "unit": unit,
                    **({"person_days_per_acre": float(days), "daily_wage_inr": float(entry["amount"])} if daily else {}),
                    "reference_period": entry.get("notes") or "Farmer-entered current cycle",
                    "entered_by_farmer": True,
                },
            }

        if invalid_farmer_entries:
            raise ValueError(
                f"Unknown cultivation cost category/categories: {', '.join(invalid_farmer_entries)}. "
                f"Supported categories: {', '.join(ALL_COST_CATEGORIES)}"
            )

        resolved_basis = normalize_cost_basis(cost_basis)
        if resolved_basis == "A2":
            active_categories: Tuple[str, ...] = A2_COST_CATEGORIES
        elif resolved_basis == "A2+FL":
            active_categories = A2_COST_CATEGORIES + FAMILY_LABOUR_CATEGORIES
        else:
            active_categories = A2_COST_CATEGORIES + FAMILY_LABOUR_CATEGORIES + C2_FIXED_CATEGORIES

        db_benchmarks = self._load_db_category_benchmarks(db, lookup_names, norm_state, norm_district, season=season)

        # Optional DB TransportCostIndex or Freight Model estimate for 'transportation' when yield known
        freight_estimate: Optional[Dict[str, Any]] = None
        if (
            "transportation" not in farmer_map
            and "transportation" not in db_benchmarks
            and expected_yield_t_ha is not None
            and expected_yield_t_ha > 0
        ):
            quintals_per_acre = (Decimal(str(expected_yield_t_ha)) * Decimal("10")) / ACRES_PER_HECTARE
            if db is not None:
                t_row = (
                    db.query(TransportCostIndex)
                    .filter(TransportCostIndex.from_district.ilike(f"%{norm_district}%"))
                    .order_by(TransportCostIndex.updated_at.desc())
                    .first()
                )
                if t_row and t_row.estimated_cost_per_quintal_inr > 0:
                    f_per_acre = Decimal(str(t_row.estimated_cost_per_quintal_inr)) * quintals_per_acre
                    f_per_acre, f_per_ha = convert_to_per_acre_and_ha(f_per_acre, "INR/acre")
                    db_benchmarks["transportation"] = {
                        "category": "transportation",
                        "label": COST_CATEGORY_LABELS["transportation"],
                        "per_acre_inr": f_per_acre,
                        "per_hectare_inr": f_per_ha,
                        "provenance_type": "OFFICIAL_BENCHMARK",
                        "metadata": {
                            "source": f"TransportCostIndex ({t_row.to_mandi}, {t_row.distance_km} km)",
                            "publication_date": t_row.updated_at.date().isoformat() if t_row.updated_at else None,
                            "geographic_applicability": f"{norm_district}, {norm_state}",
                            "crop": resolved_crop_name,
                            "cost_category": "transportation",
                            "unit": "INR/acre",
                            "reference_period": "Per crop cycle",
                            "data_quality": DataQuality.HISTORICAL.value,
                        },
                    }
            if "transportation" not in db_benchmarks and mandi_distance_km is not None:
                fuel_row = fuel_ingestor.get_latest_diesel_rate(db, norm_state, norm_district) if db is not None else None
                eff_area_ha = float(ha_dec) if (ha_dec is not None and ha_dec > 0) else 1.0
                if (
                    fuel_row is not None
                    and fuel_row.diesel_rate_per_liter > 0
                    and vehicle_efficiency_km_per_litre is not None
                    and vehicle_capacity_tonnes is not None
                ):
                    tc = calculate_transport_cost(
                        one_way_distance_km=float(mandi_distance_km),
                        diesel_price_inr_per_litre=float(fuel_row.diesel_rate_per_liter),
                        predicted_yield_t_per_ha=float(expected_yield_t_ha),
                        cultivated_area_ha=eff_area_ha,
                        vehicle_efficiency_km_per_litre=vehicle_efficiency_km_per_litre,
                        vehicle_capacity_tonnes=vehicle_capacity_tonnes,
                        tolls_inr=tolls_inr,
                        driver_charges_inr=driver_charges_inr,
                        loading_unloading_inr=loading_unloading_inr,
                    )
                    if tc["status"] == "ESTIMATED" and tc["transport_cost_per_ha_inr"] is not None:
                        f_per_ha = Decimal(str(tc["transport_cost_per_ha_inr"]))
                        f_per_acre, f_per_ha = convert_to_per_acre_and_ha(f_per_ha, "INR/hectare")
                        freight_estimate = {
                            "category": "transportation",
                            "label": COST_CATEGORY_LABELS["transportation"],
                            "per_acre_inr": f_per_acre,
                            "per_hectare_inr": f_per_ha,
                            "provenance_type": "ESTIMATED_BENCHMARK",
                            "metadata": {
                                "source": (
                                    f"{fuel_row.official_source} (Diesel INR {fuel_row.diesel_rate_per_liter:.2f}/L, "
                                    f"{mandi_distance_km} km, {tc['number_of_trips']} trip(s))"
                                ),
                                "publication_date": fuel_row.effective_date.isoformat() if fuel_row.effective_date else None,
                                "geographic_applicability": f"{norm_district}, {norm_state}",
                                "crop": resolved_crop_name,
                                "cost_category": "transportation",
                                "unit": "INR/hectare",
                                "reference_period": "Per crop cycle",
                                "data_quality": DataQuality.ESTIMATED.value,
                                "transport_details": tc,
                            },
                        }
                if freight_estimate is None:
                    freight_res = FinancialCropOptimizer.calculate_freight_cost(
                        Decimal(str(mandi_distance_km)), quintals_per_acre
                    )
                    f_per_acre = Decimal(str(freight_res["total_freight_cost"]))
                    f_per_acre, f_per_ha = convert_to_per_acre_and_ha(f_per_acre, "INR/acre")
                    freight_estimate = {
                    "category": "transportation",
                    "label": COST_CATEGORY_LABELS["transportation"],
                    "per_acre_inr": f_per_acre,
                    "per_hectare_inr": f_per_ha,
                    "provenance_type": "ESTIMATED",
                    "metadata": {
                        "source": f"Freight Model (₹0.35/Q/km + ₹30/Q handling × {mandi_distance_km} km)",
                        "publication_date": None,
                        "geographic_applicability": f"{norm_district}, {norm_state}",
                        "crop": resolved_crop_name,
                        "cost_category": "transportation",
                        "unit": "INR/acre",
                        "reference_period": "Estimated from yield & distance",
                        "data_quality": DataQuality.ESTIMATED.value,
                    },
                }

        # Optional SLTC + DES indicative allocation ONLY when explicitly requested
        sltc_shares = DES_STRUCTURAL_SHARES.get(crop_id) if allow_scale_of_finance_estimates else None

        farmer_provided_costs: List[Dict[str, Any]] = []
        official_benchmark_costs: List[Dict[str, Any]] = []
        estimated_costs: List[Dict[str, Any]] = []
        missing_categories: List[str] = []
        expense_breakdown: List[Dict[str, Any]] = []

        from app.intelligence.decision.models import MissingDataStatus, ProvenanceObservation

        optional_cost_obs = build_default_optional_cost_observations()
        for opt_cat in OPTIONAL_COST_CATEGORIES:
            opt_src = farmer_map.get(opt_cat) or db_benchmarks.get(opt_cat)
            if opt_src is not None:
                opt_meta = opt_src.get("metadata") or {}
                optional_cost_obs[opt_cat] = ProvenanceObservation(
                    value=float(opt_src["per_hectare_inr"]),
                    unit="INR/ha",
                    source=str(opt_meta.get("source") or "Supplied optional cost"),
                    source_id="FARMER_PROVIDED" if opt_src.get("provenance_type") == "FARMER_PROVIDED" else "OFFICIAL_BENCHMARK",
                    data_quality=(
                        DataQuality.FARMER_PROVIDED
                        if opt_src.get("provenance_type") == "FARMER_PROVIDED"
                        else DataQuality.HISTORICAL
                    ),
                    missing_status=MissingDataStatus.AVAILABLE,
                )

        for cat in active_categories:
            chosen: Optional[Dict[str, Any]] = None
            if cat in farmer_not_applicable:
                expense_breakdown.append({
                    "category": cat,
                    "label": COST_CATEGORY_LABELS[cat],
                    "status": "NOT_APPLICABLE",
                    "cost_per_acre_inr": None,
                    "cost_per_hectare_inr": None,
                    "total_cost_inr": None,
                    "metadata": {
                        "source": "Farmer Input",
                        "attestation": "farmer_marked_not_applicable",
                    },
                })
                continue
            if cat in farmer_map:
                chosen = farmer_map[cat]
            elif cat in db_benchmarks:
                chosen = db_benchmarks[cat]
            elif cat == "transportation" and freight_estimate is not None:
                chosen = freight_estimate
            elif sof_ref is not None and sltc_shares is not None and cat in sltc_shares:
                base_acre = sof_ref["amount_per_acre_inr"] * Decimal(str(scale_variant_multiplier))
                est_acre = _round_money(base_acre * sltc_shares[cat])
                est_ha = _round_money(est_acre * ACRES_PER_HECTARE)
                chosen = {
                    "category": cat,
                    "label": COST_CATEGORY_LABELS[cat],
                    "per_acre_inr": est_acre,
                    "per_hectare_inr": est_ha,
                    "provenance_type": "ESTIMATED",
                    "metadata": {
                        "source": f"Indicative split ({float(sltc_shares[cat])*100:.0f}%) of {sof_ref['source']}",
                        "publication_date": sof_ref["publication_date"],
                        "geographic_applicability": sof_ref["geographic_applicability"],
                        "crop": resolved_crop_name,
                        "cost_category": cat,
                        "unit": "INR/acre",
                        "reference_period": sof_ref["reference_period"],
                        "data_quality": DataQuality.ESTIMATED.value,
                    },
                }

            if chosen is None:
                missing_categories.append(cat)
                expense_breakdown.append({
                    "category": cat,
                    "label": COST_CATEGORY_LABELS[cat],
                    "status": "MISSING",
                    "cost_per_acre_inr": None,
                    "cost_per_hectare_inr": None,
                    "total_cost_inr": None,
                    "metadata": None,
                })
            else:
                per_ac = chosen["per_acre_inr"]
                per_ha = chosen["per_hectare_inr"]
                if area_unit_orig == "hectares" and ha_dec is not None:
                    tot = _round_money(per_ha * ha_dec)
                elif ac_dec is not None:
                    tot = _round_money(per_ac * ac_dec)
                else:
                    tot = None
                item_out = {
                    "category": cat,
                    "label": chosen["label"],
                    "status": chosen["provenance_type"],
                    "cost_per_acre_inr": float(per_ac),
                    "cost_per_hectare_inr": float(per_ha),
                    "total_cost_inr": float(tot) if tot is not None else None,
                    "metadata": chosen["metadata"],
                }
                expense_breakdown.append(item_out)
                if chosen["provenance_type"] == "FARMER_PROVIDED":
                    farmer_provided_costs.append(item_out)
                elif chosen["provenance_type"] == "OFFICIAL_BENCHMARK":
                    official_benchmark_costs.append(item_out)
                else:
                    estimated_costs.append(item_out)

        # Sum exact observed/estimated totals using Decimal
        total_per_acre_dec = sum(
            (Decimal(str(x["cost_per_acre_inr"])) for x in expense_breakdown if x["cost_per_acre_inr"] is not None),
            Decimal("0.00"),
        )
        total_per_ha_dec = sum(
            (Decimal(str(x["cost_per_hectare_inr"])) for x in expense_breakdown if x["cost_per_hectare_inr"] is not None),
            Decimal("0.00"),
        )
        if resolved_basis == "C2" and "crop_insurance" in (set(farmer_map) | set(db_benchmarks)) and "crop_insurance" not in active_categories:
            ins_src = farmer_map.get("crop_insurance") or db_benchmarks.get("crop_insurance")
            if ins_src is not None:
                total_per_acre_dec += ins_src["per_acre_inr"]
                total_per_ha_dec += ins_src["per_hectare_inr"]

        # Precompute consistent A2 / A2+FL / C2 comparison totals (always A2 <= A2+FL <= C2)
        def _cat_money(cat_name: str, key: str) -> Decimal:
            for x in expense_breakdown:
                if x["category"] == cat_name and x.get(key) is not None:
                    return Decimal(str(x[key]))
            src = farmer_map.get(cat_name) or db_benchmarks.get(cat_name)
            if src is not None:
                return src["per_acre_inr"] if key == "cost_per_acre_inr" else src["per_hectare_inr"]
            return Decimal("0.00")

        a2_ac = sum((_cat_money(c, "cost_per_acre_inr") for c in A2_COST_CATEGORIES), Decimal("0.00"))
        a2_ha = sum((_cat_money(c, "cost_per_hectare_inr") for c in A2_COST_CATEGORIES), Decimal("0.00"))
        fl_ac = sum((_cat_money(c, "cost_per_acre_inr") for c in FAMILY_LABOUR_CATEGORIES), Decimal("0.00"))
        fl_ha = sum((_cat_money(c, "cost_per_hectare_inr") for c in FAMILY_LABOUR_CATEGORIES), Decimal("0.00"))
        c2_extra_ac = sum((_cat_money(c, "cost_per_acre_inr") for c in C2_FIXED_CATEGORIES + ("crop_insurance",)), Decimal("0.00"))
        c2_extra_ha = sum((_cat_money(c, "cost_per_hectare_inr") for c in C2_FIXED_CATEGORIES + ("crop_insurance",)), Decimal("0.00"))

        a2fl_ac = a2_ac + fl_ac
        a2fl_ha = a2_ha + fl_ha
        c2_ac = a2fl_ac + c2_extra_ac
        c2_ha = a2fl_ha + c2_extra_ha

        if area_unit_orig == "hectares" and ha_dec is not None:
            total_inv_dec = _round_money(total_per_ha_dec * ha_dec)
        elif ac_dec is not None:
            total_inv_dec = _round_money(total_per_acre_dec * ac_dec)
        else:
            total_inv_dec = None

        def _inv_for(ac_v: Decimal, ha_v: Decimal) -> Optional[float]:
            if area_unit_orig == "hectares" and ha_dec is not None:
                return float(_round_money(ha_v * ha_dec))
            if ac_dec is not None:
                return float(_round_money(ac_v * ac_dec))
            return None

        cost_basis_totals = {
            "A2": {
                "total_cost_per_acre_inr": float(_round_money(a2_ac)),
                "total_cost_per_hectare_inr": float(_round_money(a2_ha)),
                "total_investment_inr": _inv_for(a2_ac, a2_ha),
                "complete": all(c not in missing_categories for c in A2_COST_CATEGORIES) if resolved_basis == "A2" else None,
            },
            "A2+FL": {
                "total_cost_per_acre_inr": float(_round_money(a2fl_ac)),
                "total_cost_per_hectare_inr": float(_round_money(a2fl_ha)),
                "total_investment_inr": _inv_for(a2fl_ac, a2fl_ha),
                "family_labour_recorded": "family_labour_imputed" in (set(farmer_map) | set(db_benchmarks)),
            },
            "C2": {
                "total_cost_per_acre_inr": float(_round_money(c2_ac)),
                "total_cost_per_hectare_inr": float(_round_money(c2_ha)),
                "total_investment_inr": _inv_for(c2_ac, c2_ha),
                "fixed_capital_and_rent_recorded": all(
                    c in (set(farmer_map) | set(db_benchmarks)) for c in C2_FIXED_CATEGORIES
                ),
            },
        }

        # Confidence & status classification
        verified_count = len(farmer_provided_costs) + len(official_benchmark_costs)
        estimated_count = len(estimated_costs)
        total_covered = verified_count + estimated_count

        if profile is None and total_covered == 0:
            status = "insufficient_data"
            confidence = "INSUFFICIENT"
        elif verified_count >= 10:
            status = "complete" if not missing_categories else "partial"
            confidence = "HIGH"
        elif verified_count >= 4:
            status = "partial" if missing_categories else "estimated"
            confidence = "MEDIUM"
        elif total_covered > 0:
            status = "estimated" if verified_count == 0 else "partial"
            confidence = "LOW"
        elif sof_ref is not None:
            status = "aggregate_benchmark_only"
            confidence = "LOW"
        else:
            status = "insufficient_data"
            confidence = "INSUFFICIENT"

        missing_information: List[str] = list(missing_categories)
        if ac_dec is None:
            missing_information.append("cultivation_area")
        if profile is None:
            missing_information.append("official_crop_scale_of_finance_profile")

        sof_out = None
        if sof_ref is not None:
            sof_ac = _round_money(sof_ref["amount_per_acre_inr"] * Decimal(str(scale_variant_multiplier)))
            sof_ha = _round_money(sof_ac * ACRES_PER_HECTARE)
            sof_tot = _round_money(sof_ac * ac_dec) if ac_dec is not None else None
            sof_out = {
                "standard_per_acre_inr": float(sof_ac),
                "standard_per_hectare_inr": float(sof_ha),
                "standard_total_inr": float(sof_tot) if sof_tot is not None else None,
                "range_per_acre_inr": sof_ref["range_per_acre_inr"],
                "variants_note": sof_ref["variants_note"],
                "source": sof_ref["source"],
                "url": sof_ref["url"],
                "publication_date": sof_ref["publication_date"],
                "geographic_applicability": sof_ref["geographic_applicability"],
                "reference_period": sof_ref["reference_period"],
            }

        if total_covered == 0 and sof_ref is None:
            completeness_status = "unavailable"
        elif total_covered > 0 and not missing_categories:
            completeness_status = "complete"
        else:
            completeness_status = "partial" if total_covered > 0 else "unavailable"

        provenance_summary = {
            "cost_basis": resolved_basis,
            "completeness_status": completeness_status,
            "farmer_provided_categories": len(farmer_provided_costs),
            "official_benchmark_categories": len(official_benchmark_costs),
            "estimated_categories": len(estimated_costs),
            "missing_categories": len(missing_categories),
            "total_categories": len(active_categories),
            "scale_of_finance_estimates_enabled": allow_scale_of_finance_estimates,
            "sources": self.COST_DATA_SOURCES,
        }

        explanation = (
            f"Cultivation cost assessment ({resolved_basis} basis) for {resolved_crop_name} in {norm_district}, {norm_state}: "
            f"{len(farmer_provided_costs)} farmer-provided, {len(official_benchmark_costs)} official DB benchmark, "
            f"{len(estimated_costs)} estimated, and {len(missing_categories)} missing categories out of {len(active_categories)}. "
            f"Sum of itemized costs: ₹{float(_round_money(total_per_acre_dec)):,.2f}/acre "
            f"(₹{float(_round_money(total_per_ha_dec)):,.2f}/ha). Confidence: {confidence}."
        )
        if sof_out is not None and verified_count == 0 and estimated_count == 0:
            explanation += (
                f" Official SLTC/NABARD Scale of Finance aggregate reference is ₹{sof_out['standard_per_acre_inr']:,.2f}/acre "
                "(set allow_scale_of_finance_estimates=true or supply category costs for itemized totals)."
            )

        # Structured crop-by-cost-category matrix (INR/ha) keeping transport separately identifiable
        matrix_cultivation_rows: List[Dict[str, Any]] = []
        cult_ha_dec = Decimal("0.00")
        transport_ha_dec: Optional[Decimal] = None
        for row in expense_breakdown:
            if row["status"] == "MISSING" or row["cost_per_hectare_inr"] is None:
                continue
            amt_ha = Decimal(str(row["cost_per_hectare_inr"]))
            if row["category"] == "transportation":
                transport_ha_dec = amt_ha
                continue
            cult_ha_dec += amt_ha
            meta = row.get("metadata") or {}
            matrix_cultivation_rows.append({
                "crop": resolved_crop_name,
                "district": norm_district,
                "season": season or "UNSPECIFIED",
                "cost_category": row["category"],
                "amount": float(amt_ha),
                "unit": "INR/ha",
                "effective_date": meta.get("publication_date"),
                "source": meta.get("source"),
                "status": row["status"],
            })

        total_cult_ha_out = float(_round_money(cult_ha_dec)) if matrix_cultivation_rows else None
        total_trans_ha_out = float(_round_money(transport_ha_dec)) if transport_ha_dec is not None else None
        total_combined_ha_out = (
            float(_round_money(cult_ha_dec + (transport_ha_dec or Decimal("0.00"))))
            if matrix_cultivation_rows or transport_ha_dec is not None
            else None
        )

        return {
            "crop_name": resolved_crop_name,
            "crop_id": crop_id,
            "state": norm_state,
            "district": norm_district,
            "cost_basis": resolved_basis,
            "completeness_status": completeness_status,
            "cost_basis_totals": cost_basis_totals,
            "optional_cost_observations": {
                k: obs.model_dump(mode="json") for k, obs in optional_cost_obs.items()
            },
            "status": status,
            "cultivation_area": {
                "acres": float(ac_dec.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)) if ac_dec is not None else None,
                "hectares": float(ha_dec.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)) if ha_dec is not None else None,
            },
            "expense_breakdown": expense_breakdown,
            "cost_matrix": {
                "crop": resolved_crop_name,
                "district": norm_district,
                "season": season or "UNSPECIFIED",
                "unit": "INR/ha",
                "cultivation_categories": matrix_cultivation_rows,
                "total_cultivation_cost_per_ha": total_cult_ha_out,
                "transport_cost_per_ha": total_trans_ha_out,
                "total_cost_per_ha": total_combined_ha_out,
            },
            "farmer_provided_costs": farmer_provided_costs,
            "official_benchmark_costs": official_benchmark_costs,
            "estimated_costs": estimated_costs,
            "missing_expense_categories": missing_categories,
            "total_cost_per_acre_inr": float(_round_money(total_per_acre_dec)),
            "total_cost_per_hectare_inr": float(_round_money(total_per_ha_dec)),
            "total_investment_inr": float(total_inv_dec) if total_inv_dec is not None else None,
            "official_scale_of_finance_reference": sof_out,
            "data_provenance": provenance_summary,
            "confidence_level": confidence,
            "missing_information": missing_information,
            "explanation": explanation,
            "disclaimer": "Cost estimate for planning purposes only; actual expenses vary with local wages and input prices.",
        }


cultivation_cost_service = CultivationCostService()
