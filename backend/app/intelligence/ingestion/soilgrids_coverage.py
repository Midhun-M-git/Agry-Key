"""Read the ISRIC SoilGrids mean raster at a point, in native provider units."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import logging
from math import floor

import httpx
from PIL import Image

_workers = ThreadPoolExecutor(max_workers=5, thread_name_prefix="soilgrids")
_crs = "http://www.opengis.net/def/crs/EPSG/0/4326"
_upper = {"phh2o": 140, "clay": 1000, "sand": 1000, "soc": 10000, "nitrogen": 100000}
_properties = ("phh2o", "soc", "nitrogen", "clay", "sand")


def sample_pixel(payload, lat, lon):
    with Image.open(BytesIO(payload), formats=["TIFF"]) as image:
        if image.width > 64 or image.height > 64 or len(image.getbands()) != 1:
            return None
        dx, dy, _ = image.tag_v2[33550]
        i, j, _, west, north, _ = image.tag_v2[33922]
        if dx <= 0 or dy <= 0:
            return None
        x, y = floor(i + (lon - west) / dx), floor(j + (north - lat) / dy)
        if not (0 <= x < image.width and 0 <= y < image.height):
            return None
        value = image.getpixel((x, y))
        # Zero also marks empty pixels on reprojected coverage boundaries.
        if value <= 0 or value == float(image.tag_v2.get(42113, "nan")):
            return None
        return value


def _read(client, name, lat, lon, depth):
    url = (
        f"https://maps.isric.org/mapserv?map=/map/{name}.map&SERVICE=WCS&VERSION=2.0.1"
        f"&REQUEST=GetCoverage&COVERAGEID={name}_{depth}_mean&FORMAT=image/tiff"
        f"&SUBSETTINGCRS={_crs}&SUBSET=Lat({lat-.003:.6f},{lat+.003:.6f})"
        f"&SUBSET=Long({lon-.003:.6f},{lon+.003:.6f})&OUTPUTCRS={_crs}"
    )
    try:
        with client.stream("GET", url) as response:
            response.raise_for_status()
            payload = bytearray()
            for chunk in response.iter_bytes():
                payload.extend(chunk)
                if len(payload) > 262144:
                    return None
        value = sample_pixel(payload, lat, lon)
        return value if value is not None and value <= _upper[name] else None
    except (httpx.HTTPError, OSError, KeyError, ValueError, TypeError, Image.DecompressionBombError):
        logging.getLogger(__name__).warning("No usable SoilGrids coverage for %s", name)
        return None


def _query_point(client, lat, lon, depth):
    response = client.get(
        "https://rest.isric.org/soilgrids/v2.0/properties/query",
        params={"lat": lat, "lon": lon, "depth": depth, "property": list(_properties), "value": "mean"},
    )
    response.raise_for_status()
    point = response.json()
    x, y = point["geometry"]["coordinates"][:2]
    if not (abs(x - lon) < 0.0001 and abs(y - lat) < 0.0001):
        return {}
    values = {}
    for layer in point["properties"]["layers"]:
        name = layer["name"]
        if name not in _properties:
            continue
        for item in layer["depths"]:
            value = item["values"].get("mean")
            if (item.get("label") == depth and type(value) in (float, int)
                    and 0 <= value <= _upper[name] and (name != "phh2o" or value > 0)):
                values[name] = value
    return values


def fetch_coverage(lat, lon, depth, timeout):
    if depth not in {"0-5cm", "5-15cm", "15-30cm", "30-60cm", "60-100cm", "100-200cm"}:
        return None
    with httpx.Client(timeout=min(timeout, 12.0)) as client:
        try:
            values = _query_point(client, lat, lon, depth)
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError):
            values = {}
        pending = {name: _workers.submit(_read, client, name, lat, lon, depth)
                   for name in _properties if name not in values}
        for name, task in pending.items():
            value = task.result()
            if value is not None:
                values[name] = value
    layers = [{"name": name, "depths": [{"values": {"mean": value}}]}
              for name, value in values.items()]
    return {"properties": {"layers": layers}} if layers else None
