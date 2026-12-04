"""Canonical Unit Standards and Strict Conversion Helpers (Milestone 1).

Internal engine standards:
- Land: hectares (ha)
- Water: cubic metres (m3) and m3/ha
- Yield: tonnes per hectare (t/ha)
- Price: INR per tonne (INR/t)
- Cost / Money: INR (INR and INR/ha)
- Duration: days

Incompatible or malformed units fail loudly via UnitConversionError rather than
silently mixing dimensions or defaulting unknowns to zero.
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from enum import Enum
import math
from typing import Optional, Tuple

# Re-use project-wide exact acre <-> hectare conversion constant (cultivation_cost_service.py)
ACRES_PER_HECTARE = Decimal("2.4710538")
HECTARES_PER_ACRE = Decimal("0.40468564")
# 1 mm water depth over 1 hectare (10,000 m2 * 0.001 m) = 10 cubic metres
M3_PER_HA_PER_MM = Decimal("10")
ROUND_6 = Decimal("0.000001")
ROUND_2 = Decimal("0.01")


class CanonicalUnit(str, Enum):
    HECTARE = "ha"
    CUBIC_METRE = "m3"
    CUBIC_METRE_PER_HA = "m3/ha"
    TONNE = "tonne"
    TONNE_PER_HA = "t/ha"
    INR = "INR"
    INR_PER_HA = "INR/ha"
    INR_PER_TONNE = "INR/t"
    DAYS = "days"
    MILLIMETRES = "mm"
    CELSIUS = "C"
    PERCENT = "%"
    PH = "pH"
    KG_PER_HA = "kg/ha"


class UnitConversionError(ValueError):
    """Raised when an input value or unit cannot be converted safely to a canonical unit."""


def _to_finite_decimal(value: float | int | Decimal, field_name: str = "value") -> Decimal:
    if value is None or isinstance(value, bool):
        raise UnitConversionError(f"{field_name} cannot be None or boolean.")
    if isinstance(value, float) and not math.isfinite(value):
        raise UnitConversionError(f"{field_name} must be finite, got {value}.")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise UnitConversionError(f"Invalid numeric value for {field_name}: {value}") from exc
    if not dec.is_finite():
        raise UnitConversionError(f"{field_name} must be finite, got {value}.")
    return dec


def _require_non_negative(dec: Decimal, field_name: str) -> Decimal:
    if dec < Decimal("0"):
        raise UnitConversionError(f"{field_name} cannot be negative: {dec}.")
    return dec


def area_to_hectares(value: float | int | Decimal, unit: str) -> float:
    """Converts land area (acres or hectares) into canonical hectares (ha)."""
    dec = _require_non_negative(_to_finite_decimal(value, "area"), "area")
    if dec == Decimal("0"):
        raise UnitConversionError("Land area must be greater than zero.")
    u = (unit or "").strip().lower()
    if u in ("ha", "hectare", "hectares"):
        return float(dec.quantize(ROUND_6, rounding=ROUND_HALF_UP))
    if u in ("acre", "acres", "ac"):
        return float((dec / ACRES_PER_HECTARE).quantize(ROUND_6, rounding=ROUND_HALF_UP))
    if u in ("cent", "cents"):
        # 100 cents = 1 acre in Kerala land records
        acres = dec / Decimal("100")
        return float((acres / ACRES_PER_HECTARE).quantize(ROUND_6, rounding=ROUND_HALF_UP))
    raise UnitConversionError(f"Unsupported land area unit '{unit}'. Expected ha, acres, or cents.")


def hectares_to_acres(hectares: float | int | Decimal) -> float:
    dec = _require_non_negative(_to_finite_decimal(hectares, "hectares"), "hectares")
    return float((dec * ACRES_PER_HECTARE).quantize(ROUND_6, rounding=ROUND_HALF_UP))


def millimetres_to_m3_per_ha(rainfall_mm: float | int | Decimal) -> float:
    """Converts water depth (mm) to cubic metres per hectare (1 mm * 1 ha = 10 m3/ha)."""
    dec = _require_non_negative(_to_finite_decimal(rainfall_mm, "water_mm"), "water_mm")
    return float((dec * M3_PER_HA_PER_MM).quantize(ROUND_2, rounding=ROUND_HALF_UP))


def water_to_m3(value: float | int | Decimal, unit: str, area_ha: Optional[float] = None) -> float:
    """Converts volumetric water inputs into canonical cubic metres (m3)."""
    dec = _require_non_negative(_to_finite_decimal(value, "water"), "water")
    u = (unit or "").strip().lower()
    if u in ("m3", "cubic metre", "cubic metres", "cubic meter", "cubic meters", "m^3"):
        return float(dec.quantize(ROUND_2, rounding=ROUND_HALF_UP))
    if u in ("l", "liter", "liters", "litre", "litres"):
        return float((dec / Decimal("1000")).quantize(ROUND_6, rounding=ROUND_HALF_UP))
    if u in ("kl", "kiloliter", "kilolitre"):
        return float(dec.quantize(ROUND_2, rounding=ROUND_HALF_UP))
    if u in ("mm", "millimetre", "millimetres", "millimeter", "millimeters"):
        if area_ha is None or area_ha <= 0:
            raise UnitConversionError("area_ha > 0 is required to convert water depth (mm) into total m3.")
        ha_dec = _to_finite_decimal(area_ha, "area_ha")
        return float((dec * M3_PER_HA_PER_MM * ha_dec).quantize(ROUND_2, rounding=ROUND_HALF_UP))
    raise UnitConversionError(f"Unsupported water volume unit '{unit}'.")


def resolve_water_supply_observation(
    value: float | int | Decimal,
    unit: str,
) -> Tuple[str, float, str]:
    """Classifies and normalizes water supply as farm-total ('total', m3) or per-ha ('per_ha', m3/ha).

    Per-hectare values are normalized strictly to m3/ha without multiplying by area_ha.
    Incompatible units fail loudly via UnitConversionError.
    """
    dec = _require_non_negative(_to_finite_decimal(value, "water_supply"), "water_supply")
    u = (unit or "").strip().lower()
    if u in (
        "m3/ha",
        "m^3/ha",
        "cubic metre/ha",
        "cubic metres/ha",
        "cubic meter/ha",
        "cubic meters/ha",
        "m3/hectare",
        "cubic metres/hectare",
        "cubic meters/hectare",
    ):
        return ("per_ha", float(dec.quantize(ROUND_2, rounding=ROUND_HALF_UP)), CanonicalUnit.CUBIC_METRE_PER_HA.value)
    if u in ("mm", "millimetre", "millimetres", "millimeter", "millimeters"):
        return ("per_ha", millimetres_to_m3_per_ha(value), CanonicalUnit.CUBIC_METRE_PER_HA.value)
    if u in ("m3", "cubic metre", "cubic metres", "cubic meter", "cubic meters", "m^3", "l", "liter", "liters", "litre", "litres", "kl", "kiloliter", "kilolitre"):
        return ("total", water_to_m3(value, u), CanonicalUnit.CUBIC_METRE.value)
    raise UnitConversionError(
        f"Unsupported water supply unit '{unit}'. Expected m3, l, kl (farm total) or m3/ha, mm (per hectare)."
    )


def yield_to_tonnes_per_ha(value: float | int | Decimal, unit: str) -> float:
    """Converts crop mass yield into canonical tonnes per hectare (t/ha)."""
    dec = _require_non_negative(_to_finite_decimal(value, "yield"), "yield")
    u = (unit or "").strip().lower()
    if u in ("t/ha", "tonne/ha", "tonnes/ha", "tonnes/hectare", "tonne/hectare", "mt/ha"):
        return float(dec.quantize(ROUND_6, rounding=ROUND_HALF_UP))
    if u in ("quintal/acre", "quintals/acre", "qtl/acre"):
        return float((dec * Decimal("0.1") * ACRES_PER_HECTARE).quantize(ROUND_6, rounding=ROUND_HALF_UP))
    if u in ("quintal/ha", "quintals/ha", "qtl/ha", "quintal/hectare"):
        return float((dec * Decimal("0.1")).quantize(ROUND_6, rounding=ROUND_HALF_UP))
    if u in ("kg/ha", "kg/hectare"):
        return float((dec / Decimal("1000")).quantize(ROUND_6, rounding=ROUND_HALF_UP))
    if u in ("kg/acre",):
        return float(((dec / Decimal("1000")) * ACRES_PER_HECTARE).quantize(ROUND_6, rounding=ROUND_HALF_UP))
    raise UnitConversionError(
        f"Cannot convert yield unit '{unit}' to tonnes/hectare without verified weight factor."
    )


def mass_to_tonnes(value: float | int | Decimal, unit: str) -> float:
    """Converts mass quantities (kg, quintal, tonne) into metric tonnes."""
    dec = _require_non_negative(_to_finite_decimal(value, "mass"), "mass")
    u = (unit or "").strip().lower()
    if u in ("tonne", "tonnes", "ton", "tons", "metric ton", "mt"):
        return float(dec.quantize(ROUND_6, rounding=ROUND_HALF_UP))
    if u in ("quintal", "quintals", "qtl", "100kg"):
        return float((dec * Decimal("0.1")).quantize(ROUND_6, rounding=ROUND_HALF_UP))
    if u in ("kg", "kilogram", "kilograms"):
        return float((dec / Decimal("1000")).quantize(ROUND_6, rounding=ROUND_HALF_UP))
    raise UnitConversionError(f"Unsupported non-mass unit '{unit}' for conversion to metric tonnes.")


def price_to_inr_per_tonne(price: float | int | Decimal, unit: str) -> float:
    """Converts market prices (INR/kg, INR/quintal, INR/tonne) into canonical INR/tonne."""
    dec = _require_non_negative(_to_finite_decimal(price, "price"), "price")
    u = (unit or "").strip().lower().replace("rs/", "inr/").replace("₹/", "inr/")
    if u in ("tonne", "ton", "metric ton", "inr/t", "inr/tonne", "inr/ton"):
        return float(dec.quantize(ROUND_2, rounding=ROUND_HALF_UP))
    if u in ("quintal", "qtl", "100kg", "inr/quintal", "inr/qtl"):
        return float((dec * Decimal("10")).quantize(ROUND_2, rounding=ROUND_HALF_UP))
    if u in ("kg", "kilogram", "inr/kg"):
        return float((dec * Decimal("1000")).quantize(ROUND_2, rounding=ROUND_HALF_UP))
    raise UnitConversionError(
        f"Cannot convert price unit '{unit}' to INR/tonne (unit incompatible, e.g., per piece or per liter)."
    )


def cost_to_inr_per_ha(
    amount: float | int | Decimal,
    unit: str,
    area_ha: Optional[float] = None,
) -> float:
    """Converts area-based or total cultivation cost into canonical INR/ha."""
    dec = _require_non_negative(_to_finite_decimal(amount, "cost"), "cost")
    u = (unit or "").strip().lower().replace("rs/", "inr/").replace("₹/", "inr/")
    if u in ("inr/ha", "inr/hectare"):
        return float(dec.quantize(ROUND_2, rounding=ROUND_HALF_UP))
    if u in ("inr/acre", "inr/ac"):
        return float((dec * ACRES_PER_HECTARE).quantize(ROUND_2, rounding=ROUND_HALF_UP))
    if u in ("inr", "total", "inr/total"):
        if area_ha is None or area_ha <= 0:
            raise UnitConversionError("area_ha > 0 is required to normalize total INR cost into INR/ha.")
        ha_dec = _to_finite_decimal(area_ha, "area_ha")
        return float((dec / ha_dec).quantize(ROUND_2, rounding=ROUND_HALF_UP))
    raise UnitConversionError(f"Unsupported cost unit '{unit}' for normalization to INR/ha.")


def duration_to_days(value: float | int | Decimal, unit: str) -> int:
    """Converts duration (days, weeks, months) into integer days."""
    dec = _require_non_negative(_to_finite_decimal(value, "duration"), "duration")
    u = (unit or "").strip().lower()
    if u in ("d", "day", "days"):
        return int(dec.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if u in ("w", "week", "weeks"):
        return int((dec * Decimal("7")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if u in ("m", "mo", "month", "months"):
        return int((dec * Decimal("30")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    raise UnitConversionError(f"Unsupported duration unit '{unit}'. Expected days, weeks, or months.")
