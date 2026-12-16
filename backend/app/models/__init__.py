"""Centralized Model Registry."""

from app.models.user import User, FarmerProfile, OTPRecord
from app.models.farm import AgriculturalPlot, LivestockUnit, PoultryUnit, AquacultureUnit
from app.models.climate import HistoricalClimateData, SuggestionAuditLog, WeatherObservation
from app.models.economics import (
    FertilizerPriceIndex,
    FuelPriceIndex,
    FeedPriceIndex,
    LabourRateIndex,
    ElectricityTariffIndex,
    TransportCostIndex,
    MarketPriceTrend,
    MarketPriceRawRecord,
    CultivationCostRecord,
    CropSuitability,
    CropCost,
    DistrictCropProduction,
)
from app.models.ingestion import IngestionCheckpoint, IngestionRun, DataQualityReport
from app.models.forecasting import ForecastModelVersion, PriceForecastHistory
from app.models.soil import DistrictSoilSurvey, FarmerSoilHealthCard, SoilSpatialEstimate
from app.models.blockchain import (
    OfficialFertilizerMRP,
    VerifiedProduceStock,
    BlockchainLedgerBlock,
)
from app.models.activity import (
    CropRecord,
    LivestockRecord,
    PoultryRecord,
    AquacultureRecord,
)
from app.models.service import VeterinaryService, GeoRegionLanguageMap
from app.models.geography import GeographicLocation
from app.models.marketplace import Product
from app.models.order import Order, OrderReview, OrderStatus
from app.models.scheme import Scheme
from app.models.notification import AlertType, Notification, NotificationSubscription
from app.models.community import Comment, Post, PostLike
from app.models.profit import (
    FarmerCropOutcome,
    ProfitPrediction,
    RegionalCropIntention,
)
from app.models.payment import Payment, PaymentStatus

__all__ = [

    "User",
    "FarmerProfile",
    "OTPRecord",
    "AgriculturalPlot",
    "LivestockUnit",
    "PoultryUnit",
    "AquacultureUnit",
    "HistoricalClimateData",
    "SuggestionAuditLog",
    "WeatherObservation",
    "FertilizerPriceIndex",
    "FuelPriceIndex",
    "FeedPriceIndex",
    "LabourRateIndex",
    "ElectricityTariffIndex",
    "TransportCostIndex",
    "MarketPriceTrend",
    "MarketPriceRawRecord",
    "CultivationCostRecord",
    "CropSuitability",
    "CropCost",
    "DistrictCropProduction",
    "IngestionCheckpoint",
    "IngestionRun",
    "DataQualityReport",
    "ForecastModelVersion",
    "PriceForecastHistory",
    "DistrictSoilSurvey",
    "FarmerSoilHealthCard",
    "SoilSpatialEstimate",
    "OfficialFertilizerMRP",
    "VerifiedProduceStock",
    "BlockchainLedgerBlock",
    "CropRecord",
    "LivestockRecord",
    "PoultryRecord",
    "AquacultureRecord",
    "VeterinaryService",
    "GeoRegionLanguageMap",
    "GeographicLocation",
    "Product",
    "Order",
    "OrderReview",
    "OrderStatus",
    "Scheme",
    "AlertType",
    "Notification",
    "NotificationSubscription",
    "Post",
    "Comment",
    "PostLike",
    "Payment",
    "PaymentStatus",
    "ProfitPrediction",
    "FarmerCropOutcome",
    "RegionalCropIntention",
]
from app.models.learning import OnlineModel, LearningObservation

