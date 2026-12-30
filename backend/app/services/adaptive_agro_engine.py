"""Online scalar RLS for plot yield and district market price, kept in separate units."""
from datetime import date, datetime, timedelta, timezone
import json
from hashlib import sha256
import math
from statistics import median

from sqlalchemy import func, text
from app.intelligence.processing.evidence import market_evidence, today_ist
from app.models.economics import MarketPriceTrend
from app.models.learning import LearningObservation, OnlineModel
from app.models.profit import FarmerCropOutcome


class AdaptiveAgroEngine:
    """Each scope fits a local level (x=1). No invented labels or initial error."""
    def __init__(self, state=None):
        self.state = dict(state or {"n": 0, "weight": None, "covariance": [[1.0]],
                                    "error_sum": 0.0, "errors": 0, "mae": None, "observations": [], "status": "prior_only"})

    def update(self, actual):
        if not math.isfinite(actual) or actual < 0:
            raise ValueError("Invalid outcome")
        state = self.state
        before = state["weight"]
        p = state["covariance"][0][0]
        # Diffuse first observation. Subsequent gains are 1/(n+1).
        gain = 1.0 if not state["n"] else p / (1.0 + p)
        if before is not None:
            state["error_sum"] += abs(actual - before)
            state["errors"] += 1
            state["mae"] = state["error_sum"] / state["errors"]
        state.update(weight=actual if before is None else before + gain * (actual - before),
                     covariance=[[1.0 if before is None else (1.0 - gain) * p]],
                     n=state["n"] + 1, status="learning", last_update=datetime.now(timezone.utc).isoformat())
        return before


def observe(db, scope, event_id, actual, payload):
    # Lock even on the first update, when SELECT FOR UPDATE has no row to lock.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k,0))"), {"k": scope})
    existing = db.get(LearningObservation, event_id)
    if existing:
        if existing.scope != scope or existing.payload != payload:
            raise ValueError("Observation ID was already used for another outcome")
        return False
    row = db.get(OnlineModel, scope, populate_existing=True)
    engine = AdaptiveAgroEngine(row.state if row else None)
    before = engine.update(actual)
    if row is None:
        db.add(OnlineModel(scope=scope, state=engine.state))
    else:
        row.state = engine.state
    db.add(LearningObservation(event_id=event_id, scope=scope, payload=payload, prediction_before=before))
    db.flush()
    return True


def harvest_scope(profile_id, plot_id, crop_id):
    return f"harvest:{profile_id}:{plot_id}:{crop_id}"


def _harvest_rows(db, profile_id, plot_id):
    """Use the recorded area at harvest, never the plot's current acreage."""
    result = {}
    rows = db.query(FarmerCropOutcome.actuals_json, FarmerCropOutcome.validation_status).filter_by(
        farmer_profile_id=profile_id, plot_id=plot_id)
    for raw, status in rows:
        try:
            record = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(record, dict):
            continue
        event = record.get("observation_id")
        if not isinstance(event, str) or not event:
            continue
        # Duplicate records and rejected harvests cannot substantiate a yield.
        result[event] = (record if event not in result and status in {"SUBMITTED", "VALIDATED"}
                         else None)
    return result


def chronological_yields(events, actuals, today):
    """Replay completed harvests in farm time, including late offline uploads.

    Each error compares a held-back harvest to the mean of strictly earlier
    harvests. These are retrospective diagnostics on self-reported records.
    """
    history = []
    for event in events:
        if not isinstance(event, dict) or event.get("confirmed") is not True:
            return None
        try:
            day = date.fromisoformat(event["harvestDate"])
            if day > today:
                return None
            if (today - day).days > 1826:
                continue
            record = actuals.get(event["observationId"])
            if not record or record["harvest_date"] != day.isoformat():
                return None
            acres, kg = float(record["acreage"]), float(record["yield_kg"])
            if (not math.isfinite(acres) or acres <= 0 or not math.isfinite(kg)
                    or kg < 0 or kg != event["yieldKg"]):
                return None
            rate = kg / acres
            if rate > 150000 * 0.40468564224:
                return None
            history.append((day, rate))
        except (KeyError, ValueError, TypeError, OverflowError):
            return None
    history.sort()
    if (len(history) < 3 or (today - history[-1][0]).days > 730
            or any((b[0] - a[0]).days < 60 for a, b in zip(history, history[1:]))):
        return None
    engine = AdaptiveAgroEngine()
    for _, rate in history:
        engine.update(rate)
    return engine.state, history[-1][0]


