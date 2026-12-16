"""Physics-based scenario estimator for irrigation water and pumping energy.

Uses deterministic FAO-56 crop evapotranspiration and hydraulic pump equations.
Never fabricates KSEB tariffs, borewell depths, or actual utility bills:
- Every output is tagged provenance="ESTIMATED" and is_actual_bill=False.
- Missing tariff/fuel/head/ET0 inputs fail closed as explicit missing_inputs or status="unavailable".
"""

from datetime import date
from typing import Any, Dict, List, Literal, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.intelligence.constants import ValidationStatus
from app.models.climate import WeatherObservation
from app.models.economics import FuelPriceIndex

ACRE_TO_HECTARE = 0.40468564224
WATER_DENSITY_KG_M3 = 1000.0
GRAVITY_M_S2 = 9.80665
JOULES_PER_KWH = 3_600_000.0

# Transparent engineering reference ranges (caller-overridable; never billed facts).
IRRIGATION_EFFICIENCY_RANGE: Dict[str, Tuple[float, float, float]] = {
    "DRIP": (0.85, 0.90, 0.95),
    "SPRINKLER": (0.65, 0.75, 0.82),
    "FURROW": (0.45, 0.55, 0.65),
    "FLOOD": (0.40, 0.50, 0.60),
    "RAINFED": (1.00, 1.00, 1.00),
}
PUMP_EFFICIENCY_RANGE: Tuple[float, float, float] = (0.40, 0.55, 0.70)  # (low_eff=high_cost, mid, high_eff=low_cost)
DEFAULT_EFFECTIVE_RAINFALL_RATIO = 0.75
DEFAULT_DIESEL_LITERS_PER_KWH = 0.30

IrrigationMethod = Literal["DRIP", "SPRINKLER", "FURROW", "FLOOD", "RAINFED"]
PumpType = Literal["ELECTRIC", "DIESEL", "SOLAR", "NONE"]


def _resolve_weather_totals(
    db: Optional[Session],
    district: Optional[str],
    start_date: Optional[date],
    end_date: Optional[date],
) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    if db is None or not district or not start_date or not end_date or end_date < start_date:
        return None, None, None
    row = (
        db.query(
            func.count(WeatherObservation.id),
            func.sum(WeatherObservation.et0_evapotranspiration_mm),
            func.sum(WeatherObservation.rainfall_mm),
        )
        .filter(
            WeatherObservation.district.ilike(district.strip()),
            WeatherObservation.validation_status == ValidationStatus.VALID.value,
            WeatherObservation.observation_date >= start_date,
            WeatherObservation.observation_date <= end_date,
            WeatherObservation.et0_evapotranspiration_mm.isnot(None),
            WeatherObservation.rainfall_mm.isnot(None),
        )
        .one()
    )
    count, et0_sum, rain_sum = row
    if not count or et0_sum is None or rain_sum is None:
        return None, None, None
    days_expected = (end_date - start_date).days + 1
    source_note = (
        f"weather_observations ({district.strip()}, {start_date.isoformat()}..{end_date.isoformat()}, "
        f"{count}/{days_expected} days observed)"
    )
    return float(et0_sum), float(rain_sum), source_note


def _resolve_diesel_rate(db: Optional[Session], district: Optional[str]) -> Tuple[Optional[float], Optional[str]]:
    if db is None or not district:
        return None, None
    row = (
        db.query(FuelPriceIndex)
        .filter(
            FuelPriceIndex.district.ilike(district.strip()),
            FuelPriceIndex.diesel_rate_per_liter > 0,
        )
        .order_by(FuelPriceIndex.effective_date.desc(), FuelPriceIndex.updated_at.desc())
        .first()
    )
    if row is None:
        return None, None
    return float(row.diesel_rate_per_liter), (
        f"fuel_price_index ({row.district}, {row.effective_date or 'undated'}, {row.official_source})"
    )


