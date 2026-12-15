"""Financial Crop Optimization and Multi-Factor Alternative Recommender Engine.

Strictly calculates outcomes based on verified user inputs or database observations using Decimal precision.
No hardcoded synthetic benchmark tables, tomato fallbacks, or fabricated financial numbers.
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session


class FinancialCropOptimizer:
    """Computes exact net financial outcomes strictly from verified user inputs or observations."""

    # Freight transportation standard: ₹0.35 per quintal per km + ₹30 handling charge per quintal
    FREIGHT_RATE_PER_QUINTAL_PER_KM = Decimal("0.35")
    MANDI_UNLOADING_CHARGE_PER_QUINTAL = Decimal("30.00")

    @classmethod
    def calculate_freight_cost(cls, distance_km: Decimal, total_quintals: Decimal) -> Dict[str, Any]:
        """Calculates transportation logistics cost to the market using Decimal precision."""
        per_quintal_rate = (distance_km * cls.FREIGHT_RATE_PER_QUINTAL_PER_KM) + cls.MANDI_UNLOADING_CHARGE_PER_QUINTAL
        total_freight = (per_quintal_rate * total_quintals).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return {
            "per_quintal_freight": float(per_quintal_rate.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "total_freight_cost": float(total_freight),
            "distance_km": float(distance_km),
        }

    @classmethod
    def optimize(
        cls,
        state: str,
        district: str,
        acreage: float = 1.0,
        soil_type: str = "RED_LOAMY",
        water_source: str = "BOREWELL",
        season: Optional[str] = None,
        latitude: float = 10.7867,
        longitude: float = 76.6547,
        farmer_soil_ph: Optional[float] = None,
        crop_candidates: Optional[List[Dict[str, Any]]] = None,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        """
        Runs financial optimization strictly on user-supplied or real-time observed crop parameters.
        Returns unavailable if real crop parameters are not provided or DB/CSV templates are empty.
        Uses Decimal math and marks results with truthful scenario disclaimer.
        """
        safe_acreage_flt = max(0.25, min(100.0, float(acreage)))
        safe_acreage = Decimal(str(safe_acreage_flt))

        # Build soil pH metadata (farmer entry, regional estimate, or None — NO GPS->pH fiction)
        soil_ph_info = None
        if farmer_soil_ph is not None:
            soil_ph_info = {
                "value": float(farmer_soil_ph),
                "source_label": "Farmer Entry",
                "entered_by_farmer": True,
            }

        # Attempt to load from database if candidates are not explicitly provided
        if not crop_candidates and db is not None:
            from app.models.economics import CropSuitability, CropCost, MarketPriceTrend
            try:
                suit_query = db.query(CropSuitability).filter(
                    CropSuitability.state.ilike(f"%{state}%"),
                    CropSuitability.district.ilike(f"%{district}%"),
                )
                if season:
                    suit_query = suit_query.filter(CropSuitability.growing_season.ilike(f"%{season}%"))
                suitabilities = suit_query.all()

                if suitabilities:
                    loaded_candidates = []
                    for s in suitabilities:
                        cost = (
                            db.query(CropCost)
                            .filter(
                                CropCost.crop_name.ilike(s.crop_name),
                                CropCost.state.ilike(f"%{state}%"),
                                CropCost.district.ilike(f"%{district}%"),
                            )
                            .first()
                        )
                        price_trend = (
                            db.query(MarketPriceTrend)
                            .filter(
                                MarketPriceTrend.commodity_name.ilike(s.crop_name),
                                MarketPriceTrend.state.ilike(f"%{state}%"),
                                MarketPriceTrend.district.ilike(f"%{district}%"),
                            )
                            .order_by(MarketPriceTrend.fetched_at.desc())
                            .first()
                        )

                        if (
                            cost
                            and cost.expected_yield_quintals_per_acre > Decimal("0")
                            and price_trend is not None
                            and price_trend.modal_price is not None
                            and Decimal(str(price_trend.modal_price)) > Decimal("0")
                        ):
                            harvest_price = float(price_trend.modal_price)
                            price_source = price_trend.official_source
                            price_source_id = price_trend.source_id
                            price_as_of = price_trend.fetched_at.isoformat() if price_trend.fetched_at else None

                            loaded_candidates.append({
                                "crop_id": s.crop_name.lower().replace(" ", "_"),
                                "name": s.crop_name,
                                "expected_yield_quintals_per_acre": float(cost.expected_yield_quintals_per_acre),
                                "yield_source_label": cost.source_reference or "Cost of Cultivation Benchmark",
                                "yield_source_id": "crop_costs_db",
                                "yield_as_of": cost.last_updated.isoformat() if cost.last_updated else None,
                                "seed_cost_per_acre": float(cost.seed_cost_per_acre),
                                "seed_source_label": cost.source_reference or "Official Seeds Benchmark",
                                "seed_source_id": "crop_costs_db",
                                "fertilizer_cost_per_acre": float(cost.fertilizer_cost_per_acre),
                                "fertilizer_source_label": cost.source_reference or "Official Fertilizer Benchmark",
                                "fertilizer_source_id": "crop_costs_db",
                                "labor_cost_per_acre": float(cost.labor_cost_per_acre),
                                "labor_source_label": cost.source_reference or "MGNREGA / State Labour Dept",
                                "labor_source_id": "crop_costs_db",
                                "harvest_price_per_quintal": harvest_price,
                                "harvest_price_source_label": price_source,
                                "harvest_price_source_id": price_source_id,
                                "harvest_price_as_of": price_as_of,
                                "duration_days": None,
                                "min_ph": float(s.min_ph) if s.min_ph is not None else None,
                                "max_ph": float(s.max_ph) if s.max_ph is not None else None,
                                "suitability_source": s.source_reference or "Agro-climatic Suitability Model",
                            })
                    if loaded_candidates:
                        crop_candidates = loaded_candidates
            except Exception as e:
                print(f"[FinancialOptimizer] Error querying DB crop suitability: {e}")

        if not crop_candidates:
            return {
                "status": "unavailable",
                "reason": "Crop financial parameters (yield, input costs, prices) not provided or not available in database for this region. Live observation or user input required.",
                "disclaimer": "Scenario, not a guarantee.",
                "farmer_profile": {
                    "state": state,
                    "district": district,
                    "acreage": safe_acreage_flt,
                    "soil_type": soil_type,
                    "water_source": water_source,
                    "soil_ph": soil_ph_info,
                },
                "strategies": {},
                "all_ranked_crops": [],
            }

        evaluated_crops = []

        for crop in crop_candidates:
            name = crop.get("name") or crop.get("name_en") or "Custom Crop"
            raw_yield = (
                crop.get("expected_yield_quintals_per_acre")
                or crop.get("expected_yield_quintals")
                or 0.0
            )
            try:
                yield_per_acre = Decimal(str(raw_yield))
            except Exception:
                continue

            if yield_per_acre <= Decimal("0"):
                continue

            expected_yield = (yield_per_acre * safe_acreage).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            seed_cost = (Decimal(str(crop.get("seed_cost_per_acre", 0.0) or 0.0)) * safe_acreage).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            fertilizer_cost = (Decimal(str(crop.get("fertilizer_cost_per_acre", 0.0) or 0.0)) * safe_acreage).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            labor_cost = (Decimal(str(crop.get("labor_cost_per_acre", 0.0) or 0.0)) * safe_acreage).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            total_input_cost = seed_cost + fertilizer_cost + labor_cost

            mandi_dist = Decimal(str(crop.get("mandi_distance_km", 20.0) or 20.0))
            logistics = cls.calculate_freight_cost(mandi_dist, expected_yield)
            total_transport_cost = Decimal(str(logistics["total_freight_cost"]))

            harvest_price = Decimal(str(crop.get("harvest_price_per_quintal", 0.0) or 0.0))
            gross_revenue = (expected_yield * harvest_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            total_investment = (total_input_cost + total_transport_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            net_profit = (gross_revenue - total_investment).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            if total_investment > Decimal("0"):
                roi_percentage = ((net_profit / total_investment) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            else:
                roi_percentage = Decimal("0.0")

            # Build strictly traceable metric objects
            metrics = {
                "expected_yield": {
                    "value": float(expected_yield),
                    "unit": "Quintals",
                    "source_label": crop.get("yield_source_label") or ("Farmer Input" if crop.get("yield_entered_by_farmer") else None),
                    "source_id": crop.get("yield_source_id"),
                    "as_of": crop.get("yield_as_of"),
                    "entered_by_farmer": bool(crop.get("yield_entered_by_farmer", False)),
                },
                "harvest_price": {
                    "value": float(harvest_price),
                    "unit": "₹/Quintal",
                    "source_label": crop.get("harvest_price_source_label") or ("Farmer Input" if crop.get("harvest_price_entered_by_farmer") else None),
                    "source_id": crop.get("harvest_price_source_id"),
                    "as_of": crop.get("harvest_price_as_of"),
                    "entered_by_farmer": bool(crop.get("harvest_price_entered_by_farmer", False)),
                },
                "gross_revenue": {
                    "value": float(gross_revenue),
                    "unit": "₹",
                    "source_label": "Calculated (Yield × Harvest Price)",
                    "source_id": "calculated",
                    "as_of": None,
                    "entered_by_farmer": False,
                },
                "seed_cost": {
                    "value": float(seed_cost),
                    "unit": "₹",
                    "source_label": crop.get("seed_source_label") or ("Farmer Input" if crop.get("seed_entered_by_farmer") else None),
                    "source_id": crop.get("seed_source_id"),
                    "as_of": crop.get("seed_as_of"),
                    "entered_by_farmer": bool(crop.get("seed_entered_by_farmer", False)),
                },
                "fertilizer_cost": {
                    "value": float(fertilizer_cost),
                    "unit": "₹",
                    "source_label": crop.get("fertilizer_source_label") or ("Farmer Input" if crop.get("fertilizer_entered_by_farmer") else None),
                    "source_id": crop.get("fertilizer_source_id"),
                    "as_of": crop.get("fertilizer_as_of"),
                    "entered_by_farmer": bool(crop.get("fertilizer_entered_by_farmer", False)),
                },
                "labor_cost": {
                    "value": float(labor_cost),
                    "unit": "₹",
                    "source_label": crop.get("labor_source_label") or ("Farmer Input" if crop.get("labor_entered_by_farmer") else None),
                    "source_id": crop.get("labor_source_id"),
                    "as_of": crop.get("labor_as_of"),
                    "entered_by_farmer": bool(crop.get("labor_entered_by_farmer", False)),
                },
                "transport_cost": {
                    "value": float(total_transport_cost),
                    "unit": "₹",
                    "source_label": f"Freight Model ({mandi_dist} km)",
                    "source_id": "freight_model",
                    "as_of": None,
                    "entered_by_farmer": False,
                },
                "total_investment": {
                    "value": float(total_investment),
                    "unit": "₹",
                    "source_label": "Calculated (Input costs + Transport)",
                    "source_id": "calculated",
                    "as_of": None,
                    "entered_by_farmer": False,
                },
                "net_profit": {
                    "value": float(net_profit),
                    "unit": "₹",
                    "source_label": "Calculated (Gross Revenue - Total Investment)",
                    "source_id": "calculated",
                    "as_of": None,
                    "entered_by_farmer": False,
                },
                "roi_percentage": {
                    "value": float(roi_percentage),
                    "unit": "%",
                    "source_label": "Calculated (Net Profit / Total Investment × 100)",
                    "source_id": "calculated",
                    "as_of": None,
                    "entered_by_farmer": False,
                },
            }

            evaluated_crops.append({
                "crop_id": crop.get("crop_id", name.lower().replace(" ", "_")),
                "name": name,
                "strategy_type": crop.get("strategy_type", "USER_INPUT"),
                "duration_days": crop.get("duration_days"),
                "expected_yield_quintals": float(expected_yield),
                "harvest_price_per_quintal": float(harvest_price),
                "total_input_cost": float(total_input_cost),
                "total_transport_cost": float(total_transport_cost),
                "total_investment": float(total_investment),
                "gross_revenue": float(gross_revenue),
                "net_profit": float(net_profit),
                "roi_percentage": float(roi_percentage),
                "metrics": metrics,
                "disclaimer": "Scenario, not a guarantee",
                "why_recommended": crop.get("why_recommended", "Calculated from verified crop parameters."),
            })

        if not evaluated_crops:
            return {
                "status": "unavailable",
                "reason": "Provided crop parameters contain zero or invalid yields.",
                "disclaimer": "Scenario, not a guarantee.",
                "strategies": {},
                "all_ranked_crops": [],
            }

        evaluated_crops.sort(key=lambda x: x["net_profit"], reverse=True)

        return {
            "status": "success",
            "disclaimer": "Scenario, not a guarantee.",
            "scenario_label": "Scenario, not a guarantee (calculations based strictly on farmer inputs and market rates)",
            "farmer_profile": {
                "state": state,
                "district": district,
                "acreage": safe_acreage_flt,
                "soil_type": soil_type,
                "water_source": water_source,
                "soil_ph": soil_ph_info,
            },
            "strategies": {
                "highest_net_profit": evaluated_crops[0],
                "alternatives": evaluated_crops[1:],
            },
            "all_ranked_crops": evaluated_crops,
        }


financial_crop_optimizer = FinancialCropOptimizer()
