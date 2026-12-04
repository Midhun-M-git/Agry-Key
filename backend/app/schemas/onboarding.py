from typing import List, Optional
from pydantic import BaseModel, Field


class PlotInputSchema(BaseModel):
    plot_name: str = "Main Plot"
    acreage: float
    soil_type: str  # Red, Black, Loamy, Alluvial
    water_source: str  # Borewell, Canal, Rainfed
    crops_currently_grown: List[str] = []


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
    livestock: List[LivestockInputSchema] = []
    poultry: List[PoultryInputSchema] = []
    aquaculture: List[AquacultureInputSchema] = []


class FarmOnboardingResponse(BaseModel):
    status: str = "success"
    farmer_profile_id: int
    configured_units: List[str]
    summary_message: str


from datetime import date
from typing import Dict, Optional, Union

from pydantic import ConfigDict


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
    issue_date: Optional[date] = None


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
    total_acreage: float
    total_area_ha: float
    default_soil_type: Optional[str] = None
    default_water_source: Optional[str] = None
    irrigation_available_inferred: Optional[bool] = None
    latest_soil_health_card: Optional[SavedSoilHealthSummary] = None
    unit_counts: Dict[str, int]

