"""Regression tests for config-driven ingestion dataset resolution and wiring.

Covers the DATA_DIR auto-discovery contract used to populate recommendation
evidence (market history, production, cultivation cost exports) without
hardcoding paths per environment.
"""

from types import SimpleNamespace

from app.core.config import Settings
from app.intelligence.ingestion import scheduler as scheduler_module
from app.intelligence.ingestion.scheduler import DataIngestionScheduler


def _make_settings(**overrides) -> Settings:
    base = {
        "ENVIRONMENT": "test",
        "SECRET_KEY": "hermetic-test-secret-key-32-chars-minimum-2026",
        # Pin dataset settings so leaked process env from other tests cannot bleed in.
        "DATA_DIR": "",
        "MARKET_HISTORY_CSV_PATH": None,
        "CROP_PRODUCTION_CSV_PATH": None,
        "CULTIVATION_COST_CSV_PATH": None,
    }
    base.update(overrides)
    return Settings(**base)


def test_resolve_dataset_prefers_explicit_path(tmp_path):
    """An explicitly configured path always wins over auto-discovery."""
    explicit = tmp_path / "custom_market.csv"
    explicit.write_text("commodity\n", encoding="utf-8")

    resolved = _make_settings(MARKET_HISTORY_CSV_PATH=str(explicit)).resolve_market_history_csv()

    assert resolved == str(explicit)


def test_resolve_dataset_discovers_conventional_file_in_data_dir(tmp_path):
    """Conventional filenames inside DATA_DIR are discovered automatically."""
    market_csv = tmp_path / "market_history.csv"
    market_csv.write_text("commodity\n", encoding="utf-8")

    settings = _make_settings(DATA_DIR=str(tmp_path))

    assert settings.resolve_market_history_csv() == str(market_csv)
    assert settings.resolve_crop_production_csv() is None


def test_resolve_dataset_returns_none_without_configuration(tmp_path):
    """Unconfigured datasets resolve to None so jobs report SKIPPED, not fabricate."""
    settings = _make_settings(DATA_DIR=str(tmp_path))

    assert settings.resolve_market_history_csv() is None
    assert settings.resolve_crop_production_csv() is None
    assert settings.resolve_cultivation_cost_csv() is None


def test_history_job_uses_resolved_path(monkeypatch, tmp_path):
    """The scheduler imports the resolved historical market export, not a raw setting."""
    csv_path = tmp_path / "market_history.csv"
    csv_path.write_text("commodity\n", encoding="utf-8")
    monkeypatch.setattr(
        scheduler_module,
        "settings",
        SimpleNamespace(resolve_market_history_csv=lambda: str(csv_path)),
    )
    captured = {}

    def fake_ingest_historical_csv(db, path):
        captured["path"] = path
        return SimpleNamespace(status="SUCCESS", records_inserted=2, records_rejected=0)

    monkeypatch.setattr(
        scheduler_module.market_ingestor, "ingest_historical_csv", fake_ingest_historical_csv
    )

    result = DataIngestionScheduler().run_history_job()

    assert captured["path"] == str(csv_path)
    assert result["status"] == "SUCCESS"


def test_cost_job_uses_resolved_path(monkeypatch, tmp_path):
    """The cost job falls back to the resolved cultivation cost export."""
    csv_path = tmp_path / "cultivation_costs.csv"
    csv_path.write_text("crop\n", encoding="utf-8")
    monkeypatch.setattr(
        scheduler_module,
        "settings",
        SimpleNamespace(resolve_cultivation_cost_csv=lambda: str(csv_path)),
    )
    captured = {}

    def fake_ingest_from_csv(db, csv_path=None):
        captured["csv_path"] = csv_path
        return SimpleNamespace(status="SUCCESS", records_inserted=4)

    monkeypatch.setattr(scheduler_module.cost_ingestor, "ingest_from_csv", fake_ingest_from_csv)

    result = DataIngestionScheduler().run_cost_job()

    assert captured["csv_path"] == str(csv_path)
    assert result["status"] == "SUCCESS"


def test_production_job_skips_without_configuration(monkeypatch):
    """With nothing configured the production job is skipped rather than failing."""
    monkeypatch.setattr(
        scheduler_module, "settings", SimpleNamespace(resolve_crop_production_csv=lambda: None)
    )

    result = DataIngestionScheduler().run_production_job()

    assert result["status"] == "SKIPPED"
