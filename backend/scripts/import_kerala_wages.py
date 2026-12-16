"""Kerala Gazette 4272, page 2, schedules I and II. See docs/KERALA_COST_INPUT_SOURCES.md."""
import argparse
from datetime import date

from app.core.database import SessionLocal
from app.models.economics import LabourRateIndex

RATES = (
    ("I.1 Hard agricultural work", 830, None),
    ("I.2 Light agricultural work", 710, None),
    ("II.1 Tractor/Triller ploughing", None, 170),
    ("II.2 Mechanised Sawing", None, 160),
)


def stage_floors(db):
    inserted = 0
    for task, daily, hourly in RATES:
        key = "KL:1384/2025:" + task.split()[0]
        fields = dict(
            state="Kerala", district=None, labour_type=task,
            rate_per_day_inr=daily, rate_per_hour_inr=hourly,
            classification="OFFICIAL_STATUTORY_FLOOR",
            official_source="Kerala Labour and Skills Department, Gazette 4272, p. 2",
            notification="G.O.(P) No. 109/2025/LBR, S.R.O. No. 1384/2025",
            effective_from=date(2025, 12, 19),
        )
        existing = db.query(LabourRateIndex).filter_by(floor_key=key).one_or_none()
        if existing is None:
            db.add(LabourRateIndex(floor_key=key, **fields))
            inserted += 1
        elif any(getattr(existing, name) != value for name, value in fields.items()):
            raise ValueError(f"Conflicting statutory rate for {key}")
    return inserted


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with SessionLocal() as db:
        count = stage_floors(db)
        if args.apply:
            db.commit()
        print("Inserted" if args.apply else "Would insert", count, "statutory rates")
