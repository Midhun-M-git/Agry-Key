"""Build the Kerala envelope from ISRIC SoilGrids 2.0 (CC BY 4.0).
Run with Python, numpy, Pillow and requests. Preserve native grid, means,
source units and no-data. Output is for screening only, not soil tests.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree
import gzip
import io
import json

import numpy as np
from PIL import Image
import requests
from requests.adapters import HTTPAdapter

ROOT = "https://files.isric.org/soilgrids/latest/data/"
DEST = Path(__file__).resolve().parents[1] / "app/data/kerala_topsoil"
LAYERS = ("phh2o", "clay", "soc", "sand", "nitrogen")


def get(path):
    with requests.Session() as session:
        session.mount("https://", HTTPAdapter(max_retries=3))
        response = session.get(ROOT + path, timeout=60)
        response.raise_for_status()
        return response.content


def download(layer):
    xml = ElementTree.fromstring(get(f"{layer}/{layer}_0-5cm_mean.vrt"))
    x, dx, _, y, _, dy = map(float, xml.findtext("GeoTransform").split(","))
    assert dx == 250 and dy == -250 and "Interrupted_Goode" in xml.findtext("SRS")
    tiles = {}
    for src in xml.iter("ComplexSource"):
        rect = src.find("DstRect")
        left = x + dx * float(rect.get("xOff"))
        top = y + dy * float(rect.get("yOff"))
        if (left >= 8575000 or top <= 900000 or
                left + dx * float(rect.get("xSize")) <= 8190000 or
                top + dy * float(rect.get("ySize")) >= 1430000):
            continue
        tiles[(left, top)] = layer + "/" + src.findtext("SourceFilename").removeprefix("./")
    return tiles


def build(item):
    layer, key, path = item
    with Image.open(io.BytesIO(get(path))) as image:
        x, y = image.tag_v2[33922][3:5]
        assert image.tag_v2[33550][:2] == (250, 250)
        assert abs(x-key[0]) < 250 and abs(y-key[1]) < 250, (x, y, key)
        data = np.asarray(image).astype("<i2")
        data[data < 0] = -32768
    height, width = data.shape
    name = f"{layer}_{int(x)}_{int(y)}.bin.gz"
    (DEST / name).write_bytes(gzip.compress(data.tobytes(), compresslevel=6, mtime=0))
    print(name, width, height, flush=True)
    return [layer, x, y, width, height, name]


if __name__ == "__main__":
    DEST.mkdir(exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        sources = dict(zip(LAYERS, pool.map(download, LAYERS)))
        items = [(layer, k, v) for layer in LAYERS for k, v in sorted(sources[layer].items())]
        print(len(items), flush=True)
        rows = list(pool.map(build, items))
    (DEST / "index.json").write_text(json.dumps(rows, indent=2)+"\n")
