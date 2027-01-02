"""District FedAvg for on-device training. No raw sale records or individual
updates are persisted. Only completed rounds are returned to phones.
"""
from datetime import date
from hashlib import sha256
from math import hypot
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.intelligence.processing.evidence import today_ist
from app.models.learning import OnlineModel
from app.routers.onboarding import get_authorized_farmer_profile

router = APIRouter(prefix="/learning/federated", tags=["Learning"])
SCHEMA = "sales-v1"
PRODUCTS = ("paddy", "banana", "ginger", "groundnut", "tapioca",
            "leaves", "stems", "straw", "riceFish")
MIN_FARMS = 20
CLIP = 0.35
WEIGHT_LIMIT = 2.0
Coordinate = Annotated[float, Field(strict=True, ge=-CLIP, le=CLIP)]


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    version: StrictInt = Field(ge=0)
    delta: list[Coordinate] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def bounded(self):
        if hypot(*self.delta) > CLIP + 1e-9:
            raise ValueError("Excessive model update")
        return self


class RoundBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    protocol: Literal["sales-v1"]
    consent: StrictBool
    profile_id: StrictInt = Field(gt=0)
    pool: str = Field(pattern=r"^[a-f0-9]{64}$")
    updates: dict[str, Update] = Field(min_length=1, max_length=len(PRODUCTS))

    @model_validator(mode="after")
    def valid(self):
        if not self.consent or not self.updates.keys() <= set(PRODUCTS):
            raise ValueError("Consent and known products required")
        return self


def _pool(profile):
    region = [(v or "").strip().casefold() for v in (profile.state, profile.district)]
    if not all(region) or not any(p.farmer_confirmed for p in profile.plots):
        raise HTTPException(422, "Confirm a farm and district first")
    return sha256(repr(region).encode()).hexdigest()


def _current(state, today):
    # Pure projection also used by GET. Expire incomplete rounds and models
    # independently. Increment the version to invalidate delayed submissions.
    models = {}
    for name in PRODUCTS:
        model = dict(state.get(name, {}))
        version = model.get("version", 0)
        published = model.get("published")
        started = model.get("started")
        expired = published and (today - date.fromisoformat(published)).days >= 90
        abandoned = started and (today - date.fromisoformat(started)).days >= 30
        if expired or abandoned:
            # A phone may already have fetched the abandoned-round version
            # before the published weights expire, without an intervening POST.
            version += int(bool(expired)) + int(bool(abandoned))
            model = {} if expired else {"published": published, "weights": model["weights"]}
        models[name] = {
            "version": version, "published": model.get("published"),
            "weights": model.get("weights", [0.0] * 3),
            "started": model.get("started"), "members": model.get("members", []),
            "total": model.get("total", [0.0] * 3),
        }
    return models


def _public(profile, pool, models, today):
    return {
        "protocol": SCHEMA, "pool": pool, "profile_id": profile.id,
        "state": profile.state.strip(), "district": profile.district.strip(),
        "day": today.isoformat(),
        "models": {
            name: {"version": m["version"], "published": m["published"],
                   "weights": m["weights"], "submitted": profile.id in m["members"],
                   "open": m["published"] != today.isoformat()}
            for name, m in models.items()
        },
    }


@router.get("")
def download(response: Response, profile=Depends(get_authorized_farmer_profile), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    pool, today = _pool(profile), today_ist()
    row = db.get(OnlineModel, f"{SCHEMA}:{pool}")
    return _public(profile, pool, _current(row.state if row else {}, today), today)


@router.post("")
def contribute(batch: RoundBatch, response: Response, profile=Depends(get_authorized_farmer_profile),
               db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    pool = _pool(profile)
    if batch.profile_id != profile.id or batch.pool != pool:
        raise HTTPException(409, "Refresh the farm model")
    key = f"{SCHEMA}:{pool}"
    # Acquire a SQLite write lock before reading. PostgreSQL serializes by
    # district using FOR UPDATE, including races to create the first row.
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    try:
        db.execute(insert(OnlineModel).values(scope=key, state={}).on_conflict_do_nothing())
        row = db.execute(select(OnlineModel).where(OnlineModel.scope == key)
                         .execution_options(populate_existing=True).with_for_update()).scalar_one()
        today = today_ist()
        models = _current(row.state, today)
        for name, update in batch.updates.items():
            model = models[name]
            if update.version != model["version"] or model["published"] == today.isoformat():
                raise HTTPException(409, "Refresh the farm model")
            if profile.id in model["members"]:
                continue  # idempotent after a lost acknowledgement
            model["started"] = model["started"] or today.isoformat()
            model["members"] = [*model["members"], profile.id]
            model["total"] = [a + b for a, b in zip(model["total"], update.delta)]
            n = len(model["members"])
            if n == MIN_FARMS:
                # Equal farm weight. Do not let one farm dominate by reporting
                # a very high local example count.
                weights = [max(-WEIGHT_LIMIT, min(WEIGHT_LIMIT, w + total / n))
                           for w, total in zip(model["weights"], model["total"])]
                model.update(version=model["version"] + 1, weights=weights,
                             published=today.isoformat(), members=[], started=None, total=[0.0] * 3)
        row.state = models
        result = _public(profile, pool, models, today)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
