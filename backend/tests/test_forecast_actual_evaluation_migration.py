"""Regression coverage for legacy forecast-label provenance migration."""

from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError


def test_forecast_actual_migration_marks_legacy_labels_and_resets_metrics(
    tmp_path, monkeypatch
):
    db_path = tmp_path / "forecast_actual_migration.db"
    db_url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "e9a1b2c3d4f5")

    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    """INSERT INTO forecast_model_versions (
                        id, model_name, model_version, commodity_name, district,
                        market_name, price_unit, frequency, horizon, observation_count,
                        validation_method, backtest_folds, passed_validation_gate,
                        deployment_status, created_at, matured_forecasts, observed_mae
                    ) VALUES (
                        1, 'seasonal_naive', 'legacy-model-v1', 'Banana',
                        'Legacy District', 'ALL', 'quintal', 'monthly', 1, 12,
                        'chronological_walk_forward', 6, 1, 'VALIDATED',
                        '2026-11-01 00:00:00', 4, 123.45
                    )"""
                )
            )
            forecast_insert = text(
                """INSERT INTO price_forecast_history (
                    id, model_version_id, commodity_name, district, market_name,
                    price_unit, frequency, horizon, origin_date, target_date,
                    expected_price, confidence_level, actual_price, data_quality,
                    status, created_at
                ) VALUES (
                    :id, 1, 'Banana', 'Legacy District', 'ALL', 'quintal',
                    'monthly', 1, '2026-10-01', '2026-11-01', 200.00, 0.8,
                    :actual_price, 'HISTORICAL', 'EVALUATED', '2026-12-01 00:00:00'
                )"""
            )
            conn.execute(forecast_insert, {"id": 1, "actual_price": 100.00})
            conn.execute(forecast_insert, {"id": 2, "actual_price": None})

        command.upgrade(cfg, "head")
        assert "actual_evaluation_version" in {
            column["name"]
            for column in inspect(engine).get_columns("price_forecast_history")
        }
        with engine.connect() as conn:
            labels = conn.execute(
                text(
                    "SELECT id, actual_price, actual_evaluation_version "
                    "FROM price_forecast_history ORDER BY id"
                )
            ).all()
            assert labels == [
                (1, 100, "legacy_unverified"),
                (2, None, None),
            ]
            model_metrics = conn.execute(
                text(
                    "SELECT matured_forecasts, observed_mae "
                    "FROM forecast_model_versions WHERE id = 1"
                )
            ).one()
            assert model_metrics == (0, None)

        # A cached version without an actual value is an invalid provenance state.
        conn = engine.connect()
        transaction = conn.begin()
        try:
            with pytest.raises(IntegrityError):
                conn.execute(
                    text(
                        "UPDATE price_forecast_history "
                        "SET actual_price = NULL WHERE id = 1"
                    )
                )
        finally:
            transaction.rollback()
            conn.close()

        # Downgrade and re-upgrade remain usable and retain the source actual value;
        # the re-upgrade deliberately reclassifies it as legacy/unverified again.
        command.downgrade(cfg, "e9a1b2c3d4f5")
        assert "actual_evaluation_version" not in {
            column["name"]
            for column in inspect(engine).get_columns("price_forecast_history")
        }
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert conn.execute(
                text(
                    "SELECT actual_price, actual_evaluation_version "
                    "FROM price_forecast_history WHERE id = 1"
                )
            ).one() == (100, "legacy_unverified")
    finally:
        engine.dispose()
