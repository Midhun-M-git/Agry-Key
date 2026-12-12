"""Unit and PostgreSQL integration tests for Docker startup & locked Alembic runner."""

from __future__ import annotations

import logging
import os
from pathlib import Path
import threading
import time
from urllib.parse import urlsplit, urlunsplit

import pytest
from sqlalchemy import create_engine, text

from app.core.config import Settings as AppSettings
from scripts import docker_start


def _ci_postgres_url() -> str:
    raw = os.environ.get("CI_TEST_DATABASE_URL", "").strip()
    if raw.startswith("postgresql") or raw.startswith("postgres://"):
        return raw
    return ""


def _set_valid_deployed_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("SECRET_KEY", "test-production-secret-key-at-least-32-chars")
    monkeypatch.setenv("OTP_PROVIDER", "twilio")
    monkeypatch.setenv("TWILIO_VERIFY_SERVICE_SID", "VA00000000000000000000000000000000")
    monkeypatch.setenv("CORS_ORIGINS", "https://agry-key.onrender.com")
    monkeypatch.setenv("ALLOW_MOCK_PAYMENT", "false")
    monkeypatch.setenv("DEVELOPER_AUTH_ENABLED", "false")


def test_deployed_rejects_missing_database_url(monkeypatch: pytest.MonkeyPatch, caplog):
    _set_valid_deployed_env(monkeypatch)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(docker_start, "Settings", lambda: AppSettings(_env_file=None))

    launched = []
    with caplog.at_level(logging.ERROR):
        rc = docker_start.main([], launcher=lambda cmd: launched.append(cmd) or 0)

    assert rc == 1
    assert launched == []
    assert "DATABASE_URL" in caplog.text


def test_deployed_rejects_sqlite_database_url(monkeypatch: pytest.MonkeyPatch, caplog):
    _set_valid_deployed_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./disallowed_prod.db")
    monkeypatch.setattr(docker_start, "Settings", lambda: AppSettings(_env_file=None))

    launched = []
    with caplog.at_level(logging.ERROR):
        rc = docker_start.main([], launcher=lambda cmd: launched.append(cmd) or 0)

    assert rc == 1
    assert launched == []
    assert "SQLite DATABASE_URL is not permitted" in caplog.text


def test_deployed_rejects_supabase_transaction_pooler_and_redacts_secrets(
    monkeypatch: pytest.MonkeyPatch, caplog
):
    _set_valid_deployed_env(monkeypatch)
    secret_pw = "SuperSecretProdPass987!"
    monkeypatch.setenv(
        "DATABASE_URL",
        f"postgres://postgres.proj:{secret_pw}@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres",
    )
    monkeypatch.setattr(docker_start, "Settings", lambda: AppSettings(_env_file=None))

    launched = []
    with caplog.at_level(logging.INFO):
        rc = docker_start.main([], launcher=lambda cmd: launched.append(cmd) or 0)

    assert rc == 1
    assert launched == []
    assert "6543" in caplog.text
    assert secret_pw not in caplog.text


def test_local_sqlite_development_migrates_and_launches_uvicorn_with_port(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog
):
    local_db = tmp_path / "local_dev_startup.db"
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{local_db}")
    monkeypatch.setenv("PORT", "9123")
    monkeypatch.delenv("RUN_MIGRATIONS_ON_STARTUP", raising=False)
    monkeypatch.setattr(docker_start, "Settings", lambda: AppSettings(_env_file=None))

    launched: list[list[str]] = []
    with caplog.at_level(logging.INFO):
        rc = docker_start.main([], launcher=lambda cmd: launched.append(cmd) or 0)

    assert rc == 0
    assert len(launched) == 1
    assert launched[0][-5:] == ["app.main:app", "--host", "0.0.0.0", "--port", "9123"]

    from app.main import get_expected_alembic_heads

    expected_head = next(iter(get_expected_alembic_heads()))
    engine = create_engine(f"sqlite:///{local_db}", connect_args={"check_same_thread": False})
    try:
        with engine.connect() as conn:
            ver = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
            geo_count = conn.execute(text("SELECT COUNT(*) FROM geographic_locations")).scalar()
        assert ver == [(expected_head,)]
        assert geo_count == 8
    finally:
        engine.dispose()


