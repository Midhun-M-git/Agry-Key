"""Monthly Kerala DES observations for comparison only. Never emit a mandi quote."""
import html
import json
import math
import re
from datetime import date

import httpx

from app.intelligence.processing.evidence import today_ist
from app.services.farm_telemetry import cached

SOURCE = "https://www.ecostat.kerala.gov.in/dataset/69"
# Exact item and broad unit sanity bounds (rupees per quintal). DES also
# publishes straw and has occasional apparent kg/quintal errors. Don't rescale those.
ITEMS = {
    "paddy": ("Paddy Local High Yielding", 1000, 10000),
    "groundnut": ("Groundnut With Husk", 1500, 30000),
}


def source_url(crop: str) -> str:
    return str(httpx.URL(SOURCE, params={
        "search": ITEMS[crop][0], "page": 1, "sort_by": "date", "sort_order": "desc",
    }))


def parse_months(page: str, crop: str, today: date) -> list[dict]:
    """Use only complete months, retaining the latest observed month per district."""
    match = re.search(r'data-page="([^"]+)"', page)
    if not match:
        return []
    props = json.loads(html.unescape(match[1]))["props"]
    if (props["detail"]["id"] != 69 or props["oldSortBy"] != "date"
            or props["oldSortOrder"] != "desc"):
        return []
    table = props["dataTable"]
    if table["current_page"] != 1:
        return []
    item, low, high = ITEMS[crop]
    rows = table["data"]
    # Do not compute a range for a month cut off by pagination.
    partial = rows[-1]["date"] if table["last_page"] > 1 and rows else None
    prices = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            day = date.fromisoformat(row["date"])
            price = row["measure_1"]
            district = row["dim_1_name"].strip()
            taluk = row["dim_2_name"].strip()
        except (ValueError, TypeError, AttributeError, KeyError):
            continue
        age = (today.year - day.year) * 12 + today.month - day.month
        if (row.get("data_detail_id") != 69 or row.get("approved") != 1
                or row.get("deleted_at") is not None or row.get("measure_1_unit") != "Rs."
                or row.get("dim_3_name") != f"{item} (Quintal)"
                or day.day != 1 or not 1 <= age <= 12 or row["date"] == partial
                or not district or not taluk or type(price) not in (int, float)
                or not math.isfinite(price) or not low <= price <= high):
            continue
        quotes = prices.setdefault((district, day), {})
        quotes.setdefault(taluk, set()).add(price)
    result = {}
    for (district, day), quotes in sorted(prices.items()):
        # Contradictory observations for one taluk are not independent prices.
        values = {name: min(v) for name, v in sorted(quotes.items()) if len(v) == 1}
        if values:
            result[district] = {
                "district": district, "month": day.strftime("%Y-%m"),
                "taluk_inr_per_quintal": values,
            }
    return list(result.values())


async def download(crop: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=7.5) as client:
        response = await client.get(source_url(crop))
        response.raise_for_status()
        return parse_months(response.text, crop, today_ist())


async def monthly_prices(crop: str) -> dict:
    rows = await cached(("des69", crop, today_ist().strftime("%Y-%m")), 43200,
                        lambda: download(crop))
    return {
        "source": source_url(crop), "state": "Kerala", "crop": crop,
        "item": ITEMS[crop][0], "kind": "farm_wholesale_monthly",
        "is_live": False, "rows": rows or [],
    }
