"""Find mapped marketplaces and road lengths. A mapped market is not a purchase offer."""
import math
import os
from time import monotonic

import httpx

_photon = os.getenv("PHOTON_BASE_URL", "https://photon.komoot.io").rstrip("/")
_osrm = os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org").rstrip("/")
_cache = {}


def _point(lat, lon):
    return math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180


def _markets(data):
    found = {}
    for feature in data.get("features", []):
        props = feature.get("properties", {})
        if props.get("osm_value") != "marketplace" or not props.get("name") or not props.get("osm_id"):
            continue
        if any(term in props["name"].casefold() for term in ("fish", "meat", "poultry", "മത്സ്യ", "മീൻ")):
            continue
        coords = feature.get("geometry", {}).get("coordinates", [])
        if len(coords) != 2 or not all(isinstance(n, (int, float)) for n in coords):
            continue
        lon, lat = coords
        if not _point(lat, lon):
            continue
        if any(m["name"].split(",")[0].casefold() == props["name"].casefold()
               and math.hypot(m["lat"] - lat, m["lon"] - lon) < 0.001 for m in found.values()):
            continue
        key = f"{props.get('osm_type')}{props['osm_id']}"
        town = props.get("city") or props.get("locality") or props.get("county")
        found[key] = dict(id=key, name=", ".join(filter(None, [props["name"], town])), lat=lat, lon=lon)
    return list(found.values())[:8]


def _routed_markets(markets, data):
    if data.get("code") != "Ok":
        return []
    matrix, snaps = data.get("distances", []), data.get("sources", [])
    routes = []
    for i, market in enumerate(markets, 1):
        try:
            outgoing, returning = matrix[0][i], matrix[i][0]
            # A distant road snap can be on the wrong side of a river.
            if max(snaps[0]["distance"], snaps[i]["distance"]) > 500:
                continue
            if not all(isinstance(k, (float, int)) and math.isfinite(k) and k > 0 for k in (outgoing, returning)):
                continue
            routes.append(dict(**market, outbound_km=outgoing / 1000, return_km=returning / 1000,
                               field_access_m=round(snaps[0]["distance"]), market_access_m=round(snaps[i]["distance"])))
        except (IndexError, KeyError, TypeError):
            continue
    return sorted(routes, key=lambda m: m["outbound_km"] + m["return_km"])


async def road_options(lat, lon, destination=None):
    if lat is None or lon is None or not _point(lat, lon):
        return {"status": "NO_PLOT", "routes": []}
    # Send only rounded coordinates, never farm IDs, contact details or plot boundaries.
    lat, lon = round(lat, 3), round(lon, 3)
    key = (lat, lon, destination)
    cached = _cache.get(key)
    if cached and cached[0] > monotonic():
        return cached[1]
    try:
        async with httpx.AsyncClient(timeout=6, headers={"User-Agent": "AgryKey/1.0 agricultural market routing"}) as client:
            if destination:
                dlat, dlon = destination
                markets = [dict(id=f"pin-{dlat}-{dlon}", name="Pin", lat=dlat, lon=dlon)]
            else:
                res = await client.get(f"{_photon}/reverse", params={
                    "lat": lat, "lon": lon, "osm_tag": "amenity:marketplace", "radius": 25, "limit": 8,
                })
                res.raise_for_status()
                markets = _markets(res.json())
            if not markets:
                return {"status": "NO_MARKETS", "routes": []}
            points = [f"{lon},{lat}"] + [f"{m['lon']:.5f},{m['lat']:.5f}" for m in markets]
            res = await client.get(f"{_osrm}/table/v1/driving/{';'.join(points)}", params={"annotations": "distance"})
            res.raise_for_status()
            routes = _routed_markets(markets, res.json())
    except (ValueError, AttributeError, TypeError, httpx.HTTPError):
        return {"status": "ROUTING_UNAVAILABLE", "routes": []}
    result = {"status": "AVAILABLE" if routes else "NO_ROUTE", "routes": routes,
              "source": "OpenStreetMap / Photon / OSRM", "mode": "driving"}
    if routes:
        if len(_cache) >= 256:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (monotonic() + 3600, result)
    return result
