"""Authenticated harvest submissions. Single and offline paths use the same transaction."""
from datetime import date
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.intelligence.processing.evidence import today_ist
from app.models.learning import OnlineModel
from app.models.profit import FarmerCropOutcome
from app.routers.onboarding import get_authorized_farmer_profile
from app.services.adaptive_agro_engine import AdaptiveAgroEngine, harvest_scope, observe
from app.services.agricultural_data_service import agricultural_data_service

router = APIRouter(prefix="/learning", tags=["Learning"])


class Harvest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    observationId: UUID
    plotId: int = Field(gt=0)
    cropId: str = Field(min_length=1, max_length=100)
    harvestDate: date
    yieldKg: float = Field(ge=0)
    confirmed: bool


class Batch(BaseModel):
    outcomes: Annotated[list[Harvest], Field(min_length=1, max_length=50)]


def _save(db, profile, records):
    accepted, duplicate = [], []
    plots = {p.id: p for p in profile.plots if p.farmer_confirmed and p.acreage and p.acreage > 0}
    try:
        for item in sorted(records, key=lambda r: (r.plotId, r.cropId, r.observationId)):
            plot = plots.get(item.plotId)
            if not plot:
                raise HTTPException(404, "Confirmed plot not found")
            crop = agricultural_data_service.get_crop_profile(item.cropId)
            if not crop or not item.confirmed or item.harvestDate > today_ist():
                raise HTTPException(422, "Confirm the crop and actual harvest date")
            scope = harvest_scope(profile.id, plot.id, crop.crop_id)
            event = f"harvest:{profile.id}:{item.observationId}"
            payload = item.model_dump(mode="json")
            kg_acre = float(Decimal(str(item.yieldKg)) / Decimal(str(plot.acreage)))
            if not observe(db, scope, event, kg_acre, payload):
                duplicate.append(str(item.observationId))
                continue
            import json
            db.add(FarmerCropOutcome(
                farmer_profile_id=profile.id, plot_id=plot.id, crop_name=crop.crop_name,
                actuals_json=json.dumps({"yield_kg": item.yieldKg, "acreage": float(plot.acreage),
                                         "harvest_date": str(item.harvestDate), "observation_id": str(item.observationId)}),
                validation_status="SUBMITTED",
            ))
            accepted.append(str(item.observationId))
        db.commit()
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(409, "Observation conflict. Check the harvest before retrying.") from exc
    except Exception:
        db.rollback()
        raise
    return {"accepted": accepted, "duplicates": duplicate}


@router.post("/record-outcome")
def record_outcome(item: Harvest, profile=Depends(get_authorized_farmer_profile), db: Session = Depends(get_db)):
    return _save(db, profile, [item])


@router.post("/sync-outcomes")
def sync_outcomes(batch: Batch, profile=Depends(get_authorized_farmer_profile), db: Session = Depends(get_db)):
    return _save(db, profile, batch.outcomes)


@router.get("/status/{plot_id}")
def status(plot_id: int, profile=Depends(get_authorized_farmer_profile), db: Session = Depends(get_db)):
    if not any(p.id == plot_id for p in profile.plots):
        raise HTTPException(404, "Plot not found")
    return {"crops": [{
        "id": crop.crop_id, "name": crop.crop_name,
        "model": row.state if (row := db.get(OnlineModel, harvest_scope(profile.id, plot_id, crop.crop_id)))
        else AdaptiveAgroEngine().state,
    } for crop in agricultural_data_service.list_supported_crops()], "unit": "kg/acre"}
