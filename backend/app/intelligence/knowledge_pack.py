"""Versioned, SHA-256-verified Knowledge Pack builder for offline edge clients.

Guarantees:
- Strictly derived from verified DB rows (zero fabricated values or defaults).
- Offline packs ALWAYS mark market priors `is_live: false` so stale data never
  masquerades as live quotes.
- Deterministic canonical JSON hashing so mobile clients can verify integrity
  before atomically swapping packs on disk.
- Compact footprint (<2 MB per state) suitable for 3 GB RAM phones.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, time, timezone
from typing import Any, Dict, List

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.intelligence.processing.evidence import market_evidence, today_ist, IST
from app.intelligence.decision.catalog_adapter import KAU_ICAR_SUPPLEMENTAL_METADATA
from app.models.economics import MarketPriceTrend
from app.models.scheme import Scheme
from app.services.agricultural_data_service import agricultural_data_service

SCHEMA_VERSION = 1

_OFFLINE_NAV_SYNONYMS: Dict[str, Dict[str, str]] = {
    "en": {
        "prices": "openMarket",
        "market": "openMarket",
        "weather": "openWeather",
        "rain": "openWeather",
        "alerts": "openAlerts",
        "crops": "openCropPlanner",
        "farm map": "openFarmMap",
        "profit": "openProfitPlanner",
        "products": "openProducts",
        "orders": "openOrders",
        "schemes": "openSchemes",
        "community": "openCommunity",
        "profile": "openProfile",
        "go back": "goBack",
    },
    "ml": {
        "വില": "openMarket",
        "വിലകൾ": "openMarket",
        "വിപണി": "openMarket",
        "കാലാവസ്ഥ": "openWeather",
        "മഴ": "openWeather",
        "മുന്നറിയിപ്പ്": "openAlerts",
        "വിളകൾ": "openCropPlanner",
        "കൃഷിയിടം": "openFarmMap",
        "ലാഭം": "openProfitPlanner",
        "ഉൽപ്പന്നങ്ങൾ": "openProducts",
        "ഓർഡറുകൾ": "openOrders",
        "പദ്ധതികൾ": "openSchemes",
        "പ്രൊഫൈൽ": "openProfile",
        "തിരികെ": "goBack",
    },
}


def canonical_json_bytes(payload: Dict[str, Any]) -> bytes:
    """Serialize payload deterministically (sorted keys, compact separators)."""
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


def compute_pack_sha256(pack_without_hash: Dict[str, Any]) -> str:
    """Compute SHA-256 hex digest over the pack excluding any `sha256` field."""
    clean = {k: v for k, v in pack_without_hash.items() if k != "sha256"}
    return hashlib.sha256(canonical_json_bytes(clean)).hexdigest()


def _fetch_district_price_priors(
    db: Session,
    state_clean: str,
    *,
    max_rows: int = 250,
) -> List[Dict[str, Any]]:
    m = MarketPriceTrend
    ordering = (m.observation_date.desc(), m.fetched_at.desc(), m.id.desc())
    rank = func.row_number().over(
        partition_by=(
            func.lower(m.district),
            func.lower(m.commodity_name),
            func.lower(func.trim(func.coalesce(m.variety, ""))),
            func.lower(func.trim(func.coalesce(m.grade, ""))),
        ),
        order_by=ordering,
    )
    ranked = (
        db.query(m.id.label("price_id"), rank.label("position"))
        .filter(*market_evidence(), func.lower(m.state) == state_clean.lower())
        .subquery()
    )
    rows = (
        db.query(m)
        .join(ranked, m.id == ranked.c.price_id)
        .filter(ranked.c.position == 1)
        .order_by(*ordering)
        .limit(max_rows)
        .all()
    )

    priors: List[Dict[str, Any]] = []
    for row in rows:
        priors.append(
            {
                "district": row.district,
                "mandi": row.mandi_name,
                "crop": row.commodity_name,
                "variety": row.variety,
                "grade": row.grade,
                "modal_price": float(row.modal_price),
                "unit": row.price_unit,
                "observation_date": row.observation_date.isoformat()
                if row.observation_date
                else None,
                "official_source": row.official_source,
                "is_live": False,  # Offline packs are always reference snapshots.
            }
        )
    return priors


def _fetch_verified_schemes(db: Session, state_clean: str) -> List[Dict[str, Any]]:
    rows = (
        db.query(Scheme)
        .filter(
            Scheme.is_active.is_(True),
            Scheme.verification_status == "verified",
            or_(
                Scheme.level == "CENTRAL",
                func.lower(func.coalesce(Scheme.state, "")) == state_clean.lower(),
            ),
        )
        .order_by(Scheme.code.asc())
        .limit(100)
        .all()
    )
    return [
        {
            "code": s.code,
            "name": s.name,
            "level": s.level,
            "sector": s.sector,
            "official_url": s.official_url,
            "last_checked_at": s.last_checked_at.isoformat() if s.last_checked_at else None,
        }
        for s in rows
    ]


def _fetch_reference_crop_profiles(state_clean: str) -> List[Dict[str, Any]]:
    """Include only catalog profiles with a cited planting window for this state."""
    profiles = []
    for crop in agricultural_data_service.list_supported_crops():
        metadata = KAU_ICAR_SUPPLEMENTAL_METADATA.get(crop.crop_id, {})
        windows = [
            season for season in metadata.get("seasons", ())
            if state_clean and state_clean.casefold() == season.region.split("/")[0].strip().casefold()
        ]
        if not windows:
            continue
        profiles.append({
            "crop_key": crop.crop_id,
            "name_en": crop.crop_name,
            "season_window": sorted({season.season_name for season in windows}),
            "duration_days": metadata.get("duration_days_typical"),
            "source_id": metadata.get("duration_source_id") or next(iter(crop.source_ids), None),
            "season_sources": sorted({season.source for season in windows}),
        })
    return sorted(profiles, key=lambda item: item["crop_key"])


def build_knowledge_pack(
    db: Session,
    state: str,
    *,
    generated_at: datetime | None = None,
) -> Dict[str, Any]:
    """Assemble a compact, provenance-tagged pack with a SHA-256 integrity checksum."""
    state_clean = (state or "").strip()
    # Both manifest and body are built in separate requests. A stable daily
    # timestamp keeps their hash/version identical while the source rows stay
    # unchanged, so clients do not redownload the same pack on every check.
    ts = generated_at or datetime.combine(today_ist(), time.min, tzinfo=IST)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    ts = ts.astimezone(timezone.utc).replace(microsecond=0)

    priors = _fetch_district_price_priors(db, state_clean)
    schemes = _fetch_verified_schemes(db, state_clean)
    crop_profiles = _fetch_reference_crop_profiles(state_clean)
    districts = sorted({p["district"] for p in priors if p.get("district")})

    # Derive pack_version deterministically from content hash + date so unchanged
    # content yields identical versions and zero unnecessary mobile downloads.
    content: Dict[str, Any] = {
        "crop_profiles": crop_profiles,
        "district_price_priors": priors,
        "schemes_summary": schemes,
        "navigation_synonyms": _OFFLINE_NAV_SYNONYMS,
    }
    content_digest = hashlib.sha256(canonical_json_bytes(content)).hexdigest()[:10]
    pack_version = f"{ts.strftime('%Y.%m.%d')}.{content_digest}"

    pack: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "pack_version": pack_version,
        "region": {
            "state": state_clean,
            "districts": districts,
        },
        "generated_at": ts.isoformat(),
        "data_quality": "VERIFIED_REFERENCE" if (priors or schemes or crop_profiles) else "EMPTY_REFERENCE",
        "content": content,
    }
    pack["sha256"] = compute_pack_sha256(pack)
    return pack


def build_pack_manifest(pack: Dict[str, Any]) -> Dict[str, Any]:
    """Return a lightweight (<400 B) manifest for bandwidth-safe version checks."""
    raw = canonical_json_bytes(pack)
    return {
        "schema_version": pack["schema_version"],
        "pack_version": pack["pack_version"],
        "state": pack["region"]["state"],
        "generated_at": pack["generated_at"],
        "data_quality": pack["data_quality"],
        "sha256": pack["sha256"],
        "size_bytes": len(raw),
        "price_priors_count": len(pack["content"]["district_price_priors"]),
        "schemes_count": len(pack["content"]["schemes_summary"]),
    }
