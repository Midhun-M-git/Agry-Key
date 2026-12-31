"""Synchronize public district references without changing any training tables."""
import json

from app.core.database import SessionLocal
from app.services.market_bulletin import coverage, refresh_reports


if __name__ == "__main__":
    with SessionLocal() as session:
        summary = refresh_reports(session)
        report = coverage(session)
        summary.update({key: value for key, value in report.items() if key != "districts"})
        print(json.dumps(summary, default=str))
