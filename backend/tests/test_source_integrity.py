from datetime import date

from app.routers.decision import district_intensity, state_cost_history
from app.intelligence.processing.validator import validate_cost_record
from app.core.regions import district_registry
from scripts.import_earas import prepare


def test_district_intensity_cannot_cross_state():
    row = district_intensity("Kerala", "Palakkad")
    assert row["value"] == 138.27 and row["applicable_season"] == "2023-24"
    assert row["data_quality"] == "HISTORICAL" and row["unit"] == "%"
    assert district_intensity("Tamil Nadu", "Palakkad") is None


def test_earas_palakkad_reconciliation():
    # DES dataset 28, actual Palakkad rows, edition dated 2025-08-18.
    data = b"""Agriculture Year,District,Crop,Area,Area Unit,Production,Production Unit,Productivity,Productivity Unit
2022-23,Palakkad,Paddy,73462,Hectare,234249,MT,3189,Kg/ Hectare
2023-24,Palakkad,Paddy,64412,Hectare,277596,MT,2831,Kg/ Hectare
"""
    records = prepare(data, date(2025, 8, 18))
    assert len(records) == 1
    assert records[0]["agricultural_year"] == "2022-23"
    assert records[0]["reported_yield_t_ha"] == 3.189


def test_state_cost_history_is_separate_and_dated():
    assert state_cost_history(None) is None
    assert state_cost_history("Tamil Nadu") is None
    data = state_cost_history("Kerala")
    assert (data["year"], data["unit"], data["data_quality"]) == ("2022-23", "INR/ha", "HISTORICAL")
    assert len(data["cost_a"]) == 18
    assert data["cost_a"]["paddy"]["winter"] == 78792
    assert data["cost_a"]["banana"] == {"annual": 243605}


def test_metric_series_preserve_identity_and_reject_counts():
    data = b"""Agriculture Year,District,Crop,Area,Area Unit,Production,Production Unit,Productivity,Productivity Unit
2022-23,Palakkad,Pappaya,100,Hectare,600,MT,6000,Kg/ Hectare
2022-23,Palakkad,Plantain,100,Hectare,700,MT,7000,Kg/ Hectare
2022-23,Palakkad,Mango,100,Hectare,700,Million Nuts,7000,Nuts/ Hectare
2022-23,Palakkad,Coconut,100,Hectare,700,Million Nuts,7000,Kg/ Hectare
"""
    rows = prepare(data, date(2025, 8, 18))
    assert [r["crop_name"] for r in rows] == ["Papaya", "Plantain"]
    assert ":Pappaya:" in rows[0]["source_record_id"]


def test_legacy_registry_depth_requires_station_evidence():
    survey = district_registry.get_soil_survey("Palakkad")
    for entry in survey["panchayaths_and_taluks"]:
        if entry.get("water_table_depth_m") is not None:
            assert entry["groundwater_station_id"]
            assert date.fromisoformat(entry["groundwater_observed_on"]).month == 5


def test_reversed_cost_period_rejected():
    result = validate_cost_record({"effective_from": "2027-03-31", "effective_to": "2026-10-01"})
    assert "effective_to precedes effective_from" in result.reasons
    assert result.normalized is None


def test_soilgrids_coverage_uses_georeferenced_pixel():
    from io import BytesIO
    from PIL import Image, TiffImagePlugin
    from app.intelligence.ingestion.soilgrids_coverage import sample_pixel

    # ISRIC SoilGrids v2.0 WCS phh2o_0-5cm_mean at 76.20 E, 10.78 N.
    raster = Image.new("I", (3, 3))
    raster.putdata([55, 54, 54, 55, 54, 54, 56, 0, 0])
    geo = TiffImagePlugin.ImageFileDirectory_v2()
    geo[33550] = (0.002, 0.002, 0.0)
    geo[33922] = (0.0, 0.0, 0.0, 76.197, 10.783, 0.0)
    payload = BytesIO()
    raster.save(payload, format="TIFF", tiffinfo=geo)
    assert sample_pixel(payload.getvalue(), 10.78, 76.20) == 54
    assert sample_pixel(payload.getvalue(), 10.78, 76.198) == 55
    assert sample_pixel(payload.getvalue(), 10.778, 76.20) is None
    assert sample_pixel(payload.getvalue(), 10.78, 76.204) is None
