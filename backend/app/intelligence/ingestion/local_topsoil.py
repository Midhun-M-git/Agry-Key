"""Native ISRIC SoilGrids 2.0 surface means, Kerala envelope only (CC BY 4.0)."""
from functools import lru_cache
import gzip
import json
from math import cos, floor, radians
from pathlib import Path
from struct import unpack_from
import zlib

_ROOT = Path(__file__).resolve().parents[2] / "data/kerala_topsoil"


@lru_cache(maxsize=1)
def _index():
    return json.loads((_ROOT / "index.json").read_text())


@lru_cache(maxsize=6)
def _tile(name):
    return gzip.decompress((_ROOT / name).read_bytes())


def surface_means(lat, lon):
    if not (8.1 <= lat <= 12.85 and 74.8 <= lon <= 77.5):
        return {}
    # Interrupted Goode Homolosine, northern low-latitude eastern lobe
    # (central meridian 30 E). Same projection as PROJ +proj=igh here.
    x = 6378137 * radians(30 + (lon - 30) * cos(radians(lat)))
    y = 6378137 * radians(lat)
    values = {}
    try:
        for layer, west, north, width, height, name in _index():
            col, row = floor((x - west) / 250), floor((north - y) / 250)
            if not (0 <= col < width and 0 <= row < height):
                continue
            data = _tile(name)
            if len(data) != width * height * 2:
                continue
            value = unpack_from("<h", data, 2 * (row * width + col))[0]
            if (1 if layer == "phh2o" else 0) <= value <= {"phh2o": 140, "soc": 10000, "clay": 1000, "sand": 1000, "nitrogen": 100000}[layer]:
                values[layer] = value
    except (OSError, EOFError, ValueError, zlib.error):
        return {}
    return values