def estimate_irrigation_energy(
    *,
    area_hectares: Optional[float] = None,
    area_acres: Optional[float] = None,
    crop_kc: float,
    irrigation_method: IrrigationMethod,
    pump_type: PumpType,
    lift_head_m: Optional[float] = None,
    et0_mm_total: Optional[float] = None,
    rainfall_mm_total: Optional[float] = None,
    effective_rainfall_ratio: float = DEFAULT_EFFECTIVE_RAINFALL_RATIO,
    irrigation_efficiency: Optional[float] = None,
    pump_efficiency: Optional[float] = None,
    tariff_inr_per_kwh: Optional[float] = None,
    fixed_charges_inr: Optional[float] = None,
    diesel_rate_per_liter: Optional[float] = None,
    diesel_liters_per_kwh: float = DEFAULT_DIESEL_LITERS_PER_KWH,
    district: Optional[str] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """Computes a transparent ESTIMATED water, pumping energy, and optional cost range."""
    if area_hectares is not None and area_hectares > 0:
        ha = float(area_hectares)
    elif area_acres is not None and area_acres > 0:
        ha = float(area_acres) * ACRE_TO_HECTARE
    else:
        return {"status": "unavailable", "reason": "Positive area_hectares or area_acres is required."}

    if crop_kc <= 0:
        return {"status": "unavailable", "reason": "Positive crop_kc (FAO-56 crop coefficient) is required."}
    if not (0.0 <= effective_rainfall_ratio <= 1.0):
        return {"status": "unavailable", "reason": "effective_rainfall_ratio must be between 0 and 1."}
    if irrigation_efficiency is not None and not (0.0 < irrigation_efficiency <= 1.0):
        return {"status": "unavailable", "reason": "irrigation_efficiency must be in (0, 1]."}
    if pump_efficiency is not None and not (0.0 < pump_efficiency <= 1.0):
        return {"status": "unavailable", "reason": "pump_efficiency must be in (0, 1]."}
    if diesel_liters_per_kwh <= 0:
        return {"status": "unavailable", "reason": "diesel_liters_per_kwh must be positive."}

    weather_source = "caller_supplied"
    if et0_mm_total is None or rainfall_mm_total is None:
        db_et0, db_rain, db_src = _resolve_weather_totals(db, district, start_date, end_date)
        if et0_mm_total is None:
            et0_mm_total = db_et0
        if rainfall_mm_total is None:
            rainfall_mm_total = db_rain
        if db_src:
            weather_source = db_src

    missing: List[str] = []
    if et0_mm_total is None:
        missing.append("et0_mm_total")
    if rainfall_mm_total is None:
        missing.append("rainfall_mm_total")
    if missing:
        return {
            "status": "unavailable",
            "provenance": "ESTIMATED",
            "is_actual_bill": False,
            "missing_inputs": missing,
            "reason": "Weather ET0 and rainfall totals are required (supply directly or provide district and dates with valid weather_observations).",
        }

    etc_mm = float(et0_mm_total) * float(crop_kc)
    eff_rain_mm = max(0.0, float(rainfall_mm_total)) * float(effective_rainfall_ratio)
    net_irr_mm = max(0.0, etc_mm - eff_rain_mm)

    if irrigation_method == "RAINFED" or pump_type == "NONE":
        return {
            "status": "ok",
            "provenance": "ESTIMATED",
            "is_actual_bill": False,
            "cost_status": "not_applicable",
            "area_hectares": round(ha, 4),
            "etc_mm": round(etc_mm, 2),
            "effective_rainfall_mm": round(eff_rain_mm, 2),
            "net_irrigation_mm": round(net_irr_mm, 2),
            "gross_water_m3_mid": 0.0 if irrigation_method == "RAINFED" else round(net_irr_mm * ha * 10.0, 2),
            "energy_kwh_low": 0.0,
            "energy_kwh_mid": 0.0,
            "energy_kwh_high": 0.0,
            "energy_cost_inr_low": 0.0,
            "energy_cost_inr_mid": 0.0,
            "energy_cost_inr_high": 0.0,
            "missing_inputs": [],
            "assumptions": {
                "irrigation_method": irrigation_method,
                "pump_type": pump_type,
                "crop_kc": crop_kc,
                "effective_rainfall_ratio": effective_rainfall_ratio,
                "weather_source": weather_source,
            },
            "disclaimer": "Physics-based scenario estimate, not an actual KSEB/KWA utility bill.",
        }

    # Irrigation efficiency band (low eff -> high water; high eff -> low water)
    if irrigation_efficiency is not None:
        irr_lo = irr_mid = irr_hi = float(irrigation_efficiency)
    else:
        irr_lo, irr_mid, irr_hi = IRRIGATION_EFFICIENCY_RANGE[irrigation_method]

    water_low_m3 = (net_irr_mm * ha * 10.0) / irr_hi
    water_mid_m3 = (net_irr_mm * ha * 10.0) / irr_mid
    water_high_m3 = (net_irr_mm * ha * 10.0) / irr_lo

    if lift_head_m is None or lift_head_m < 0:
        return {
            "status": "partial",
            "provenance": "ESTIMATED",
            "is_actual_bill": False,
            "cost_status": "unavailable",
            "area_hectares": round(ha, 4),
            "etc_mm": round(etc_mm, 2),
            "effective_rainfall_mm": round(eff_rain_mm, 2),
            "net_irrigation_mm": round(net_irr_mm, 2),
            "gross_water_m3_low": round(water_low_m3, 2),
            "gross_water_m3_mid": round(water_mid_m3, 2),
            "gross_water_m3_high": round(water_high_m3, 2),
            "energy_kwh_low": None,
            "energy_kwh_mid": None,
            "energy_kwh_high": None,
            "energy_cost_inr_low": None,
            "energy_cost_inr_mid": None,
            "energy_cost_inr_high": None,
            "missing_inputs": ["lift_head_m"],
            "assumptions": {
                "irrigation_method": irrigation_method,
                "pump_type": pump_type,
                "crop_kc": crop_kc,
                "effective_rainfall_ratio": effective_rainfall_ratio,
                "irrigation_efficiency_band": [irr_lo, irr_mid, irr_hi],
                "weather_source": weather_source,
            },
            "disclaimer": "Supply lift_head_m (water depth / total dynamic head) to estimate pumping energy.",
        }

    if pump_efficiency is not None:
        p_lo = p_mid = p_hi = float(pump_efficiency)
    else:
        p_lo, p_mid, p_hi = PUMP_EFFICIENCY_RANGE

    def _kwh(vol_m3: float, eff: float) -> float:
        return (WATER_DENSITY_KG_M3 * GRAVITY_M_S2 * vol_m3 * float(lift_head_m)) / (JOULES_PER_KWH * eff)

    kwh_low = _kwh(water_low_m3, p_hi)
    kwh_mid = _kwh(water_mid_m3, p_mid)
    kwh_high = _kwh(water_high_m3, p_lo)

    cost_status = "unavailable"
    cost_lo = cost_mid = cost_hi = None
    fuel_source = None
    diesel_liters_mid = None
    missing_cost: List[str] = []

    if pump_type == "SOLAR":
        cost_status = "estimated_zero_grid_energy"
        cost_lo = cost_mid = cost_hi = 0.0
    elif pump_type == "ELECTRIC":
        if tariff_inr_per_kwh is None or tariff_inr_per_kwh < 0:
            missing_cost.append("tariff_inr_per_kwh")
        else:
            fixed = float(fixed_charges_inr) if fixed_charges_inr is not None else 0.0
            cost_lo = kwh_low * float(tariff_inr_per_kwh) + fixed
            cost_mid = kwh_mid * float(tariff_inr_per_kwh) + fixed
            cost_hi = kwh_high * float(tariff_inr_per_kwh) + fixed
            cost_status = "estimated_with_fixed" if fixed_charges_inr is not None else "estimated_energy_only"
            fuel_source = "caller_supplied_tariff"
    elif pump_type == "DIESEL":
        if diesel_rate_per_liter is None:
            diesel_rate_per_liter, fuel_source = _resolve_diesel_rate(db, district)
        else:
            fuel_source = "caller_supplied_diesel_rate"
        if diesel_rate_per_liter is None or diesel_rate_per_liter <= 0:
            missing_cost.append("diesel_rate_per_liter")
        else:
            diesel_liters_mid = kwh_mid * float(diesel_liters_per_kwh)
            cost_lo = kwh_low * float(diesel_liters_per_kwh) * float(diesel_rate_per_liter)
            cost_mid = diesel_liters_mid * float(diesel_rate_per_liter)
            cost_hi = kwh_high * float(diesel_liters_per_kwh) * float(diesel_rate_per_liter)
            cost_status = "estimated_diesel_only"

    return {
        "status": "ok" if not missing_cost else "partial",
        "provenance": "ESTIMATED",
        "is_actual_bill": False,
        "cost_status": cost_status,
        "area_hectares": round(ha, 4),
        "etc_mm": round(etc_mm, 2),
        "effective_rainfall_mm": round(eff_rain_mm, 2),
        "net_irrigation_mm": round(net_irr_mm, 2),
        "gross_water_m3_low": round(water_low_m3, 2),
        "gross_water_m3_mid": round(water_mid_m3, 2),
        "gross_water_m3_high": round(water_high_m3, 2),
        "energy_kwh_low": round(kwh_low, 2),
        "energy_kwh_mid": round(kwh_mid, 2),
        "energy_kwh_high": round(kwh_high, 2),
        "diesel_liters_mid": round(diesel_liters_mid, 2) if diesel_liters_mid is not None else None,
        "energy_cost_inr_low": round(cost_lo, 2) if cost_lo is not None else None,
        "energy_cost_inr_mid": round(cost_mid, 2) if cost_mid is not None else None,
        "energy_cost_inr_high": round(cost_hi, 2) if cost_hi is not None else None,
        "missing_inputs": missing_cost,
        "assumptions": {
            "irrigation_method": irrigation_method,
            "pump_type": pump_type,
            "crop_kc": crop_kc,
            "lift_head_m": float(lift_head_m),
            "effective_rainfall_ratio": float(effective_rainfall_ratio),
            "irrigation_efficiency_band": [irr_lo, irr_mid, irr_hi],
            "pump_efficiency_band": [p_lo, p_mid, p_hi],
            "tariff_inr_per_kwh": tariff_inr_per_kwh,
            "fixed_charges_included": fixed_charges_inr is not None,
            "diesel_liters_per_kwh": float(diesel_liters_per_kwh) if pump_type == "DIESEL" else None,
            "diesel_rate_per_liter": diesel_rate_per_liter if pump_type == "DIESEL" else None,
            "weather_source": weather_source,
            "fuel_source": fuel_source,
        },
        "disclaimer": (
            "Physics-based scenario estimate (FAO-56 + pump head), not an actual KSEB/KWA utility bill. "
            "Fixed meter charges, duties, and subsidies are excluded unless explicitly supplied. "
            "Enter your real bill to override."
        ),
    }
