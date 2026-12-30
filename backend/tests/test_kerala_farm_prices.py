import asyncio
import html
import json
from datetime import date

from app.routers.market import farm_references
from app.services import kerala_farm_prices as des

TODAY = date(2026, 12, 30)


def row(**fields):
    return dict({
        "date": "2026-10-01", "dim_1_name": "Palakkad", "dim_2_name": "Alathur",
        "dim_3_name": "Paddy Local High Yielding (Quintal)", "data_detail_id": 69,
        "measure_1": 3012, "measure_1_unit": "Rs.", "approved": 1,
    }, **fields)


def page(*rows, pages=1):
    props = {
        "detail": {"id": 69}, "oldSortBy": "date", "oldSortOrder": "desc",
        "dataTable": {"current_page": 1, "last_page": pages, "data": rows},
    }
    return '<div data-page="' + html.escape(json.dumps({"props": props})) + '"></div>'


def test_monthly_farm_references_keep_district_item_month_and_units():
    chart = page(row(), row(), row(dim_2_name="Palakkad", measure_1=3030),
                 row(dim_1_name="Thrissur", dim_2_name="Chalakkudy", measure_1=3000),
                 row(date="2026-09-01", measure_1=2910))
    records = des.parse_months(chart, "paddy", TODAY)
    assert records[0] == {"district": "Palakkad", "month": "2026-10",
                          "taluk_inr_per_quintal": {"Alathur": 3012, "Palakkad": 3030}}
    assert records[1]["district"] == "Thrissur"
    assert des.parse_months(chart, "groundnut", TODAY) == []
    assert des.parse_months(page(row(), row(measure_1=3015)), "paddy", TODAY) == []
    assert des.parse_months(page(row(), pages=2), "paddy", TODAY) == []


def test_reject_bad_units_straw_unpublished_wrong_dates_and_outliers():
    chart = page(row(measure_1=190), row(measure_1=float("nan")), row(approved=0),
                 row(date="2026-12-01"), row(date="2027-02-01"), row(date="2025-11-01"),
                 row(dim_3_name="Paddy Straw 40 Kilogram Bundle (1 Bundle)"),
                 row(dim_3_name="Rice (Quintal)"), row(deleted_at="2026-12-01"),
                 row(measure_1_unit="kg"), row(dim_2_name=None), row(data_detail_id=5))
    assert des.parse_months(chart, "paddy", TODAY) == []
    assert des.parse_months("unavailable", "paddy", TODAY) == []


def test_archival_groundnut_has_no_daily_price_fields(monkeypatch):
    data = des.parse_months(page(row(
        dim_3_name="Groundnut With Husk (Quintal)", dim_2_name="Chittur",
        measure_1=5800, date="2025-12-01")), "groundnut", TODAY)

    async def from_cache(*args):
        return data

    monkeypatch.setattr(des, "cached", from_cache)
    result = asyncio.run(farm_references("groundnut"))
    assert result["kind"] == "farm_wholesale_monthly"
    assert result["is_live"] is False
    assert result["rows"][0]["taluk_inr_per_quintal"] == {"Chittur": 5800}
    assert "price" not in result and "modal_price" not in result["rows"][0]
