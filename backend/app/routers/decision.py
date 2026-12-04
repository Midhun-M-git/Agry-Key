"""Authenticated farm decision planning router."""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.user import FarmerProfile
from app.routers.onboarding import get_authorized_farmer_profile
from app.schemas.decision import DecisionPlanRequest, DecisionPlanResponse
from app.services.decision_orchestration_service import (
    _dedupe_preserve_order,
    apply_authoritative_farm_profile,
    decision_orchestration_service,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/decision", tags=["Decision Planning"])


@router.post("/plan", response_model=DecisionPlanResponse)
async def plan_farm_decisions_endpoint(
    request: DecisionPlanRequest,
    profile: FarmerProfile = Depends(get_authorized_farmer_profile),
    db: Session = Depends(get_db),
):
    """Generate a ranked crop evaluation and farm land allocation for the authenticated farmer."""
    try:
        effective_request, profile_notes, persisted_provenance = apply_authoritative_farm_profile(
            request,
            profile=profile,
            db=db,
        )
        response = decision_orchestration_service.plan_farm_decisions(
            effective_request,
            db=db,
            authorized_farmer_profile_id=profile.id,
            persisted_provenance=persisted_provenance,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(
            "Unhandled error during decision planning for farmer_profile_id=%s",
            profile.id,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected internal error occurred while generating the decision plan.",
        ) from exc

    if profile_notes:
        response = response.model_copy(
            update={"warnings": _dedupe_preserve_order(list(response.warnings) + profile_notes)}
        )
    return response
