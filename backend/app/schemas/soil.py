"""Request and response schemas for soil health reports."""

from datetime import date, datetime, timezone
from app.intelligence.processing.evidence import IST, today_ist
from typing import Any, Dict, List, Optional
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


SoilStatus = Literal["LOW", "MEDIUM", "HIGH", "NOT_PROVIDED"]


def lab_issue_day(value):
    """Interpret report dates as Indian calendar days, including UTC DB values."""
    if isinstance(value, datetime):
        return value.astimezone(IST).date() if value.tzinfo else value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def is_current_lab_date(value):
    day = lab_issue_day(value)
    return day is not None and 0 <= (today_ist() - day).days <= 365


class SoilReportCreate(BaseModel):
    farmer_profile_id: int = Field(..., gt=0)
    plot_id: Optional[int] = Field(default=None, gt=0)
    shc_number: Optional[str] = Field(default=None, max_length=50)
    ph_level: float = Field(..., ge=0, le=14)
    organic_carbon_percent: Optional[float] = Field(default=None, ge=0, le=100)
    clay_percent: Optional[float] = Field(default=None, ge=0, le=100, strict=True)
    nitrogen_status: SoilStatus = "NOT_PROVIDED"
    phosphorus_status: SoilStatus = "NOT_PROVIDED"
    potassium_status: SoilStatus = "NOT_PROVIDED"
    testing_lab_name: str = Field(..., min_length=1, max_length=100)
    issue_date: Optional[datetime] = None

    @field_validator("ph_level", "organic_carbon_percent", mode="before")
    @classmethod
    def reject_boolean_measurement(cls, value):
        if isinstance(value, bool):
            raise ValueError("Provide a numeric soil measurement.")
        return value

    @model_validator(mode="after")
    def validate_lab_report(self):
        self.testing_lab_name = self.testing_lab_name.strip()
        if not self.testing_lab_name:
            raise ValueError("Provide the name of the testing laboratory.")
        if self.clay_percent is not None:
            if self.plot_id is None or not is_current_lab_date(self.issue_date):
                raise ValueError("Clay requires a plot and a report issued within the last 365 days.")
            # Store the report day consistently across SQLite and PostgreSQL.
            self.issue_date = datetime.combine(lab_issue_day(self.issue_date), datetime.min.time(), timezone.utc)
        return self


class SoilReportResponse(BaseModel):
    id: int
    farmer_profile_id: int
    plot_id: Optional[int]
    plot_name: Optional[str]
    shc_number: Optional[str]
    ph_level: float
    organic_carbon_percent: Optional[float]
    clay_percent: Optional[float] = None
    nitrogen_status: str
    phosphorus_status: str
    potassium_status: str
    testing_lab_name: str
    issue_date: Optional[datetime]


class SoilReportListResponse(BaseModel):
    farmer_profile_id: int
    reports: List[SoilReportResponse]
    regional_survey: Optional[Dict[str, Any]]


class SoilRecommendation(BaseModel):
    input_name: str
    purpose: str
    application_guidance: str


class SoilRecommendationsResponse(BaseModel):
    district: str
    soil_type: str
    regional_survey: Optional[Dict[str, Any]]
    recommendations: List[SoilRecommendation]


class SoilSurveyTalukData(BaseModel):
    taluk: str = Field(..., min_length=1)
    village_panchayath: Optional[str] = None
    predominant_soil_type: str = Field(..., min_length=1)
    ph_level: Optional[float] = Field(None, ge=0, le=14)
    organic_carbon_percent: Optional[float] = Field(None, ge=0)
    nitrogen_kg_ha: Optional[float] = Field(None, ge=0)
    phosphorus_kg_ha: Optional[float] = Field(None, ge=0)
    potassium_kg_ha: Optional[float] = Field(None, ge=0)
    water_table_depth_m: Optional[float] = Field(None, ge=0, allow_inf_nan=False)
    groundwater_station_id: Optional[str] = Field(None, min_length=1)
    groundwater_observed_on: Optional[date] = None
    groundwater_source: Optional[Literal["India-WRIS", "CGWB"]] = None

    @model_validator(mode="after")
    def validate_groundwater(self):
        if self.water_table_depth_m is not None:
            observed = self.groundwater_observed_on
            if not (self.groundwater_source and (self.groundwater_station_id or "").strip()
                    and observed and observed.month == 5 and observed <= date.today()):
                raise ValueError("Depth requires a dated May observation and India-WRIS or CGWB station ID")
        return self

    suitable_crops: List[str] = Field(default_factory=list)


class SoilSurveyUploadRequest(BaseModel):
    state: str = Field(..., min_length=1)
    district: str = Field(..., min_length=1)
    survey_authority: Optional[str] = None
    last_updated: Optional[str] = None
    panchayaths_and_taluks: List[SoilSurveyTalukData] = Field(..., min_length=1)
