import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.core.database import Base
from app.routers import google_login as login
from app.models.user import User, FarmerProfile

CLIENT = "123456-test.apps.googleusercontent.com"
CREDENTIAL = login.Credential(id_token="example.google.credential.for.tests")


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(login.settings, "GOOGLE_WEB_CLIENT_ID", CLIENT)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def identity(monkeypatch, subject="farmer-a", **claims):
    def verify(token, request, audience):
        assert audience == CLIENT
        assert token == CREDENTIAL.id_token.get_secret_value()
        return {"sub": subject, "aud": CLIENT, "iss": "https://accounts.google.com", **claims}
    monkeypatch.setattr(login.id_token, "verify_oauth2_token", verify)


def test_disabled_or_wrong_identity_fails_closed(db, monkeypatch):
    for claims in ({"aud": "other"}, {"iss": "other"}, {"sub": ""}):
        identity(monkeypatch, **claims)
        with pytest.raises(HTTPException) as e:
            login.sign_in(CREDENTIAL, db)
        assert e.value.status_code == 401
    monkeypatch.setattr(login.settings, "GOOGLE_WEB_CLIENT_ID", "")
    assert login.config() == {"enabled": False}
    with pytest.raises(HTTPException) as e:
        login.sign_in(CREDENTIAL, db)
    assert e.value.status_code == 503
    assert not db.query(User).count()


def test_repeat_sign_in_and_distinct_subjects_with_same_email(db, monkeypatch):
    identity(monkeypatch, email="example@example.com")
    first = login.sign_in(CREDENTIAL, db)
    assert first.is_new_user and first.access_token and first.refresh_token
    assert first.user.phone_number is None
    second = login.sign_in(CREDENTIAL, db)
    assert first.user.id == second.user.id and not second.is_new_user
    identity(monkeypatch, "farmer-b", email="example@example.com")
    assert login.sign_in(CREDENTIAL, db).user.id != first.user.id
    assert db.query(FarmerProfile).count() == 2
    db.query(User).filter_by(google_subject="farmer-b").one().is_active = False
    db.commit()
    with pytest.raises(HTTPException) as e:
        login.sign_in(CREDENTIAL, db)
    assert e.value.status_code == 403


def test_link_preserves_farm_and_cannot_reassign_or_merge(db, monkeypatch):
    owner = User(phone_number="+919999999901", profile=FarmerProfile(state="Kerala", district="Palakkad"))
    other = User(phone_number="+919999999902")
    db.add_all([owner, other])
    db.commit()
    identity(monkeypatch)
    assert login.link(CREDENTIAL, owner, db)["linked"]
    assert login.link(CREDENTIAL, owner, db)["linked"]
    assert login.sign_in(CREDENTIAL, db).user.id == owner.id
    assert owner.profile.district == "Palakkad"
    with pytest.raises(HTTPException) as conflict:
        login.link(CREDENTIAL, other, db)
    assert conflict.value.status_code == 409
    identity(monkeypatch, "b")
    with pytest.raises(HTTPException) as conflict:
        login.link(CREDENTIAL, owner, db)
    assert conflict.value.status_code == 409
    assert owner.google_subject == "farmer-a" and other.google_subject is None


def test_public_configuration_and_private_link(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    path = "/api/v1/auth/google"
    monkeypatch.setattr(login.settings, "GOOGLE_WEB_CLIENT_ID", "invalid")
    assert client.get(path + "/config").json() == {"enabled": False}
    monkeypatch.setattr(login.settings, "GOOGLE_WEB_CLIENT_ID", CLIENT)
    assert client.get(path + "/config").json() == {"enabled": True, "client_id": CLIENT}
    data = {"id_token": CREDENTIAL.id_token.get_secret_value()}
    assert client.post(path + "/link", json=data).status_code in (401, 403)
    assert client.post(path, json={**data, "client_id": CLIENT}).status_code == 422
