"""Read-only market references across India, independent of the training districts."""
import json
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.intelligence.constants import ValidationStatus
from app.intelligence.processing.evidence import market_evidence, today_ist
from app.intelligence.processing.normalizer import normalize_district_name, normalize_state_name
from app.intelligence.processing.validator import validate_market_record
from app.models.economics import DistrictMarketReport, MarketPriceTrend
from app.services.agmarknet_fetcher import agmarknet_fetcher


def _identity(row):
    return tuple((row.get(key) or "").strip().casefold() for key in (
        "mandi_name", "commodity_name", "variety", "grade", "price_unit",
    ))


def _quote(item, day):
    if (item.get("is_live") is not True or item.get("validation_status", "VALID") != "VALID"
            or item.get("official_source") != "Agmarknet Live API (data.gov.in)"):
        return None
    result = validate_market_record(item, today=day)
    row = result.normalized
    if not row or result.status != ValidationStatus.VALID or row["state"] == "Unknown":
        return None
    if not 0 <= (day - row["observation_date"]).days <= 7:
        return None
    if row["fetched_at"] > datetime.now(timezone.utc):
        return None
    # Never retain a raw response, query credentials or personal data.
    compact = {field: row[field] for field in (
        "state", "district", "mandi_name", "commodity_name", "variety", "grade",
        "price_unit", "official_source", "is_live",
    )}
    compact.update({k: float(row[k]) for k in ("modal_price", "min_price", "max_price")})
    compact["observation_date"] = row["observation_date"].isoformat()
    compact["fetched_at"] = row["fetched_at"].isoformat()
    return compact


def refresh_reports(db: Session, source=agmarknet_fetcher, *, delay=0.4, max_pages=100):
    """Read the entire published snapshot before opening a write transaction."""
    offset = rejected = 0
    day = today_ist()
    groups = defaultdict(list)
    previous = set()
    for _ in range(max_pages):
        if offset:
            time.sleep(delay)
        page = source.fetch_page(offset=offset, limit=500)
        if page["status"] != "ok":
            raise RuntimeError("Daily source unavailable. Previous reports retained.")
        records = page["records"]
        total = page.get("total")
        if not records or (total is not None and not page["has_more"] and offset + len(records) < total):
            raise RuntimeError("Incomplete daily source page. Previous reports retained.")
        fingerprint = tuple((item.get("state"), item.get("district"), _identity(item),
                             str(item.get("observation_date")), str(item.get("modal_price"))) for item in records)
        if fingerprint in previous:
            raise RuntimeError("Repeated daily source page. Previous reports retained.")
        previous.add(fingerprint)
        for item in records:
            try:
                row = _quote(item, day)
            except (ValueError, TypeError, ArithmeticError, AttributeError):
                row = None
            if row:
                groups[row["state"], row["district"]].append(row)
            else:
                rejected += 1
        offset += len(records)
        if not page["has_more"]:
            break
    else:
        raise RuntimeError("Daily source exceeded page budget. Previous reports retained.")
    if not groups or today_ist() != day:
        raise RuntimeError("Empty or cross-day report. Retry with a fresh snapshot.")

    cutoff = day - timedelta(days=7)
    checked = datetime.now(timezone.utc)
    existing = {(report.state, report.district): report for report in db.query(DistrictMarketReport)}
    for pair, report in existing.items():
        if pair not in groups and report.latest < cutoff:
            db.delete(report)
    for (state, district), batch in groups.items():
        report = existing.get((state, district))
        if report is None:
            report = DistrictMarketReport(state=state, district=district)
            db.add(report)
        else:
            batch.extend(json.loads(report.rows_json))
        ordered = sorted(batch, key=lambda r: (r["observation_date"], r["fetched_at"]), reverse=True)
        unique = {}
        for row in ordered:
            if row["observation_date"] >= cutoff.isoformat():
                unique.setdefault(_identity(row), row)
        rows = list(unique.values())
        latest = rows[0]["observation_date"]
        recent = [r for r in rows if r["observation_date"] == latest]
        report.latest = datetime.fromisoformat(latest).date()
        report.checked_at = checked
        report.quotes = len(recent)
        report.markets = len({r["mandi_name"].casefold() for r in recent})
        report.commodities = len({r["commodity_name"].casefold() for r in recent})
        report.rows_json = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    db.commit()
    return {"fetched": offset, "excluded": rejected, "districts_updated": len(groups),
            "states_and_uts_updated": len({state for state, district in groups}), "pages": len(previous)}


