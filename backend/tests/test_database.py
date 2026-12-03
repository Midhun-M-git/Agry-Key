from sqlalchemy import inspect
from app.core.database import Base, engine
import app.models  # Imports all models


def test_create_all_database_tables():
    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    tables = inspector.get_table_names()

    expected_tables = [
        "users",
        "farmer_profiles",
        "otp_records",
        "agricultural_plots",
        "livestock_units",
        "poultry_units",
        "aquaculture_units",
        "crop_records",
        "livestock_records",
        "poultry_records",
        "aquaculture_records",
        "fertilizer_price_index",
        "fuel_price_index",
        "feed_price_index",
        "market_price_trends",
        "official_fertilizer_mrp",
        "verified_produce_stock",
        "blockchain_ledger_blocks",
        "historical_climate_data",
        "suggestion_audit_logs",
        "veterinary_services",
        "geo_region_language_maps",
    ]

    for table in expected_tables:
        assert table in tables, f"Expected table {table} was not created in database schema."


def test_normalize_and_redact_database_url():
    from app.core.config import normalize_database_url_value, redact_database_url

    assert (
        normalize_database_url_value("postgres://user:pass@db.example.com:5432/postgres")
        == "postgresql+psycopg2://user:pass@db.example.com:5432/postgres"
    )
    assert (
        normalize_database_url_value("postgresql://user:pass@db.example.com:5432/postgres")
        == "postgresql+psycopg2://user:pass@db.example.com:5432/postgres"
    )
    assert (
        normalize_database_url_value("postgresql+psycopg2://user:pass@db.example.com:5432/postgres")
        == "postgresql+psycopg2://user:pass@db.example.com:5432/postgres"
    )
    assert normalize_database_url_value("sqlite:///./agry_key.db") == "sqlite:///./agry_key.db"

    redacted = redact_database_url("postgresql+psycopg2://postgres:supersecret@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres")
    assert "supersecret" not in redacted
    assert "***" in redacted
    assert "aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres" in redacted


def test_build_engine_options_sqlite_and_postgres_variants():
    from app.core.database import build_engine_options, build_ssl_connect_args

    sqlite_opts = build_engine_options("sqlite:///./agry_key.db", is_deployed=True)
    assert sqlite_opts == {
        "pool_pre_ping": True,
        "connect_args": {"check_same_thread": False},
    }
    for forbidden_key in ("pool_size", "max_overflow", "pool_timeout", "pool_recycle"):
        assert forbidden_key not in sqlite_opts

    local_pg_opts = build_engine_options(
        "postgresql+psycopg2://postgres:postgres@localhost:5432/agry_key_test",
        is_deployed=False,
    )
    assert local_pg_opts["pool_pre_ping"] is True
    assert local_pg_opts["pool_size"] == 5
    assert local_pg_opts["max_overflow"] == 5
    assert local_pg_opts["pool_timeout"] == 15
    assert local_pg_opts["pool_recycle"] == 300
    assert "connect_args" not in local_pg_opts

    supabase_opts = build_engine_options(
        "postgresql+psycopg2://postgres.ref:pw@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres",
        is_deployed=False,
    )
    assert supabase_opts["connect_args"] == {"sslmode": "require"}

    supabase_co_ssl = build_ssl_connect_args(
        "postgresql+psycopg2://postgres:pw@db.proj.supabase.co:5432/postgres",
        is_deployed=False,
    )
    assert supabase_co_ssl == {"sslmode": "require"}

    deployed_pg_ssl = build_ssl_connect_args(
        "postgresql+psycopg2://postgres:pw@internal-pg:5432/postgres",
        is_deployed=True,
    )
    assert deployed_pg_ssl == {"sslmode": "require"}

    explicit_disable = build_ssl_connect_args(
        "postgresql+psycopg2://postgres:pw@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres?sslmode=disable",
        is_deployed=True,
    )
    assert explicit_disable == {}


def test_deployed_lifespan_skips_create_all_and_verifies_alembic(tmp_path, monkeypatch):
    import asyncio
    from sqlalchemy import create_engine, text
    from app.core.config import settings
    from app.main import get_expected_alembic_heads, lifespan, verify_deployed_schema_migrated
    import app.main as main_module
    import pytest

    expected_heads = get_expected_alembic_heads()
    assert len(expected_heads) == 1
    expected_head = next(iter(expected_heads))

    empty_db = tmp_path / "empty_prod.db"
    empty_engine = create_engine(f"sqlite:///{empty_db}", connect_args={"check_same_thread": False})

    with pytest.raises(RuntimeError, match="alembic_version"):
        verify_deployed_schema_migrated(empty_engine)

    # Stale alembic_version fails revision-head check
    with empty_engine.begin() as conn:
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES ('stale_prev_rev')"))
    with pytest.raises(RuntimeError, match="revision mismatch"):
        verify_deployed_schema_migrated(empty_engine)

    # Current Alembic head revision succeeds
    with empty_engine.begin() as conn:
        conn.execute(text("DELETE FROM alembic_version"))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:rev)"), {"rev": expected_head})
    verify_deployed_schema_migrated(empty_engine)
    empty_engine.dispose()

    # Verify lifespan(app) under production skips Base.metadata.create_all
    create_all_calls = []
    verified_calls = []
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(main_module.Base.metadata, "create_all", lambda **kwargs: create_all_calls.append(kwargs))
    monkeypatch.setattr(
        main_module,
        "verify_deployed_schema_migrated",
        lambda target_engine=None: verified_calls.append(target_engine),
    )
    monkeypatch.setattr(main_module, "verify_startup_provenance", lambda *_args, **_kwargs: None)

    async def _run():
        async with lifespan(main_module.app):
            pass

    asyncio.run(_run())
    assert create_all_calls == []
    assert len(verified_calls) == 1


def test_alembic_env_url_precedence_and_offline_postgres_ddl():
    import os
    import subprocess
    import sys
    from pathlib import Path

    backend_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["DATABASE_URL"] = "postgres://postgres:fake_ci_pw@localhost:5432/agry_key_ci"
    env.setdefault("ENVIRONMENT", "test")

    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=str(backend_dir),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Alembic offline PostgreSQL DDL failed: {proc.stderr}"
    assert "CREATE TABLE" in proc.stdout
    assert "alembic_version" in proc.stdout
    assert "fake_ci_pw" not in proc.stdout
    assert "fake_ci_pw" not in proc.stderr