def plot_yield_evidence(db, profile_id, plot_id, crop_ids):
    """Return only recent, repeat observations from this confirmed plot."""
    scopes = {harvest_scope(profile_id, plot_id, crop): crop for crop in crop_ids}
    if not scopes:
        return {}
    today = today_ist()
    evidence = {}
    actuals = None
    for model in db.query(OnlineModel).filter(OnlineModel.scope.in_(scopes)):
        state = model.state
        n = state.get("n", 0)
        if n < 3:
            continue
        events = [p for (p,) in db.query(LearningObservation.payload).filter_by(scope=model.scope)]
        if len(events) != n or not all(isinstance(p, dict) for p in events):
            continue
        diagnostics = {}
        if any("observationId" in event for event in events):
            if actuals is None:
                actuals = _harvest_rows(db, profile_id, plot_id)
            replay = chronological_yields(events, actuals, today)
            if not replay:
                continue
            state, latest = replay
            diagnostics = {"walk_forward_mae_kg_acre": round(state["mae"], 2),
                           "walk_forward_checks": state["errors"]}
        else:
            # Legacy aggregates can lack linked per-harvest acreage. Preserve
            # their original consistency gate without claiming replay results.
            try:
                dates = sorted(date.fromisoformat(p["harvestDate"]) for p in events if p.get("confirmed"))
            except (KeyError, ValueError, TypeError):
                continue
            if (len(dates) != n or dates[-1] > today or (today - dates[-1]).days > 730
                    or (today - dates[0]).days > 1826
                    or any((b - a).days < 60 for a, b in zip(dates, dates[1:]))):
                continue
            latest = dates[-1]
        mean, error = state.get("weight"), state.get("mae")
        if (not mean or error is None or not math.isfinite(mean)
                or not 0 <= error <= mean * 0.30):
            continue
        tonnes = mean / 1000 / 0.40468564224
        if 0 < tonnes <= 150:
            evidence[scopes[model.scope]] = {
                "yield_t_ha": round(tonnes, 3), "harvests": state["n"],
                "latest": latest.isoformat(), "source": "FARMER_CONFIRMED", **diagnostics,
            }
    return evidence


def learn_live_prices(db, districts):
    """One robust district median per crop, unit and trading date, never archived fixtures."""
    lower_districts = [d.strip().lower() for d in districts if d and d.strip()]
    if not lower_districts:
        return 0
    rows = db.query(MarketPriceTrend).filter(
        *market_evidence(), func.lower(MarketPriceTrend.district).in_(lower_districts),
        MarketPriceTrend.source_id.like("data_gov_in:%"),
        MarketPriceTrend.official_source == "Agmarknet Live API (data.gov.in)",
        MarketPriceTrend.is_live.is_(True), MarketPriceTrend.data_quality == "LIVE",
        MarketPriceTrend.observation_date == today_ist(),
        MarketPriceTrend.fetched_at >= datetime.now(timezone.utc) - timedelta(hours=24),
    ).all()
    groups = {}
    for r in rows:
        scope = f"market:{r.state}:{r.district}:{r.commodity_name}:{r.price_unit}"
        groups.setdefault(scope, []).append(r)
    count = 0
    for scope, quotes in sorted(groups.items()):
        day = quotes[0].observation_date.isoformat()
        event_id = sha256(f"{scope}:{day}".encode()).hexdigest()
        if db.get(LearningObservation, event_id):
            continue
        value = median(float(r.modal_price) for r in quotes)
        count += observe(db, scope, event_id, value, {
            "day": day, "median": value, "market_price_ids": sorted(r.id for r in quotes)
        })
    db.commit()
    return count
