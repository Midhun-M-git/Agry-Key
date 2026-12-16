from datetime import datetime
import math
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class BoundaryVertexInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)


class GpsAccuracyMetadataSchema(BaseModel):
    model_config = ConfigDict(extra="allow", allow_inf_nan=False)

    mean_accuracy_m: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    max_accuracy_m: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    min_accuracy_m: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    recorded_point_count: Optional[int] = Field(default=None, ge=0, le=100000)
    filtered_point_count: Optional[int] = Field(default=None, ge=0, le=100000)
    sampling_interval_seconds: Optional[float] = Field(default=None, ge=0.0, le=3600.0)
    min_distance_filter_m: Optional[float] = Field(default=None, ge=0.0, le=1000.0)
    notes: Optional[str] = Field(default=None, max_length=255)


class PlotInputSchema(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    plot_name: str = Field(default="Main Plot", min_length=1, max_length=50)
    acreage: Optional[float] = Field(default=None, gt=0.0, le=25000.0)
    soil_type: str = Field(..., min_length=1, max_length=50)  # Red, Black, Loamy, Alluvial
    water_source: str = Field(..., min_length=1, max_length=50)  # Borewell, Canal, Rainfed
    crops_currently_grown: List[str] = []
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    boundary_geojson: Optional[Dict[str, Any]] = None
    vertices: Optional[List[BoundaryVertexInput]] = Field(default=None, max_length=2000)
    measurement_method: Optional[str] = Field(default=None, max_length=32)
    measurement_source: Optional[str] = Field(default=None, max_length=64)
    measured_at: Optional[datetime] = None
    gps_accuracy_metadata: Optional[GpsAccuracyMetadataSchema] = None
    farmer_confirmed: bool = False
    crop_sowed: Optional[bool] = None
    current_crop: Optional[str] = Field(default=None, max_length=100)

    @field_validator("acreage")
    @classmethod
    def ensure_finite_positive_acreage(cls, value: Optional[float]) -> Optional[float]:
        if value is not None and (not math.isfinite(value) or value <= 0.0):
            raise ValueError("acreage must be a finite positive number.")
        return value

    @model_validator(mode="after")
    def validate_area_or_confirmed_boundary(self) -> "PlotInputSchema":
        has_boundary = self.boundary_geojson is not None or (
            self.vertices is not None and len(self.vertices) > 0
        )
        if self.acreage is None and not (has_boundary and self.farmer_confirmed):
            raise ValueError(
                "acreage is required unless a confirmed mapped boundary (boundary_geojson or vertices with farmer_confirmed=true) is provided."
            )
        return self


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
    area_sq_m: Optional[float] = None
    area_cents: Optional[float] = None
    perimeter_m: Optional[float] = None
    soil_type: Optional[str] = None
    water_source: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    boundary_geojson: Optional[Dict[str, Any]] = None
    measurement_method: Optional[str] = None
    measurement_source: Optional[str] = None
    measured_at: Optional[datetime] = None
    gps_accuracy_metadata: Optional[Dict[str, Any]] = None
    calculation_version: Optional[str] = None
    farmer_confirmed: bool = False
    farmer_confirmed_at: Optional[datetime] = None
    geo_id: Optional[str] = None
    official_survey_verified: bool = False
    crop_sowed: Optional[bool] = None
    current_crop: Optional[str] = None
    sowed_at: Optional[datetime] = None
    crops_currently_grown: List[str] = Field(default_factory=list)


class PlotBoundaryValidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    vertices: Optional[List[BoundaryVertexInput]] = Field(default=None, max_length=2000)
    boundary_geojson: Optional[Dict[str, Any]] = None
    measurement_method: str = Field(default="MANUAL_MAP", max_length=32)

    @model_validator(mode="after")
    def validate_single_geometry_source(self) -> "PlotBoundaryValidateRequest":
        if self.vertices is None and self.boundary_geojson is None:
            raise ValueError("Either 'vertices' or 'boundary_geojson' is required.")
        if self.vertices is not None and self.boundary_geojson is not None:
            raise ValueError("Provide either 'vertices' or 'boundary_geojson', not both.")
        return self


class PlotBoundaryValidateResponse(BaseModel):
    valid: bool = True
    area_sq_m: float
    area_acres: float
    area_cents: float
    area_ha: float
    perimeter_m: float
    centroid_lat: float
    centroid_lon: float
    vertex_count: int
    boundary_geojson: Dict[str, Any]
    calculation_version: str


class PlotBoundarySaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    plot_id: Optional[int] = Field(default=None, gt=0)
    plot_name: Optional[str] = Field(default=None, min_length=1, max_length=50)
    soil_type: Optional[str] = Field(default=None, min_length=1, max_length=50)
    water_source: Optional[str] = Field(default=None, min_length=1, max_length=50)
    vertices: Optional[List[BoundaryVertexInput]] = Field(default=None, max_length=2000)
    boundary_geojson: Optional[Dict[str, Any]] = None
    measurement_method: str = Field(default="MANUAL_MAP", max_length=32)
    measurement_source: Optional[str] = Field(default=None, max_length=64)
    measured_at: Optional[datetime] = None
    gps_accuracy_metadata: Optional[GpsAccuracyMetadataSchema] = None
    farmer_confirmed: bool = False
    crop_sowed: Optional[bool] = None
    current_crop: Optional[str] = Field(default=None, max_length=100)
    client_request_id: Optional[str] = Field(default=None, max_length=80)

    @model_validator(mode="after")
    def validate_geometry_input(self) -> "PlotBoundarySaveRequest":
        if self.vertices is None and self.boundary_geojson is None:
            raise ValueError("Either 'vertices' or 'boundary_geojson' is required.")
        if self.vertices is not None and self.boundary_geojson is not None:
            raise ValueError("Provide either 'vertices' or 'boundary_geojson', not both.")
        return self


class PlotBoundaryRecalculateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    persist: bool = True


class PlotCropStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    crop_sowed: bool
    current_crop: Optional[str] = Field(default=None, max_length=100)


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


class PlotAutoAnalyseRequest(BaseModel):
    centroid_lat: float
    centroid_lon: float
    area_acres: float
    district: str
    state: str


class DataGapItem(BaseModel):
    field: str
    reason: str


class PlotAutoAnalyseResponse(BaseModel):
    soil_source: Optional[str] = None
    soil_type: Optional[str] = None
    water_source: Optional[str] = None
    top_crops: List[str] = []
    weather_zone: Optional[str] = None
    annual_rainfall_mm: Optional[float] = None
    mean_annual_temperature_c: Optional[float] = None
    mean_winter_temperature_c: Optional[float] = None
    solar_radiation_mj_m2_day: Optional[float] = None
    elevation_m: Optional[float] = None
    climate_source: Optional[str] = None
    water_source_is_inferred: bool = False
    data_gaps: List[DataGapItem] = []

