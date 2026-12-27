from datetime import datetime, timezone

from app.intelligence.ingestion.local_topsoil import surface_means
from app.intelligence.ingestion import soil_ingestor as module


def test_native_cells_and_masks():
    # Independent PROJ +proj=igh and original GeoTIFF samples.
    assert surface_means(10.78, 76.60) == {"phh2o": 55, "clay": 274, "soc": 416, "sand": 488, "nitrogen": 314}
    assert surface_means(10.76, 76.62) == {"phh2o": 57, "clay": 292, "soc": 357, "sand": 446, "nitrogen": 366}
    assert not surface_means(10.78, 76.65)
    assert not surface_means(10.0, 75.0)
    assert not surface_means(28.6, 77.2)


def test_adapter_units_and_depth(monkeypatch):
    calls = []
    monkeypatch.setattr(module, "fetch_coverage", lambda *args: calls.append(args))
    adapter = module.SoilGridsAdapter()
    raw = adapter.fetch_point(10.78, 76.60)
    values = adapter.parse_record(raw, datetime.now(timezone.utc))
    assert (values["ph_level"], values["clay_percent"], values["organic_carbon_percent"]) == (5.5, 27.4, 4.16)
    assert calls == []
    adapter.fetch_point(10.78, 76.60, "5-15cm")
    adapter.fetch_point(10.78, 76.65)
    assert len(calls) == 2
