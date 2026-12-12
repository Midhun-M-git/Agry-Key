"""Tests for the live PPAC fuel price source parser."""

from app.intelligence.ingestion.ppac_fuel_source import (
    parse_ppac_pdf_text,
    parse_ppac_price_line,
)

SAMPLE_LINE = "10-Dec-26 1 02.12 1 11.21 1 07.77 1 13.51 10-Dec-26 9 5.20 97.83 9 9.55 99.82"


def test_parse_ppac_price_line_extracts_four_cities():
    records = parse_ppac_price_line(SAMPLE_LINE)
    assert len(records) == 4
    by_city = {r["city"]: r for r in records}
    assert by_city["Delhi"]["petrol_rate_per_liter"] == 102.12
    assert by_city["Delhi"]["diesel_rate_per_liter"] == 95.20
    assert by_city["Mumbai"]["petrol_rate_per_liter"] == 111.21
    assert by_city["Mumbai"]["diesel_rate_per_liter"] == 97.83
    assert by_city["Chennai"]["petrol_rate_per_liter"] == 107.77
    assert by_city["Kolkata"]["petrol_rate_per_liter"] == 113.51
    assert all(r["effective_date"] == "2026-12-10" for r in records)
    assert by_city["Chennai"]["state"] == "Tamil Nadu"
    assert by_city["Mumbai"]["state"] == "Maharashtra"


def test_parse_ppac_price_line_rejects_headers_and_junk():
    assert parse_ppac_price_line("Retail Selling Price of Petrol") == []
    assert parse_ppac_price_line("Petroleum Planning & Analysis Cell") == []
    assert parse_ppac_price_line("") == []
    # single date only -> not a data row
    assert parse_ppac_price_line("10-Dec-26 1 02.12 1 11.21") == []


def test_parse_ppac_pdf_text_dedupes_and_skips_bad_lines():
    text = (
        "Retail Selling Price of Petrol Retail Selling Price of Diesel\n"
        + SAMPLE_LINE + "\n"
        + SAMPLE_LINE + "\n"  # duplicate line
        + "nonsense line\n"
    )
    records = parse_ppac_pdf_text(text)
    assert len(records) == 4
    assert {r["city"] for r in records} == {"Delhi", "Mumbai", "Chennai", "Kolkata"}