def report_records(db, district, state, crop, today):
    model = DistrictMarketReport
    query = db.query(model).filter(model.district == normalize_district_name(district),
                                   model.latest >= today - timedelta(days=7))
    if state:
        query = query.filter(model.state == normalize_state_name(state))
    needle = (crop or "").strip().casefold()
    return [row for report in query for row in json.loads(report.rows_json)
            if needle in row["commodity_name"].casefold()
            and row["observation_date"] >= (today - timedelta(days=7)).isoformat()]


def has_recent_report(rows, today):
    """Avoid a second upstream request within the district cache's ten-minute window."""
    now = datetime.now(timezone.utc)
    for row in rows:
        if row.get("observation_date") != today.isoformat():
            continue
        try:
            fetched = datetime.fromisoformat(row["fetched_at"])
            if timedelta(0) <= now - fetched < timedelta(minutes=10):
                return True
        except (KeyError, TypeError, ValueError):
            continue
    return False


def coverage(db):
    model = DistrictMarketReport
    today = today_ist()
    reports = db.query(model.state, model.district, model.latest, model.markets,
                       model.commodities, model.quotes, model.checked_at).filter(
        model.latest.between(today - timedelta(days=7), today)
    ).order_by(model.state, model.district).all()
    # Existing district imports can predate the first national sync or fill
    # gaps before trading starts. Count unique quotes on the last published
    # day, without double-counting the same district from both import paths.
    by_place = {(r.state, r.district): r for r in reports}
    m = MarketPriceTrend
    grouped = db.query(
        m.state, m.district, m.observation_date.label("latest"),
        func.lower(m.mandi_name).label("market"), func.lower(m.commodity_name).label("crop"),
        func.max(m.fetched_at).label("checked"),
    ).filter(
        *market_evidence(), m.observation_date >= today - timedelta(days=7),
        m.official_source == "Agmarknet Live API (data.gov.in)",
        func.length(func.trim(m.state)) > 0, func.length(func.trim(m.district)) > 0,
    ).group_by(
        m.state, m.district, m.observation_date, func.lower(m.mandi_name),
        func.lower(m.commodity_name), func.lower(func.trim(func.coalesce(m.grade, ""))),
        func.lower(func.trim(func.coalesce(m.variety, ""))), func.lower(m.price_unit),
    ).subquery().c
    history = db.query(
        grouped.state, grouped.district, grouped.latest,
        func.count(func.distinct(grouped.market)).label("markets"),
        func.count(func.distinct(grouped.crop)).label("commodities"),
        func.count().label("quotes"), func.max(grouped.checked).label("checked_at"),
    ).group_by(grouped.state, grouped.district, grouped.latest)
    for row in history:
        place = row.state, row.district
        if place not in by_place or row.latest > by_place[place].latest:
            by_place[place] = row
    reports = [by_place[key] for key in sorted(by_place)]
    current = [r for r in reports if r.latest == today]
    return {
        "as_of": today, "source": "AGMARKNET via data.gov.in", "reporting_today": len(current),
        "quotes_today": sum(r.quotes for r in current), "districts": [
            {"state": r.state, "district": r.district, "latest": r.latest, "markets": r.markets,
             "commodities": r.commodities, "quotes": r.quotes, "checked_at": r.checked_at}
            for r in reports
        ],
    }
