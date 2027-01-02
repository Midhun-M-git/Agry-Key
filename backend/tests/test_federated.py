from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.learning import OnlineModel
from app.routers import federated as fl


def farmer(i, district="Palakkad"):
    return SimpleNamespace(id=i, state="Kerala", district=district,
                           plots=[SimpleNamespace(farmer_confirmed=True)])


def batch(i, delta, version=0, **changes):
    return fl.RoundBatch.model_validate(dict({
        "protocol": "sales-v1", "consent": True, "profile_id": i, "pool": fl._pool(farmer(i)),
        "updates": {"banana": {"version": version, "delta": delta}},
    }, **changes))


def send(db, i, value=0.21, version=0):
    return fl.contribute(batch(i, [value, 0, 0], version), Response(), farmer(i), db)["models"]["banana"]


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    OnlineModel.__table__.create(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_round_trip_duplicate_stale_expiry_and_isolation(db, monkeypatch):
    day = date(2027, 1, 1)
    monkeypatch.setattr(fl, "today_ist", lambda: day)
    for i in range(1, 20):
        m = send(db, i)
        assert m["submitted"] and m["published"] is None and m["weights"] == [0, 0, 0]
    assert send(db, 1, -0.3) == m
    assert set(m) == {"submitted", "version", "published", "weights", "open"}
    published = send(db, 20, -0.19)
    assert published["weights"] == pytest.approx([0.19, 0, 0])
    assert published["version"] == 1 and not published["open"]
    stored = db.query(OnlineModel).one().state["banana"]
    assert stored["members"] == [] and stored["total"] == [0, 0, 0]
    assert fl.download(Response(), farmer(3), db)["models"]["banana"] == published
    assert fl.download(Response(), farmer(3), db)["models"]["paddy"]["published"] is None
    assert fl.download(Response(), farmer(3, "Idukki"), db)["models"]["banana"]["version"] == 0
    with pytest.raises(HTTPException):
        send(db, 20, version=1)
    day += timedelta(days=1)
    with pytest.raises(HTTPException):
        send(db, 21)
    for i in range(1, 21):
        m = send(db, i, -0.1, 1)
    assert m["version"] == 2 and m["weights"] == pytest.approx([0.09, 0, 0])
    day += timedelta(days=90)
    m = fl.download(Response(), farmer(1), db)["models"]["banana"]
    assert m["version"] == 3 and m["published"] is None and m["weights"] == [0, 0, 0]


def test_require_valid_consent_scope_and_bounded_vectors(db):
    for bad in ({"consent": False}, {"consent": 1}, {"plot": 1}, {"updates": {}},
                {"updates": {"bad": {"version": 0, "delta": [0, 0, 0]}}}):
        with pytest.raises(ValidationError):
            batch(1, [0, 0, 0], **bad)
    for bad in ([True, 0, 0], [0.3, 0.3, 0], [0], [float("nan"), 0, 0], ["0", 0, 0]):
        with pytest.raises(ValidationError):
            batch(1, bad)
    for other in (farmer(2), farmer(1, "Idukki"), farmer(1, "")):
        with pytest.raises(HTTPException):
            fl.contribute(batch(1, [0.1, 0, 0]), Response(), other, db)
    assert db.query(OnlineModel).count() == 0


def test_atomic_multi_product_batch_and_abandoned_round(db, monkeypatch):
    day = date(2027, 1, 1)
    monkeypatch.setattr(fl, "today_ist", lambda: day)
    good = {"version": 0, "delta": [0.1, 0, 0]}
    with pytest.raises(HTTPException):
        fl.contribute(batch(1, [], updates={"paddy": good, "banana": dict(good, version=3)}),
                      Response(), farmer(1), db)
    assert not fl.download(Response(), farmer(1), db)["models"]["paddy"]["submitted"]
    send(db, 1)
    day += timedelta(days=30)
    assert send(db, 1, version=1)["submitted"]
    assert db.query(OnlineModel).one().state["banana"]["members"] == [1]


def test_separate_age_limits_do_not_reuse_a_version(db, monkeypatch):
    day = date(2027, 1, 1)
    monkeypatch.setattr(fl, "today_ist", lambda: day)
    for i in range(1, 21):
        send(db, i)
    day += timedelta(days=1)
    send(db, 3, version=1)
    day += timedelta(days=30)
    pending = fl.download(Response(), farmer(4), db)["models"]["banana"]
    assert pending["version"] == 2 and pending["published"]
    day += timedelta(days=59)
    with pytest.raises(HTTPException):
        send(db, 4, version=2)
    assert send(db, 4, version=3)["published"] is None


def test_requires_authenticated_farmer():
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    path = "/api/v1/learning/federated"
    assert client.get(path).status_code in (401, 403)
    assert client.post(path, json=batch(1, [0, 0, 0]).model_dump()).status_code in (401, 403)


def test_parallel_submissions_are_serialized(tmp_path):
    engine = create_engine("sqlite:///" + (tmp_path / "round.db").as_posix())
    OnlineModel.__table__.create(engine)

    def submit(i):
        with Session(engine) as db:
            send(db, i)

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(submit, range(1, 21)))
    with Session(engine) as db:
        model = fl.download(Response(), farmer(1), db)["models"]["banana"]
        assert model["version"] == 1 and model["weights"] == pytest.approx([0.21, 0, 0])
    engine.dispose()
