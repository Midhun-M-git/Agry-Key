"""Regression checks for the manual ingestion dispatch boundary (#130)."""

from pathlib import Path
import re


def test_dispatch_values_pass_through_quoted_environment_variables():
    workflow = Path(__file__).resolve().parents[2] / ".github/workflows/daily-ingestion.yml"
    text = workflow.read_text(encoding="utf-8")
    # Expressions in a run block would be expanded before the shell parses it.
    for line in text.splitlines():
        if "inputs." in line or "github.event.inputs" in line:
            assert re.match(r"^          (INGEST_MODE|DISTRICTS|DAYS_BACK): ", line)
    command = text.split("python scripts/run_daily_ingestion.py", 1)[1]
    assert "${{" not in command
    for flag, variable in [("mode", "INGEST_MODE"), ("districts", "DISTRICTS"), ("days-back", "DAYS_BACK")]:
        assert f'--{flag} "${variable}"' in command
