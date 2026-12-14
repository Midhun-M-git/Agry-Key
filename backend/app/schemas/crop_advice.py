"""Response fields that distinguish observed prices from agronomic advice coverage."""

from typing import Optional

from pydantic import BaseModel, ConfigDict


class CropAdviceAvailability(BaseModel):
    model_config = ConfigDict(frozen=True)

    crop_id: str
    crop: str
    price_available: bool
    advice_available: bool
    advice_unavailable_reason: Optional[str] = None
