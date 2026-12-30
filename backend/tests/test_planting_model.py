from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.routers.learning import OnlineModel, PlantingUpdate, planting_update


def test_planting_threshold_and_replacement():
    engine = create_engine("sqlite://")
    OnlineModel.__table__.create(engine)
    with Session(engine) as db:
        def send(i, fraction=0.4, district="Palakkad"):
            profile = SimpleNamespace(id=i, state="Kerala", district=district)
            update = PlantingUpdate(consent=True, weights={"paddy": fraction, "other": 1 - fraction})
            return planting_update(update, profile, db)

        for i in range(19):
            assert send(i) == {}
        assert send(18) == {}
        assert send(19, district="Other") == {}
        assert send(20)["concentrated"] == ["paddy"]
        assert send(20, 0.39)["concentrated"] == []
        with pytest.raises(HTTPException):
            send(1, 2)


def test_two_month_signal_requires_two_valid_groups_and_no_other_district(monkeypatch):
    from datetime import date
    from app.routers import learning

    engine = create_engine("sqlite://")
    OnlineModel.__table__.create(engine)
    with Session(engine) as db:
        def send(month, i, fraction=0.5, district="Palakkad"):
            monkeypatch.setattr(learning, "today_ist", lambda: month)
            profile = SimpleNamespace(id=i, state="Kerala", district=district)
            update = PlantingUpdate(consent=True, weights={"paddy": fraction, "other": 1 - fraction})
            return planting_update(update, profile, db)

        dec, jan = date(2026, 12, 31), date(2027, 1, 1)
        for i in range(19):
            send(dec, i)
        send(dec, 19, district="Other")
        for i in range(20):
            current = send(jan, i)
        assert current["concentrated"] == ["paddy"]
        assert "repeated" not in current
        send(dec, 19)
        assert send(jan, 19)["repeated"] == ["paddy"]
        record = db.query(OnlineModel).filter(OnlineModel.scope.startswith("mix:2026-12:"),
                                               OnlineModel.scope.endswith(":0")).one()
        record.state = {"paddy": 2, "bad": -1}
        db.commit()
        assert "repeated" not in send(jan, 19)
        assert send(date(2027, 2, 1), 19) == {}
