# Kerala topsoil map extract

Source [ISRIC – World Soil Information, SoilGrids 2.0](https://isric.org/explore/soilgrids), [original files](https://files.isric.org/soilgrids/latest/data/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Extracted 27 December 2026. The maps are predictions with spatial uncertainty. The download date describes retrieval only.

The extract includes tiles intersecting the Kerala bounding box. Each layer uses the native 250 m Interrupted Goode Homolosine grid and the predicted mean for 0–5 cm. Changes include selecting tiles, normalizing negative missing values to -32768, and gzip compression of little-endian signed 16-bit samples in row order. The index records layer, west edge, north edge, width, height and filename. Each layer has its own tile boundaries.

Divide pH in water by 10, clay and sand by 10 for percent, and organic carbon by 100 for percent. Total nitrogen stays in cg/kg. Do not interpret it as available fertilizer nitrogen. Do not use the map to represent a laboratory result or infer access to irrigation.

Regenerate with `python scripts/build_kerala_topsoil.py` from the backend folder with numpy, requests and Pillow installed. Recheck reference samples against original files if the upstream version changes.
