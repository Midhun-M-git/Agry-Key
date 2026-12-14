"""Read dated retail quotes from BankBazaar's regional fuel history tables."""
import asyncio
from datetime import datetime, timedelta, timezone
from html import unescape
import re
from time import monotonic

import httpx

_cache = {}


def _quote(page, fuel, slug):
    title = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
    if not title or slug.replace("-", " ") not in title[1].lower() or fuel not in title[1].lower():
        return {}
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    quotes = {}
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", page, re.I | re.S):
        line = " ".join(unescape(re.sub("<[^>]+>", " ", row)).split())
        match = re.match(r"(\d{1,2}) ([a-z]{3})[a-z]* (\d{4}) (?:\u20b9|Rs\.?)\s*(\d{2,3}\.\d{1,2})\b", line, re.I)
        if match:
            try:
                date = datetime.strptime(" ".join(match.groups()[:3]), "%d %b %Y").date()
            except ValueError:
                continue
            price = float(match[4])
            if 0 <= (today-date).days <= 7 and 50 < price < 200:
                quotes[date.isoformat()] = price
    return quotes


async def regional_rates(district, state):
    async with httpx.AsyncClient(timeout=4) as client:
        for region, level in ((district, "DISTRICT"), (state, "STATE")):
            slug = re.sub("[^a-z]+", "-", region.lower()).strip("-")
            if not slug:
                continue
            if slug in _cache and _cache[slug][0] > monotonic():
                return {**_cache[slug][1], "geographic_resolution": level}

            async def history(fuel):
                try:
                    response = await client.get(f"https://www.bankbazaar.com/fuel/{fuel}-price-{slug}.html")
                    response.raise_for_status()
                    return _quote(response.text, fuel, slug)
                except httpx.HTTPError:
                    return {}

            petrol, diesel = await asyncio.gather(history("petrol"), history("diesel"))
            for day in sorted(petrol.keys() & diesel.keys(), reverse=True):
                if diesel[day] >= petrol[day]:
                    continue
                data = dict(petrol_rate_per_liter=petrol[day], diesel_rate_per_liter=diesel[day], source="BankBazaar", official=False, effective_date=day, status="AVAILABLE")
                if len(_cache) >= 512:
                    _cache.pop(next(iter(_cache)))
                _cache[slug] = monotonic()+900, data
                return {**data, "geographic_resolution": level}
    return {"status": "UNAVAILABLE"}
