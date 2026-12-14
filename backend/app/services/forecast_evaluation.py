"""Persist prequential forecast errors as new actuals arrive."""
from datetime import date, datetime, timezone, timedelta
from statistics import mean
from sqlalchemy import func

from app.models.economics import MarketPriceTrend
from app.models.forecasting import ForecastModelVersion, PriceForecastHistory
from app.intelligence.constants import ValidationStatus
from app.intelligence.processing.evidence import market_evidence, today_ist


def evaluate_matured(db):
    today=today_ist()
    forecasts=(db.query(PriceForecastHistory).filter(PriceForecastHistory.target_date<=today,
        PriceForecastHistory.actual_price.is_(None),PriceForecastHistory.status=="AVAILABLE").limit(500).all())
    completed=0
    for forecast in forecasts:
        model=db.get(ForecastModelVersion,forecast.model_version_id) if forecast.model_version_id else None
        if not model or not model.passed_validation_gate:continue
        query=db.query(MarketPriceTrend).filter(
            MarketPriceTrend.commodity_name==forecast.commodity_name,
            MarketPriceTrend.district==forecast.district,
            MarketPriceTrend.mandi_name==forecast.market_name if forecast.market_name!="ALL" else True,
            MarketPriceTrend.price_unit==forecast.price_unit,
            MarketPriceTrend.observation_date==forecast.target_date,
            *market_evidence(),MarketPriceTrend.is_live.is_(True),
            MarketPriceTrend.fetched_at>=datetime.now(timezone.utc)-timedelta(days=14),
        )
        rows=query.all()
        if not rows:continue
        actual=mean(float(r.modal_price) for r in rows)
        forecast.actual_price=actual
        forecast.status="EVALUATED"
        completed+=1
    db.commit()
    models=(db.query(ForecastModelVersion).filter(ForecastModelVersion.passed_validation_gate.is_(True),
         ForecastModelVersion.deployment_status.in_(["VALIDATED","PROMOTED"])).all())
    refreshed=0
    for model in models:
        evaluated=(db.query(PriceForecastHistory.expected_price,PriceForecastHistory.actual_price)
            .filter(PriceForecastHistory.model_version_id==model.id,PriceForecastHistory.status=="EVALUATED",
                    PriceForecastHistory.actual_price.isnot(None)).all())
        if evaluated:
            errors=[abs(float(a)-float(p)) for p,a in evaluated]
            model.matured_forecasts=len(errors)
            model.observed_mae=round(sum(errors)/len(errors),4)
            refreshed+=1
    db.commit()
    return {"new_actuals":completed,"models_updated":refreshed}
