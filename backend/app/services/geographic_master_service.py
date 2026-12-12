"""Verified Geographic Master Registry and Coordinate/Alias Location Resolver (M8.1 Stage 1)."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from app.models.geography import GeographicLocation


def normalize_geo_name(value: Optional[str]) -> str:
    """Canonical lowercase normalization for administrative name & alias matching."""
    if not value:
        return ""
    cleaned = re.sub(r"[\s\-_]+", " ", str(value).strip().lower())
    return cleaned.strip()


# Authoritative Kerala / LGD verified pilot geography records.
# Note: boundary_verified=False until official LSGD/Survey polygon GeoJSON is imported.
VERIFIED_PALAKKAD_PILOT_GEOGRAPHIES: Tuple[Dict[str, Any], ...] = (
    {
        "geo_id": "IN-KL",
        "official_name": "Kerala",
        "geo_type": "STATE",
        "parent_geo_id": None,
        "official_admin_code": "LGD:32",
        "state": "Kerala",
        "district": None,
        "aliases": ["Kerala", "Keralam"],
        "centroid_lat": 10.8505,
        "centroid_lon": 76.2711,
        "boundary_geojson": None,
        "boundary_source": None,
        "boundary_verified": False,
        "verification_status": "VERIFIED",
        "source_reference": "Local Government Directory (LGD) — State Code 32",
    },
    {
        "geo_id": "IN-KL-PKD",
        "official_name": "Palakkad",
        "geo_type": "DISTRICT",
        "parent_geo_id": "IN-KL",
        "official_admin_code": "LSGD:D0900",
        "state": "Kerala",
        "district": "Palakkad",
        "aliases": ["Palakkad", "Palakad", "Palakkad District"],
        "centroid_lat": 10.7867,
        "centroid_lon": 76.6547,
        "boundary_geojson": None,
        "boundary_source": None,
        "boundary_verified": False,
        "verification_status": "VERIFIED",
        "source_reference": "Kerala LSGD / Palakkad District Administration",
    },
    {
        "geo_id": "IN-KL-PKD-BLK-6360",
        "official_name": "Malampuzha Block Panchayat",
        "geo_type": "BLOCK",
        "parent_geo_id": "IN-KL-PKD",
        "official_admin_code": "LGD:6360|LSGD:B091300",
        "state": "Kerala",
        "district": "Palakkad",
        "aliases": ["Malampuzha", "Malampuzha Block", "Malampuzha Block Panchayat"],
        "centroid_lat": None,
        "centroid_lon": None,
        "boundary_geojson": None,
        "boundary_source": None,
        "boundary_verified": False,
        "verification_status": "VERIFIED",
        "source_reference": "LGD Block Panchayat 6360 / Kerala LSGD B091300",
    },
    {
        "geo_id": "IN-KL-PKD-GP-221643",
        "official_name": "Pudussery Grama Panchayat",
        "geo_type": "GRAMA_PANCHAYAT",
        "parent_geo_id": "IN-KL-PKD-BLK-6360",
        "official_admin_code": "LGD:221643",
        "state": "Kerala",
        "district": "Palakkad",
        "aliases": [
            "Pudussery",
            "Puthussery",
            "Pudussery Grama Panchayat",
            "Puthussery Grama Panchayat",
        ],
        "centroid_lat": None,
        "centroid_lon": None,
        "boundary_geojson": None,
        "boundary_source": None,
        "boundary_verified": False,
        "verification_status": "VERIFIED",
        "source_reference": "LGD Local Body 221643 (Malampuzha Block, Palakkad)",
    },
    {
        "geo_id": "IN-KL-PKD-BLK-6049",
        "official_name": "Chittur Block Panchayat",
        "geo_type": "BLOCK",
        "parent_geo_id": "IN-KL-PKD",
        "official_admin_code": "LGD:6049|LSGD:B090900",
        "state": "Kerala",
        "district": "Palakkad",
        "aliases": ["Chittur", "Chittur Block", "Chittur Block Panchayat"],
        "centroid_lat": None,
        "centroid_lon": None,
        "boundary_geojson": None,
        "boundary_source": None,
        "boundary_verified": False,
        "verification_status": "VERIFIED",
        "source_reference": "LGD Block Panchayat 6049 / Kerala LSGD B090900",
    },
    {
        "geo_id": "IN-KL-PKD-MUN-252178",
        "official_name": "Chittur-Thathamangalam Municipality",
        "geo_type": "MUNICIPALITY",
        "parent_geo_id": "IN-KL-PKD",
        "official_admin_code": "LGD:252178",
        "state": "Kerala",
        "district": "Palakkad",
        "aliases": [
            "Chittur",
            "Chittur-Thathamangalam",
            "Chittur Thathamangalam",
            "Chittur-Thathamangalam Municipality",
        ],
        "centroid_lat": None,
        "centroid_lon": None,
        "boundary_geojson": None,
        "boundary_source": None,
        "boundary_verified": False,
        "verification_status": "VERIFIED",
        "source_reference": "LGD Local Body 252178 (Palakkad District)",
    },
    {
        "geo_id": "IN-KL-PKD-GP-221620",
        "official_name": "Nallepilly Grama Panchayat",
        "geo_type": "GRAMA_PANCHAYAT",
        "parent_geo_id": "IN-KL-PKD-BLK-6049",
        "official_admin_code": "LGD:221620|LSGD:G090903",
        "state": "Kerala",
        "district": "Palakkad",
        "aliases": [
            "Nallepilly",
            "Nalleppilly",
            "Nallepilly Grama Panchayat",
            "Nalleppilly Grama Panchayat",
        ],
        "centroid_lat": None,
        "centroid_lon": None,
        "boundary_geojson": None,
        "boundary_source": None,
        "boundary_verified": False,
        "verification_status": "VERIFIED",
        "source_reference": "LGD Local Body 221620 / Kerala LSGD G090903 (Chittur Block)",
    },
    {
        "geo_id": "IN-KL-PKD-VIL-627658",
        "official_name": "Nallepilly Village",
        "geo_type": "VILLAGE",
        "parent_geo_id": "IN-KL-PKD-GP-221620",
        "official_admin_code": "LGD:627658",
        "state": "Kerala",
        "district": "Palakkad",
        "aliases": ["Nallepilly", "Nalleppilly", "Nallepilly Village", "Nalleppilly Village"],
        "centroid_lat": None,
        "centroid_lon": None,
        "boundary_geojson": None,
        "boundary_source": None,
        "boundary_verified": False,
        "verification_status": "VERIFIED",
        "source_reference": "LGD Village Code 627658 (Nallepilly Grama Panchayat, Chittur)",
    },
)


def _point_in_ring(lon: float, lat: float, ring: Sequence[Sequence[float]]) -> bool:
    """Ray-casting point-in-polygon test on a closed [lon, lat] ring."""
    if len(ring) < 3:
        return False
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = float(ring[i][0]), float(ring[i][1])
        xj, yj = float(ring[j][0]), float(ring[j][1])
        intersects = ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-15) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def _point_in_polygon_coords(lon: float, lat: float, poly_coords: Sequence[Any]) -> bool:
    if not poly_coords:
        return False
    if not _point_in_ring(lon, lat, poly_coords[0]):
        return False
    # Exclude interior holes
    for hole in poly_coords[1:]:
        if _point_in_ring(lon, lat, hole):
            return False
    return True


def point_in_geojson_geometry(latitude: float, longitude: float, geojson: Optional[Dict[str, Any]]) -> bool:
    """Check whether (latitude, longitude) falls inside a GeoJSON Polygon or MultiPolygon."""
    if not isinstance(geojson, dict):
        return False
    geom = geojson.get("geometry") if geojson.get("type") == "Feature" else geojson
    if not isinstance(geom, dict):
        return False
    gtype = geom.get("type")
    coords = geom.get("coordinates")
    if not coords:
        return False
    if gtype == "Polygon":
        return _point_in_polygon_coords(longitude, latitude, coords)
    if gtype == "MultiPolygon":
        return any(_point_in_polygon_coords(longitude, latitude, poly) for poly in coords)
    return False


@dataclass(frozen=True)
class GeographicNodeSummary:
    geo_id: str
    official_name: str
    geo_type: str
    parent_geo_id: Optional[str]
    official_admin_code: Optional[str]
    state: str
    district: Optional[str]
    verification_status: str
    source_reference: str


@dataclass(frozen=True)
class GeographicResolutionResult:
    status: str  # RESOLVED, AMBIGUOUS, UNRESOLVED
    match_method: str
    location: Optional[GeographicNodeSummary]
    parent_chain: List[GeographicNodeSummary] = field(default_factory=list)
    candidates: List[GeographicNodeSummary] = field(default_factory=list)
    user_entered_location: Dict[str, Any] = field(default_factory=dict)
    reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _node_from_row(row: Any) -> GeographicNodeSummary:
    if isinstance(row, dict):
        return GeographicNodeSummary(
            geo_id=row["geo_id"],
            official_name=row["official_name"],
            geo_type=row["geo_type"],
            parent_geo_id=row.get("parent_geo_id"),
            official_admin_code=row.get("official_admin_code"),
            state=row["state"],
            district=row.get("district"),
            verification_status=row.get("verification_status", "VERIFIED"),
            source_reference=row["source_reference"],
        )
    return GeographicNodeSummary(
        geo_id=row.geo_id,
        official_name=row.official_name,
        geo_type=row.geo_type,
        parent_geo_id=row.parent_geo_id,
        official_admin_code=row.official_admin_code,
        state=row.state,
        district=row.district,
        verification_status=row.verification_status,
        source_reference=row.source_reference,
    )


def ensure_pilot_geographies_seeded(db: Session) -> int:
    """Idempotently seed or refresh verified Palakkad pilot geographic nodes in parent-first order."""
    existing_by_id = {
        r.geo_id: r for r in db.query(GeographicLocation).all()
    }
    inserted = 0
    now = datetime.now(timezone.utc)
    for rec in VERIFIED_PALAKKAD_PILOT_GEOGRAPHIES:
        existing = existing_by_id.get(rec["geo_id"])
        if existing is not None:
            existing.official_name = rec["official_name"]
            existing.normalized_name = normalize_geo_name(rec["official_name"])
            existing.aliases = list(rec["aliases"])
            existing.geo_type = rec["geo_type"]
            existing.parent_geo_id = rec["parent_geo_id"]
            existing.official_admin_code = rec["official_admin_code"]
            existing.state = rec["state"]
            existing.district = rec["district"]
            existing.verification_status = rec["verification_status"]
            existing.source_reference = rec["source_reference"]
            existing.updated_at = now
            continue
        db.add(
            GeographicLocation(
                geo_id=rec["geo_id"],
                official_name=rec["official_name"],
                normalized_name=normalize_geo_name(rec["official_name"]),
                aliases=list(rec["aliases"]),
                geo_type=rec["geo_type"],
                parent_geo_id=rec["parent_geo_id"],
                official_admin_code=rec["official_admin_code"],
                state=rec["state"],
                district=rec["district"],
                centroid_lat=rec["centroid_lat"],
                centroid_lon=rec["centroid_lon"],
                boundary_geojson=rec["boundary_geojson"],
                boundary_source=rec["boundary_source"],
                boundary_verified=rec["boundary_verified"],
                verification_status=rec["verification_status"],
                source_reference=rec["source_reference"],
                created_at=now,
                updated_at=now,
            )
        )
        inserted += 1
    db.flush()
    return inserted


class GeographicMasterService:
    """Resolves locality names, aliases, admin codes, and verified boundaries without guessing."""

    _GEO_TYPE_PRIORITY = {
        "VILLAGE": 5,
        "GRAMA_PANCHAYAT": 4,
        "MUNICIPALITY": 4,
        "BLOCK": 3,
        "TALUK": 3,
        "DISTRICT": 2,
        "STATE": 1,
    }

    @staticmethod
    def _load_nodes(db: Optional[Session]) -> List[Any]:
        if db is not None:
            return db.query(GeographicLocation).all()
        return list(VERIFIED_PALAKKAD_PILOT_GEOGRAPHIES)

    @staticmethod
    def _get_field(node: Any, name: str) -> Any:
        return node[name] if isinstance(node, dict) else getattr(node, name)

    def _build_parent_chain(self, node: Any, by_id: Dict[str, Any]) -> List[GeographicNodeSummary]:
        chain: List[GeographicNodeSummary] = []
        cur = node
        seen: set[str] = set()
        while cur is not None:
            gid = self._get_field(cur, "geo_id")
            if gid in seen:
                break
            seen.add(gid)
            chain.append(_node_from_row(cur))
            parent_id = self._get_field(cur, "parent_geo_id")
            cur = by_id.get(parent_id) if parent_id else None
        return chain

    def resolve_location(
        self,
        db: Optional[Session] = None,
        *,
        locality_name: Optional[str] = None,
        geo_type: Optional[str] = None,
        district: Optional[str] = None,
        state: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        admin_code: Optional[str] = None,
    ) -> GeographicResolutionResult:
        user_input = {
            "locality_name": locality_name,
            "geo_type": geo_type,
            "district": district,
            "state": state,
            "latitude": latitude,
            "longitude": longitude,
            "admin_code": admin_code,
        }
        # Only explicitly VERIFIED records participate in resolution; an
        # UNVERIFIED node can neither match nor appear in a verified child's
        # parent chain (by_id is built from the same filtered set).
        nodes = [
            n
            for n in self._load_nodes(db)
            if str(self._get_field(n, "verification_status") or "").strip().upper() == "VERIFIED"
        ]
        by_id = {self._get_field(n, "geo_id"): n for n in nodes}

        norm_state = normalize_geo_name(state)
        norm_dist = normalize_geo_name(district)
        norm_type = geo_type.strip().upper() if geo_type else None

        def _scope_matches(n: Any) -> bool:
            n_state = normalize_geo_name(self._get_field(n, "state"))
            n_dist = normalize_geo_name(self._get_field(n, "district"))
            if norm_state and n_state != norm_state:
                return False
            if norm_dist and n_dist and n_dist != norm_dist:
                return False
            if norm_type and self._get_field(n, "geo_type") != norm_type:
                return False
            return True

        # 1. Verified Point-in-Polygon boundary lookup (only when boundary_verified == True)
        if latitude is not None and longitude is not None:
            pip_matches = [
                n
                for n in nodes
                if _scope_matches(n)
                and bool(self._get_field(n, "boundary_verified"))
                and point_in_geojson_geometry(latitude, longitude, self._get_field(n, "boundary_geojson"))
            ]
            if len(pip_matches) == 1:
                chosen = pip_matches[0]
                return GeographicResolutionResult(
                    status="RESOLVED",
                    match_method="VERIFIED_BOUNDARY_PIP",
                    location=_node_from_row(chosen),
                    parent_chain=self._build_parent_chain(chosen, by_id),
                    user_entered_location=user_input,
                )
            if len(pip_matches) > 1:
                # Pick finest hierarchy if strictly nested (child -> parent), else ambiguous
                pip_matches.sort(
                    key=lambda n: self._GEO_TYPE_PRIORITY.get(self._get_field(n, "geo_type"), 0),
                    reverse=True,
                )
                finest = pip_matches[0]
                finest_chain = {c.geo_id for c in self._build_parent_chain(finest, by_id)}
                if all(self._get_field(m, "geo_id") in finest_chain for m in pip_matches):
                    return GeographicResolutionResult(
                        status="RESOLVED",
                        match_method="VERIFIED_BOUNDARY_PIP",
                        location=_node_from_row(finest),
                        parent_chain=self._build_parent_chain(finest, by_id),
                        user_entered_location=user_input,
                    )
                return GeographicResolutionResult(
                    status="AMBIGUOUS",
                    match_method="VERIFIED_BOUNDARY_PIP",
                    location=None,
                    candidates=[_node_from_row(m) for m in pip_matches],
                    user_entered_location=user_input,
                    reason="Coordinate matched multiple non-nested verified boundaries.",
                )

        # 2. Official Admin Code lookup
        if admin_code:
            ac_norm = admin_code.strip().lower()
            code_matches = [
                n
                for n in nodes
                if _scope_matches(n)
                and self._get_field(n, "official_admin_code")
                and ac_norm in str(self._get_field(n, "official_admin_code")).lower().split("|")
            ]
            if len(code_matches) == 1:
                chosen = code_matches[0]
                return GeographicResolutionResult(
                    status="RESOLVED",
                    match_method="ADMIN_CODE",
                    location=_node_from_row(chosen),
                    parent_chain=self._build_parent_chain(chosen, by_id),
                    user_entered_location=user_input,
                )

        # 3. Official Name & Verified Alias lookup
        norm_query = normalize_geo_name(locality_name)
        if norm_query:
            exact_matches = [
                n
                for n in nodes
                if _scope_matches(n)
                and normalize_geo_name(self._get_field(n, "official_name")) == norm_query
            ]
            if len(exact_matches) == 1:
                chosen = exact_matches[0]
                return GeographicResolutionResult(
                    status="RESOLVED",
                    match_method="EXACT_NAME",
                    location=_node_from_row(chosen),
                    parent_chain=self._build_parent_chain(chosen, by_id),
                    user_entered_location=user_input,
                )

            alias_matches = [
                n
                for n in nodes
                if _scope_matches(n)
                and any(normalize_geo_name(a) == norm_query for a in (self._get_field(n, "aliases") or []))
            ]
            if len(alias_matches) == 1:
                chosen = alias_matches[0]
                return GeographicResolutionResult(
                    status="RESOLVED",
                    match_method="VERIFIED_ALIAS",
                    location=_node_from_row(chosen),
                    parent_chain=self._build_parent_chain(chosen, by_id),
                    user_entered_location=user_input,
                )
            if len(alias_matches) > 1:
                # If all matches belong to the same direct parent-child chain (e.g. Nallepilly GP & Nallepilly Village),
                # resolve to the Grama Panchayat unless VILLAGE was explicitly requested.
                chains = [
                    {c.geo_id for c in self._build_parent_chain(m, by_id)}
                    for m in alias_matches
                ]
                finest_idx = max(
                    range(len(alias_matches)),
                    key=lambda idx: self._GEO_TYPE_PRIORITY.get(
                        self._get_field(alias_matches[idx], "geo_type"), 0
                    ),
                )
                if all(self._get_field(m, "geo_id") in chains[finest_idx] for m in alias_matches):
                    # Prefer GRAMA_PANCHAYAT as default local unit when caller did not specify VILLAGE
                    gp = next(
                        (m for m in alias_matches if self._get_field(m, "geo_type") == "GRAMA_PANCHAYAT"),
                        alias_matches[finest_idx],
                    )
                    return GeographicResolutionResult(
                        status="RESOLVED",
                        match_method="VERIFIED_ALIAS",
                        location=_node_from_row(gp),
                        parent_chain=self._build_parent_chain(gp, by_id),
                        user_entered_location=user_input,
                    )
                return GeographicResolutionResult(
                    status="AMBIGUOUS",
                    match_method="VERIFIED_ALIAS",
                    location=None,
                    candidates=[_node_from_row(m) for m in alias_matches],
                    user_entered_location=user_input,
                    reason=(
                        f"Locality '{locality_name}' matches multiple distinct administrative entities; "
                        "manual confirmation required."
                    ),
                )

        return GeographicResolutionResult(
            status="UNRESOLVED",
            match_method="NONE",
            location=None,
            user_entered_location=user_input,
            reason=(
                "No verified locality or verified boundary matched the supplied input."
                if (norm_query or (latitude is not None and longitude is not None))
                else "No locality name, admin code, or coordinates supplied."
            ),
        )


geographic_master_service = GeographicMasterService()
