from datetime import datetime
import math
from typing import Dict, List, Optional, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator


class PlotInputSchema(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    plot_name: str = Field(default="Main Plot", min_length=1, max_length=50)
    acreage: float = Field(..., gt=0.0, le=25000.0)
    soil_type: str = Field(..., min_length=1, max_length=50)  # Red, Black, Loamy, Alluvial
    water_source: str = Field(..., min_length=1, max_length=50)  # Borewell, Canal, Rainfed
    crops_currently_grown: List[str] = []

    @field_validator("acreage")
    @classmethod
    def ensure_finite_positive_acreage(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError("acreage must be a finite positive number.")
        return value


class LivestockInputSchema(BaseModel):
    animal_type: str  # Cow, Buffalo, Goat, Sheep
    breed: Optional[str] = None
    head_count: int
    purpose: str = "DAIRY"


class PoultryInputSchema(BaseModel):
    bird_type: str = "Hen"
    bird_count: int
    purpose: str = "EGGS"


class AquacultureInputSchema(BaseModel):
    pond_name: str = "Pond 1"
    pond_size_acres: float
    fish_species: str


class FarmOnboardingRequest(BaseModel):
    state: str
    district: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    plots: List[PlotInputSchema] = []
    livestock: Optional[List[LivestockInputSchema]] = None
    poultry: Optional[List[PoultryInputSchema]] = None
    aquaculture: Optional[List[AquacultureInputSchema]] = None


class FarmOnboardingResponse(BaseModel):
    status: str = "success"
    farmer_profile_id: int
    configured_units: List[str]
    summary_message: str


class SavedPlotResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    plot_name: str
    acreage: Optional[float] = None
    area_ha: Optional[float] = None
    soil_type: Optional[str] = None
    water_source: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class SavedSoilHealthSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    plot_id: Optional[int] = None
    shc_number: Optional[str] = None
    ph_level: Optional[float] = None
    organic_carbon_percent: Optional[float] = None
    nitrogen_status: Optional[str] = None
    phosphorus_status: Optional[str] = None
    potassium_status: Optional[str] = None
    testing_lab_name: Optional[str] = None
    issue_date: Optional[datetime] = None


class SavedLivestockUnitResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    animal_type: str
    breed: Optional[str] = None
    head_count: int
    purpose: str = "DAIRY"


class SavedPoultryUnitResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    bird_type: str
    bird_count: int
    purpose: str = "EGGS"


class SavedAquacultureUnitResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    pond_name: str
    pond_size_acres: float
    fish_species: str
    water_type: str = "FRESHWATER"


class SavedFarmProfileResponse(BaseModel):
    farmer_profile_id: int
    state: Optional[str] = None
    district: Optional[str] = None
    sub_district: Optional[str] = None
    village: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    voice_preference: Optional[Union[bool, str]] = None
    plots: List[SavedPlotResponse]
    livestock: List[SavedLivestockUnitResponse] = Field(default_factory=list)
    poultry: List[SavedPoultryUnitResponse] = Field(default_factory=list)
    aquaculture: List[SavedAquacultureUnitResponse] = Field(default_factory=list)
    total_acreage: Optional[float] = None
    total_area_ha: Optional[float] = None
    farm_area_complete: bool = True
    warnings: List[str] = Field(default_factory=list)
    default_soil_type: Optional[str] = None
    default_water_source: Optional[str] = None
    irrigation_available_inferred: Optional[bool] = None
    latest_soil_health_card: Optional[SavedSoilHealthSummary] = None
    unit_counts: Dict[str, int]

