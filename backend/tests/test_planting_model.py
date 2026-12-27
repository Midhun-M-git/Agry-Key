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