def test_migration_failure_prevents_uvicorn_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    local_db = tmp_path / "failing_migration.db"
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{local_db}")
    monkeypatch.setattr(docker_start, "Settings", lambda: docker_start.Settings(_env_file=None))

    launched = []

    def _boom(_cfg):
        raise RuntimeError("Simulated Alembic DDL error")

    rc = docker_start.main(
        [],
        launcher=lambda cmd: launched.append(cmd) or 0,
        migrate_fn=_boom,
    )

    assert rc == 1
    assert launched == []


def test_run_migrations_on_startup_false_skips_migration_and_respects_port(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    local_db = tmp_path / "skip_migration.db"
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{local_db}")
    monkeypatch.setenv("RUN_MIGRATIONS_ON_STARTUP", "false")
    monkeypatch.setenv("PORT", "8085")
    monkeypatch.setattr(docker_start, "Settings", lambda: AppSettings(_env_file=None))

    migrate_calls = []
    launched: list[list[str]] = []

    rc = docker_start.main(
        [],
        launcher=lambda cmd: launched.append(cmd) or 0,
        migrate_fn=lambda cfg: migrate_calls.append(cfg),
    )

    assert rc == 0
    assert migrate_calls == []
    assert len(launched) == 1
    assert launched[0][-2:] == ["--port", "8085"]


def test_mocked_postgres_advisory_lock_timeout_and_unlock_on_error(monkeypatch: pytest.MonkeyPatch):
    events: list[str] = []

    class _FakeScalar:
        def __init__(self, val):
            self._val = val

        def scalar(self):
            return self._val

    class _FakeConn:
        def __init__(self, try_results: list[bool]):
            self.dialect = type("Dialect", (), {"name": "postgresql"})()
            self._try_results = list(try_results)
            self._in_tx = False

        def execute(self, stmt, params=None):
            sql = str(stmt)
            events.append(f"exec:{sql}")
            if "pg_try_advisory_lock" in sql:
                return _FakeScalar(self._try_results.pop(0))
            if "pg_advisory_unlock" in sql:
                return _FakeScalar(True)
            raise AssertionError(f"Unexpected SQL: {sql}")

        def commit(self):
            self._in_tx = False
            events.append("commit")

        def rollback(self):
            self._in_tx = False
            events.append("rollback")

        def in_transaction(self):
            return self._in_tx

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakeEngine:
        def __init__(self, try_results: list[bool]):
            self._conn = _FakeConn(try_results)

        def connect(self):
            return self._conn

        def dispose(self):
            events.append("dispose")

    # 1. Timeout case (unit/mocked)
    clock = {"now": 100.0}
    monkeypatch.setattr(docker_start.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(
        docker_start.time,
        "sleep",
        lambda secs: clock.__setitem__("now", clock["now"] + secs),
    )
    monkeypatch.setattr(docker_start, "create_engine", lambda *_a, **_kw: _FakeEngine([False, False, False]))
    calls = []
    with pytest.raises(docker_start.MigrationLockTimeoutError):
        docker_start.run_migrations_with_lock(
            "postgresql+psycopg2://u:p@localhost:5432/db",
            is_deployed=True,
            lock_timeout_seconds=0.05,
            lock_poll_seconds=0.03,
            migrate_fn=lambda cfg: calls.append(cfg),
        )
    assert calls == []

    # 2. Shared-connection + unlock in finally when migration fails (unit/mocked)
    events.clear()
    fake_engine = _FakeEngine([True])
    monkeypatch.setattr(docker_start, "create_engine", lambda *_a, **_kw: fake_engine)

    def _fail_on_shared(cfg):
        assert cfg.attributes["connection"] is fake_engine._conn
        fake_engine._conn._in_tx = True
        raise RuntimeError("DDL boom")

    with pytest.raises(RuntimeError, match="DDL boom"):
        docker_start.run_migrations_with_lock(
            "postgresql+psycopg2://u:p@localhost:5432/db",
            is_deployed=True,
            migrate_fn=_fail_on_shared,
        )
    assert "rollback" in events
    assert any("pg_advisory_unlock" in ev for ev in events)
    assert events[-1] == "dispose"


# ---------------------------------------------------------------------------
# Real PostgreSQL 16 Advisory Lock & Concurrent Migration Integration Tests
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not _ci_postgres_url(),
    reason="Real PostgreSQL integration tests require CI_TEST_DATABASE_URL.",
)
def test_real_postgres_advisory_lock_shared_connection_and_release():
    from app.core.config import normalize_database_url_value

    pg_url = normalize_database_url_value(_ci_postgres_url())
    lock_id = 81020291
    observed_locks: list[tuple[int, bool]] = []

    def _verify_shared_conn_holds_lock(cfg):
        conn = cfg.attributes["connection"]
        assert conn.dialect.name == "postgresql"
        backend_pid = conn.execute(text("SELECT pg_backend_pid()")).scalar()
        held = conn.execute(
            text(
                "SELECT COUNT(*) FROM pg_locks "
                "WHERE locktype = 'advisory' AND pid = :pid AND (classid::bigint << 32 | objid::bigint) = :lid"
            ),
            {"pid": backend_pid, "lid": lock_id},
        ).scalar()
        # Fallback check for 64-bit single-key advisory lock representation in pg_locks (objid/classid split)
        held_any = conn.execute(
            text("SELECT COUNT(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = :pid AND granted = true"),
            {"pid": backend_pid},
        ).scalar()
        conn.commit()
        observed_locks.append((int(held or 0), bool(held_any and held_any >= 1)))

        # Verify another session CANNOT acquire the same advisory lock right now
        probe_eng = create_engine(pg_url)
        try:
            with probe_eng.connect() as probe_conn:
                can_acquire = bool(
                    probe_conn.execute(
                        text("SELECT pg_try_advisory_lock(:lid)"),
                        {"lid": lock_id},
                    ).scalar()
                )
                probe_conn.commit()
                assert can_acquire is False
        finally:
            probe_eng.dispose()

    docker_start.run_migrations_with_lock(
        pg_url,
        is_deployed=False,
        lock_id=lock_id,
        lock_timeout_seconds=5.0,
        migrate_fn=_verify_shared_conn_holds_lock,
    )

    assert len(observed_locks) == 1
    assert observed_locks[0][1] is True

    # Verify lock was cleanly released in finally
    verify_eng = create_engine(pg_url)
    try:
        with verify_eng.connect() as v_conn:
            reacquired = bool(
                v_conn.execute(text("SELECT pg_try_advisory_lock(:lid)"), {"lid": lock_id}).scalar()
            )
            assert reacquired is True
            v_conn.execute(text("SELECT pg_advisory_unlock(:lid)"), {"lid": lock_id})
            v_conn.commit()
    finally:
        verify_eng.dispose()


@pytest.mark.skipif(
    not _ci_postgres_url(),
    reason="Real PostgreSQL integration tests require CI_TEST_DATABASE_URL.",
)
def test_real_postgres_advisory_lock_timeout_and_error_cleanup():
    from app.core.config import normalize_database_url_value

    pg_url = normalize_database_url_value(_ci_postgres_url())
    lock_id = 81020292

    holder_eng = create_engine(pg_url)
    try:
        with holder_eng.connect() as holder_conn:
            acquired = bool(
                holder_conn.execute(text("SELECT pg_try_advisory_lock(:lid)"), {"lid": lock_id}).scalar()
            )
            holder_conn.commit()
            assert acquired is True

            called = []
            with pytest.raises(docker_start.MigrationLockTimeoutError):
                docker_start.run_migrations_with_lock(
                    pg_url,
                    is_deployed=False,
                    lock_id=lock_id,
                    lock_timeout_seconds=0.6,
                    lock_poll_seconds=0.1,
                    migrate_fn=lambda cfg: called.append(cfg),
                )
            assert called == []

            holder_conn.execute(text("SELECT pg_advisory_unlock(:lid)"), {"lid": lock_id})
            holder_conn.commit()
    finally:
        holder_eng.dispose()

    # Now verify lock release even when migration SQL errors mid-transaction
    def _broken_migration(cfg):
        conn = cfg.attributes["connection"]
        conn.execute(text("SELECT 1 / 0"))

    with pytest.raises(Exception):
        docker_start.run_migrations_with_lock(
            pg_url,
            is_deployed=False,
            lock_id=lock_id,
            lock_timeout_seconds=5.0,
            migrate_fn=_broken_migration,
        )

    check_eng = create_engine(pg_url)
    try:
        with check_eng.connect() as c_conn:
            released_check = bool(
                c_conn.execute(text("SELECT pg_try_advisory_lock(:lid)"), {"lid": lock_id}).scalar()
            )
            assert released_check is True
            c_conn.execute(text("SELECT pg_advisory_unlock(:lid)"), {"lid": lock_id})
            c_conn.commit()
    finally:
        check_eng.dispose()


@pytest.mark.skipif(
    not _ci_postgres_url(),
    reason="Real PostgreSQL integration tests require CI_TEST_DATABASE_URL.",
)
def test_real_postgres_competing_startup_threads_full_alembic_upgrade(
    monkeypatch: pytest.MonkeyPatch,
):
    from app.core.config import normalize_database_url_value

    base_pg_url = normalize_database_url_value(_ci_postgres_url())
    parsed = urlsplit(base_pg_url)
    admin_url = urlunsplit((parsed.scheme, parsed.netloc, "/postgres", parsed.query, parsed.fragment))
    temp_db_name = f"agrykey_lock_race_{os.getpid()}_{int(time.time())}"
    temp_db_url = urlunsplit((parsed.scheme, parsed.netloc, f"/{temp_db_name}", parsed.query, parsed.fragment))
    lock_id = 81020293

    admin_eng = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with admin_eng.connect() as admin_conn:
            admin_conn.execute(text(f'CREATE DATABASE "{temp_db_name}"'))

        monkeypatch.setenv("DATABASE_URL", temp_db_url)
        errors: list[BaseException] = []
        barrier = threading.Barrier(2)

        def _worker():
            try:
                barrier.wait(timeout=10.0)
                docker_start.run_migrations_with_lock(
                    temp_db_url,
                    is_deployed=False,
                    lock_id=lock_id,
                    lock_timeout_seconds=30.0,
                    lock_poll_seconds=0.1,
                )
            except BaseException as exc:
                errors.append(exc)

        t1 = threading.Thread(target=_worker)
        t2 = threading.Thread(target=_worker)
        t1.start()
        t2.start()
        t1.join(timeout=60.0)
        t2.join(timeout=60.0)

        assert not t1.is_alive() and not t2.is_alive()
        assert errors == []

        verify_eng = create_engine(temp_db_url)
        try:
            with verify_eng.connect() as v_conn:
                ver = v_conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
                geo_count = v_conn.execute(text("SELECT COUNT(*) FROM geographic_locations")).scalar()
                reacquired = bool(
                    v_conn.execute(text("SELECT pg_try_advisory_lock(:lid)"), {"lid": lock_id}).scalar()
                )
                if reacquired:
                    v_conn.execute(text("SELECT pg_advisory_unlock(:lid)"), {"lid": lock_id})
                v_conn.commit()
            from app.main import get_expected_alembic_heads

            expected_head = next(iter(get_expected_alembic_heads()))
            assert ver == [(expected_head,)]
            assert geo_count == 8
            assert reacquired is True
        finally:
            verify_eng.dispose()
    finally:
        with admin_eng.connect() as admin_conn:
            admin_conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :db AND pid <> pg_backend_pid()"
                ),
                {"db": temp_db_name},
            )
            admin_conn.execute(text(f'DROP DATABASE IF EXISTS "{temp_db_name}"'))
        admin_eng.dispose()
