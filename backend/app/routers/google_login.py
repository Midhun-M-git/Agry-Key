"""Google identity is authenticated by Google and keyed only by issuer subject."""
import re

from fastapi import APIRouter, Depends, HTTPException
from google.auth.exceptions import GoogleAuthError, TransportError
from google.auth.transport.requests import Request
from google.oauth2 import id_token
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import create_access_token, create_refresh_token
from app.models.user import FarmerProfile, User, UserRole
from app.routers.auth import get_current_user
from app.schemas.user import TokenResponse, UserProfileResponse

router = APIRouter(prefix="/auth/google", tags=["Authentication & Accounts"])


class Credential(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id_token: SecretStr = Field(min_length=20, max_length=8192)


@router.get("/config")
def config():
    client = settings.GOOGLE_WEB_CLIENT_ID.strip()
    if not re.fullmatch(r"[0-9]+-[a-zA-Z0-9_-]+\.apps\.googleusercontent\.com", client):
        return {"enabled": False}
    return {"enabled": True, "client_id": client}


def _subject(item: Credential):
    client = config().get("client_id")
    if not client:
        raise HTTPException(503, "Google sign-in is not configured")
    # verify_oauth2_token checks the signature, issuer, expiry and audience.
    def fetch_certs(url, **kwargs):
        return Request()(url=url, timeout=6, **kwargs)

    try:
        claims = id_token.verify_oauth2_token(item.id_token.get_secret_value(), fetch_certs, client)
    except TransportError as exc:
        raise HTTPException(503, "Google verification temporarily unavailable") from exc
    except (GoogleAuthError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(401, "Invalid Google credential") from exc
    sub = claims.get("sub")
    if (not isinstance(sub, str) or not 1 <= len(sub) <= 255 or sub.strip() != sub
            or claims.get("aud") != client
            or claims.get("iss") not in ("https://accounts.google.com", "accounts.google.com")):
        raise HTTPException(401, "Invalid Google credential")
    return sub


@router.post("", response_model=TokenResponse)
def sign_in(item: Credential, db: Session = Depends(get_db)):
    subject = _subject(item)
    user = db.query(User).filter_by(google_subject=subject).one_or_none()
    new = user is None
    if new:
        user = User(google_subject=subject, role=UserRole.FARMER, preferred_language="en",
                    profile=FarmerProfile(state="", district="", voice_preference=True))
        db.add(user)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            user = db.query(User).filter_by(google_subject=subject).one_or_none()
            if user is None:
                raise
            new = False
    if not user.is_active or user.role != UserRole.FARMER:
        raise HTTPException(403, "Farm account unavailable")
    return TokenResponse(access_token=create_access_token(subject=user.id),
                         refresh_token=create_refresh_token(subject=user.id),
                         is_new_user=new, user=UserProfileResponse.model_validate(user))


@router.post("/link")
def link(item: Credential, current: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if current.role != UserRole.FARMER:
        raise HTTPException(403, "Farmer account required")
    subject = _subject(item)
    # Conditional write prevents two Google accounts racing to replace a link.
    try:
        updated = (db.query(User).filter(User.id == current.id, User.is_active.is_(True),
                                        User.google_subject.is_(None))
                   .update({User.google_subject: subject}, synchronize_session=False))
        if not updated and not db.query(User).filter_by(
                id=current.id, google_subject=subject, is_active=True).first():
            raise HTTPException(409, "Account already linked")
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Account already linked") from exc
    return {"linked": True}
