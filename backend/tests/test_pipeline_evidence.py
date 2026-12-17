import asyncio
from pathlib import Path
import sys

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.intelligence.ingestion import scheduler
from app.services.financial_decision_service import financial_decision_service


def test_csv_evidence_reaches_financial_decision(monkeypatch, tmp_path):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    monkeypatch.setattr(scheduler, "SessionLocal", sessions)
    monkeypatch.setattr(scheduler.settings, "DATA_DIR", str(Path(__file__).parent / "fixtures" / "ingestion"))
    worker = scheduler.DataIngestionScheduler()
    costs = worker.run_cost_job()
    assert costs["inserted"] == 13 and costs["rejected"] == 1
    production = worker.run_production_job()
    assert production["inserted"] == 1 and production["rejected"] == 2
    assert worker.run_cost_job()["skipped_duplicate"] == 13
    assert worker.run_production_job()["skipped_duplicate"] == 1
    for job in (worker.run_cost_job, worker.run_production_job):
        result = job(str(tmp_path / "absent.csv"))
        assert result["status"] == "SKIPPED" and result["reason"]
    with sessions() as db:
        result = financial_decision_service.evaluate_crop_financials(
            db=db, crop_name="Banana", area_acres=1, farmer_price_per_unit=4000,
        )
        assert result["cost_coverage_status"] == "COMPLETE_COSTS", result["cost_coverage"]
        observed = result["data_provenance"]["observed_yield"]
        assert observed["tonnes_per_ha"] == 22
        assert observed["source"] == "Test fixture"
    engine.dispose()


def test_coimbatore_archive_readiness(tmp_path, monkeypatch):
    from app.intelligence.forecasting.learning import training_report

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    monkeypatch.setattr(scheduler, "SessionLocal", sessions)
    path = tmp_path / "history.csv"
    path.write_text(
        "state,district,market,commodity,arrival_date,modal_price,min_price,max_price,price_unit\n"
        + "".join(f"Tamil Nadu,Coimbatore,APMC,Banana,{year}-{month:02}-15,3800,3400,4000,quintal\n"
                  for year in (2022, 2023) for month in range(1, 13))
    )
    monkeypatch.setattr(scheduler.settings, "MARKET_HISTORY_CSV_PATH", str(path))
    assert scheduler.DataIngestionScheduler().run_history_job()["inserted"] == 24
    with sessions() as db:
        result = training_report(db, ["Coimbatore"])["districts"]["Coimbatore"]
        assert result["longest_observed_months"] == 24
        assert result["ready_series"] == 1
    engine.dispose()


def test_daily_exit_signals(monkeypatch, capsys):
    from scripts import run_daily_ingestion as cli

    monkeypatch.setattr(sys, "argv", ["worker", "--mode", "daily"])
    for summary, expected in [
        ({"failed_steps": ["market"]}, 1),
        ({"alerts": ["forecast_drift"]}, 1),
        ({"alerts": ["stale_market"]}, 1),
        ({"cost": {"status": "SKIPPED"}}, 0),
    ]:
        monkeypatch.setattr(cli.ingestion_scheduler, "run_full_cycle", lambda **kwargs: summary)
        assert cli.main() == expected
    capsys.readouterr()


def test_periodic_scheduler_waits_for_first_interval(monkeypatch):
    worker = scheduler.DataIngestionScheduler()
    calls = []
    monkeypatch.setattr(scheduler.settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(worker, "run_full_cycle", lambda: calls.append(True))

    async def check():
        monkeypatch.setattr(scheduler.settings, "ENABLE_BACKGROUND_SCHEDULER", False)
        worker.start()
        assert worker._task is None
        monkeypatch.setattr(scheduler.settings, "ENABLE_BACKGROUND_SCHEDULER", True)
        worker.start()
        await asyncio.sleep(0)
        assert worker._task and not worker._task.done()
        await worker.stop()
        assert not calls

    asyncio.run(check())
