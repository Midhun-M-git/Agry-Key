"""Versioned Knowledge Pack endpoints for bandwidth-safe offline edge sync."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.intelligence.knowledge_pack import build_knowledge_pack, build_pack_manifest

router = APIRouter(prefix="/knowledge-pack", tags=["Edge Knowledge Pack"])


def _validate_state(state: str) -> str:
    cleaned = (state or "").strip()
    if not cleaned or len(cleaned) > 60:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Valid state name is required.",
        )
    return cleaned


@router.get("/{state}/manifest")
def get_knowledge_pack_manifest(
    state: str,
    response: Response,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Return a tiny manifest so mobile edge clients skip unchanged downloads."""
    state_clean = _validate_state(state)
    pack = build_knowledge_pack(db, state_clean)
    manifest = build_pack_manifest(pack)
    response.headers["ETag"] = f'"{manifest["sha256"]}"'
    response.headers["Cache-Control"] = "public, max-age=300"
    return manifest


@router.get("/{state}")
def get_knowledge_pack(
    state: str,
    response: Response,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Return the full SHA-256-verified reference Knowledge Pack for a state."""
    state_clean = _validate_state(state)
    pack = build_knowledge_pack(db, state_clean)
    response.headers["ETag"] = f'"{pack["sha256"]}"'
    response.headers["X-AgryKey-Pack-Version"] = pack["pack_version"]
    response.headers["X-AgryKey-Pack-SHA256"] = pack["sha256"]
    response.headers["Cache-Control"] = "public, max-age=300"
    return pack
