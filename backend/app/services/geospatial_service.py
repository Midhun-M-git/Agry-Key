"""Geodesic polygon validation and WGS84 farmland area/perimeter calculation service.

Uses Karney's WGS84 ellipsoidal geodesic algorithm via `geographiclib.geodesic.Geodesic.WGS84`
and enforces strict topological and coordinate validation before persisting farm boundaries.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from geographiclib.geodesic import Geodesic

CALCULATION_VERSION = "wgs84-geodesic-v1.0"

SQ_M_PER_ACRE = Decimal("4046.8564224")
SQ_M_PER_HECTARE = Decimal("10000")
CENTS_PER_ACRE = Decimal("100")

MIN_FARMLAND_AREA_SQ_M = 1.0
MAX_SINGLE_PLOT_AREA_SQ_M = 100_000_000.0  # 10,000 ha upper plausibility bound
MAX_POLYGON_VERTICES = 2000
CONSECUTIVE_DUPLICATE_EPS_DEG = 1e-8
CLOSURE_EPS_DEG = 1e-7

VALID_MEASUREMENT_METHODS = frozenset({"MANUAL_MAP", "GPS_WALK", "FARMER_ENTERED"})
VALID_MEASUREMENT_SOURCES = frozenset({"MAP_MARKED", "GPS_RECORDED", "FARMER_PROVIDED"})


class PolygonValidationError(ValueError):
    """Raised when a farmland polygon fails coordinate or topological validation."""


@dataclass(frozen=True)
class GeodesicMeasurementResult:
    area_sq_m: float
    area_acres: float
    area_cents: float
    area_ha: float
    perimeter_m: float
    centroid_lat: float
    centroid_lon: float
    vertex_count: int
    boundary_geojson: Dict[str, Any]
    calculation_version: str = CALCULATION_VERSION


def _validate_finite_lat_lon(lat: Any, lon: Any, *, index: int) -> Tuple[float, float]:
    if isinstance(lat, bool) or isinstance(lon, bool):
        raise PolygonValidationError(f"Vertex #{index + 1}: latitude and longitude must be numbers.")
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except (TypeError, ValueError) as exc:
        raise PolygonValidationError(f"Vertex #{index + 1}: invalid coordinate values.") from exc
    if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
        raise PolygonValidationError(f"Vertex #{index + 1}: coordinates cannot be NaN or infinite.")
    if not (-90.0 <= lat_f <= 90.0):
        raise PolygonValidationError(
            f"Vertex #{index + 1}: latitude {lat_f} is out of valid WGS84 range [-90, 90]."
        )
    if not (-180.0 <= lon_f <= 180.0):
        raise PolygonValidationError(
            f"Vertex #{index + 1}: longitude {lon_f} is out of valid WGS84 range [-180, 180]."
        )
    if abs(lat_f) < 1e-6 and abs(lon_f) < 1e-6:
        raise PolygonValidationError(
            f"Vertex #{index + 1}: coordinates (0, 0) are rejected as an uninitialized GPS point."
        )
    return lat_f, lon_f


def _coords_equal(a: Tuple[float, float], b: Tuple[float, float], tol: float = CONSECUTIVE_DUPLICATE_EPS_DEG) -> bool:
    return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


def _cross_2d(o: Tuple[float, float], a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _on_segment(p: Tuple[float, float], q: Tuple[float, float], r: Tuple[float, float], eps: float = 1e-12) -> bool:
    return (
        min(p[0], r[0]) - eps <= q[0] <= max(p[0], r[0]) + eps
        and min(p[1], r[1]) - eps <= q[1] <= max(p[1], r[1]) + eps
    )


def _segments_intersect(
    p1: Tuple[float, float],
    q1: Tuple[float, float],
    p2: Tuple[float, float],
    q2: Tuple[float, float],
) -> bool:
    """Exact 2D segment intersection check including collinear overlap."""
    d1 = _cross_2d(p2, q2, p1)
    d2 = _cross_2d(p2, q2, q1)
    d3 = _cross_2d(p1, q1, p2)
    d4 = _cross_2d(p1, q1, q2)

    eps = 1e-12
    if ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and (
        (d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps)
    ):
        return True

    if abs(d1) <= eps and _on_segment(p2, p1, q2, eps):
        return True
    if abs(d2) <= eps and _on_segment(p2, q1, q2, eps):
        return True
    if abs(d3) <= eps and _on_segment(p1, p2, q1, eps):
        return True
    if abs(d4) <= eps and _on_segment(p1, q2, q1, eps):
        return True
    return False


def _check_no_self_intersection(vertices_lat_lon: Sequence[Tuple[float, float]]) -> None:
    """Validate simple polygon edges (adjacent edges share only endpoints; non-adjacent edges never intersect)."""
    n = len(vertices_lat_lon)
    if n < 3:
        raise PolygonValidationError("At least 3 distinct boundary vertices are required.")

    mean_lat_rad = math.radians(sum(v[0] for v in vertices_lat_lon) / n)
    cos_lat = max(0.05, abs(math.cos(mean_lat_rad)))
    proj = [(lon * cos_lat, lat) for lat, lon in vertices_lat_lon]

    edges = [(proj[i], proj[(i + 1) % n]) for i in range(n)]
    for i in range(n):
        p1, q1 = edges[i]
        for j in range(i + 1, n):
            # Skip identical edge or adjacent edges sharing a corner
            if j == (i + 1) % n or i == (j + 1) % n:
                continue
            p2, q2 = edges[j]
            if _segments_intersect(p1, q1, p2, q2):
                raise PolygonValidationError(
                    "Polygon boundary cannot cross or overlap itself (self-intersecting edge detected). "
                    "Edit or undo crossing boundary points and try again."
                )


def _polygon_area_centroid(vertices_lat_lon: Sequence[Tuple[float, float]]) -> Tuple[float, float]:
    """Compute area-weighted planar shoelace centroid in (lat, lon) so dense GPS edges do not bias centroid."""
    n = len(vertices_lat_lon)
    twice_area = 0.0
    cx = 0.0
    cy = 0.0
    for i in range(n):
        lat1, lon1 = vertices_lat_lon[i]
        lat2, lon2 = vertices_lat_lon[(i + 1) % n]
        cross = lon1 * lat2 - lon2 * lat1
        twice_area += cross
        cx += (lon1 + lon2) * cross
        cy += (lat1 + lat2) * cross

    if abs(twice_area) < 1e-12:
        return (
            sum(v[0] for v in vertices_lat_lon) / n,
            sum(v[1] for v in vertices_lat_lon) / n,
        )
    factor = 1.0 / (3.0 * twice_area)
    return (cy * factor, cx * factor)


def extract_vertices_from_geojson(boundary_geojson: Any) -> List[Tuple[float, float]]:
    """Strictly parse and validate a closed GeoJSON Polygon into open (lat, lon) vertices."""
    if not isinstance(boundary_geojson, dict):
        raise PolygonValidationError("boundary_geojson must be a GeoJSON object.")

    geom = boundary_geojson
    if geom.get("type") == "Feature":
        geom = geom.get("geometry")
        if not isinstance(geom, dict):
            raise PolygonValidationError("GeoJSON Feature must contain a valid geometry object.")

    if geom.get("type") != "Polygon":
        raise PolygonValidationError(
            f"Unsupported GeoJSON geometry type {geom.get('type')!r}; expected 'Polygon'."
        )

    coords = geom.get("coordinates")
    if not isinstance(coords, list) or not coords:
        raise PolygonValidationError("GeoJSON Polygon must define a non-empty 'coordinates' ring list.")

    outer_ring = coords[0]
    if not isinstance(outer_ring, list):
        raise PolygonValidationError("GeoJSON Polygon outer ring must be a coordinate list.")
    if len(outer_ring) > MAX_POLYGON_VERTICES + 1:
        raise PolygonValidationError(
            f"Polygon exceeds maximum supported boundary vertices ({MAX_POLYGON_VERTICES})."
        )
    if len(outer_ring) < 4:
        raise PolygonValidationError(
            "GeoJSON Polygon outer ring must contain at least 4 coordinates (3 corners + closing coordinate)."
        )

    parsed_ring: List[Tuple[float, float]] = []
    for idx, pt in enumerate(outer_ring):
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            raise PolygonValidationError(
                f"Coordinate #{idx + 1} in GeoJSON ring must be [longitude, latitude]."
            )
        lon_raw, lat_raw = pt[0], pt[1]
        parsed_ring.append(_validate_finite_lat_lon(lat_raw, lon_raw, index=idx))

    if not _coords_equal(parsed_ring[0], parsed_ring[-1], tol=CLOSURE_EPS_DEG):
        raise PolygonValidationError(
            "GeoJSON Polygon ring is not closed; the first and last [longitude, latitude] points must match."
        )

    open_vertices = parsed_ring[:-1]
    return validate_open_vertices(open_vertices)


def validate_open_vertices(vertices_lat_lon: Sequence[Tuple[Any, Any]]) -> List[Tuple[float, float]]:
    """Validate ordered boundary corners (lat, lon) without silently altering user geometry."""
    if not isinstance(vertices_lat_lon, Sequence):
        raise PolygonValidationError("Boundary vertices must be an ordered sequence.")
    if len(vertices_lat_lon) > MAX_POLYGON_VERTICES:
        raise PolygonValidationError(
            f"Polygon exceeds maximum supported boundary vertices ({MAX_POLYGON_VERTICES})."
        )
    if len(vertices_lat_lon) < 3:
        raise PolygonValidationError("At least 3 distinct boundary corners are required to form a polygon.")

    validated: List[Tuple[float, float]] = []
    for idx, pair in enumerate(vertices_lat_lon):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise PolygonValidationError(f"Vertex #{idx + 1} must be a (latitude, longitude) pair.")
        lat_f, lon_f = _validate_finite_lat_lon(pair[0], pair[1], index=idx)
        if validated and _coords_equal(validated[-1], (lat_f, lon_f)):
            raise PolygonValidationError(
                f"Duplicate consecutive boundary vertex detected at corners #{idx} and #{idx + 1}."
            )
        validated.append((lat_f, lon_f))

    if _coords_equal(validated[0], validated[-1]):
        raise PolygonValidationError(
            "Duplicate closing vertex in open vertex list (last corner matches first corner)."
        )

    # Ensure >= 3 genuinely distinct points overall
    distinct_rounded = {(round(lat, 7), round(lon, 7)) for lat, lon in validated}
    if len(distinct_rounded) < 3:
        raise PolygonValidationError("At least 3 distinct boundary coordinates are required.")

    _check_no_self_intersection(validated)
    return validated


def vertices_to_geojson_polygon(vertices_lat_lon: Sequence[Tuple[float, float]]) -> Dict[str, Any]:
    """Construct canonical RFC 7946 closed GeoJSON Polygon ([lon, lat]) from validated (lat, lon) vertices."""
    ring = [[round(lon, 8), round(lat, 8)] for lat, lon in vertices_lat_lon]
    ring.append(list(ring[0]))
    return {
        "type": "Polygon",
        "coordinates": [ring],
    }


def _round_decimal(val: Decimal, places: str) -> float:
    return float(val.quantize(Decimal(places), rounding=ROUND_HALF_UP))


def measure_polygon_vertices(vertices_lat_lon: Sequence[Tuple[Any, Any]]) -> GeodesicMeasurementResult:
    """Validate open (lat, lon) corners and compute WGS84 ellipsoidal geodesic area & perimeter."""
    clean_vertices = validate_open_vertices(vertices_lat_lon)
    poly = Geodesic.WGS84.Polygon(polyline=False)
    for lat, lon in clean_vertices:
        poly.AddPoint(lat, lon)
    _num, perimeter_m, signed_area_sq_m = poly.Compute(reverse=False, sign=True)

    area_sq_m = abs(float(signed_area_sq_m))
    perimeter_f = abs(float(perimeter_m))

    if not math.isfinite(area_sq_m) or area_sq_m < MIN_FARMLAND_AREA_SQ_M:
        raise PolygonValidationError(
            "Polygon enclosed area is too small or degenerate (must be >= 1 square metre)."
        )
    if area_sq_m > MAX_SINGLE_PLOT_AREA_SQ_M:
        raise PolygonValidationError(
            "Polygon area exceeds plausible single-plot limit (10,000 hectares). Check boundary coordinates."
        )
    if not math.isfinite(perimeter_f) or perimeter_f <= 0.0:
        raise PolygonValidationError("Polygon perimeter must be positive.")

    area_dec = Decimal(str(area_sq_m))
    acres_dec = area_dec / SQ_M_PER_ACRE
    cents_dec = acres_dec * CENTS_PER_ACRE
    ha_dec = area_dec / SQ_M_PER_HECTARE

    centroid_lat, centroid_lon = _polygon_area_centroid(clean_vertices)

    return GeodesicMeasurementResult(
        area_sq_m=_round_decimal(area_dec, "0.01"),
        area_acres=_round_decimal(acres_dec, "0.0001"),
        area_cents=_round_decimal(cents_dec, "0.01"),
        area_ha=_round_decimal(ha_dec, "0.0001"),
        perimeter_m=_round_decimal(Decimal(str(perimeter_f)), "0.01"),
        centroid_lat=round(centroid_lat, 7),
        centroid_lon=round(centroid_lon, 7),
        vertex_count=len(clean_vertices),
        boundary_geojson=vertices_to_geojson_polygon(clean_vertices),
        calculation_version=CALCULATION_VERSION,
    )


def measure_geojson_polygon(boundary_geojson: Any) -> GeodesicMeasurementResult:
    """Validate a closed GeoJSON Polygon ([lon, lat]) and compute authoritative WGS84 measurements."""
    open_vertices = extract_vertices_from_geojson(boundary_geojson)
    return measure_polygon_vertices(open_vertices)
