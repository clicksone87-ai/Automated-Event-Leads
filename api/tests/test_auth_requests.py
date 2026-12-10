"""Login, lockout and IT needs on organizers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from api import auth
from pipeline.db.models import AuthSession, ServiceRequest, User

EMAIL, PASSWORD = "a@x.test", "correct horse battery"


@pytest.fixture
def secured(client, session_factory, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    auth._failures.clear()
    with session_factory() as s:
        s.add(User(email=EMAIL, password_hash=auth.hash_password(PASSWORD)))
        s.commit()
    return client


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize("path", ["/events/stats", "/events", "/organizers"])
def test_local_dashboard_data_needs_no_credentials(client, path):
    assert client.get(path).status_code == 200


def test_draft_tabs_exclude_past_events_and_prepare_phone_text(client, session_factory):
    from datetime import date

    from pipeline.db.models import Event, Lead, Organizer

    with session_factory.begin() as session:
        org = session.get(Organizer, 1)
        org.phones = ["+493012345678"]
        org.country = "GB"
        session.query(Lead).filter_by(organizer_id=1).one().gmail_draft_id = "saved"
        session.query(Event).filter_by(organizer_id=2).update(
            {"start_date": date.today() - timedelta(days=1)}
        )
    response = client.get("/organizers", params={"drafted": True})
    assert response.status_code == 200
    drafted = response.json()["items"]
    assert len(drafted) == 1
    assert "Event 0" in drafted[0]["whatsapp_message"]
    assert client.get("/organizers", params={"phone_ready": True}).json()["total"] == 1
    client.patch("/organizers/1", json={"do_not_contact": True})
    assert client.get("/organizers", params={"phone_ready": True}).json()["total"] == 0
    assert client.get("/organizers", params={"drafted": False}).json()["total"] == 0


def test_phone_only_organizer_stays_available_without_an_email_lead(client, session_factory):
    from pipeline.db.models import Lead, Organizer

    with session_factory.begin() as session:
        org = session.get(Organizer, 1)
        org.country = "GB"
        org.emails = []
        org.phones = ["+442079460123"]
        session.delete(session.query(Lead).filter_by(organizer_id=1).one())
    assert client.get("/organizers?drafted=false").json()["total"] == 0
    items = client.get("/organizers?phone_ready=true").json()["items"]
    assert len(items) == 1 and items[0]["whatsapp_message"]


def sign_in(client, password=PASSWORD, email=EMAIL):
    return client.post("/auth/login", json={"email": email, "password": password})


@pytest.mark.parametrize("path", ["/events", "/organizers", "/leads"])
def test_everything_needs_a_session(secured, path):
    assert secured.get(path).status_code == 401
    assert secured.get(path, headers=bearer("nope")).status_code == 401
    token = sign_in(secured).json()["token"]
    assert secured.get(path, headers=bearer(token)).status_code == 200


def test_logout_and_expiry_end_the_session(secured, session_factory):
    token = sign_in(secured).json()["token"]
    secured.post("/auth/logout", headers=bearer(token))
    assert secured.get("/events", headers=bearer(token)).status_code == 401
    token = sign_in(secured).json()["token"]
    with session_factory() as s:
        row = s.get(AuthSession, auth.token_hash(token))
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        s.commit()
    assert secured.get("/events", headers=bearer(token)).status_code == 401


def test_lockout_after_five_failures(secured):
    for _ in range(5):
        assert sign_in(secured, "wrong").status_code == 401
    assert sign_in(secured).status_code == 429
    assert sign_in(secured, email="other@x.test").status_code == 401


def test_password_is_not_stored_in_clear(secured, session_factory):
    with session_factory() as s:
        assert PASSWORD not in s.query(User).one().password_hash


def test_it_needs_filter_organizers(client, session_factory):
    with session_factory() as s:
        s.add(
            ServiceRequest(
                url="https://r.test/1", title="R", platform="web", country="DE", lang="en",
                services=["app"], score=80, query="q", organizer_id=1,
            )
        )  # fmt: skip
        s.commit()

    def names(need):
        items = client.get("/organizers", params={"need": need}).json()["items"]
        return [i["name"] for i in items]

    assert names("poster") == names("design") == ["Berlin Sound"]
    assert names("website") == names("it") == ["Madrid Arte"]
    assert names("asked") == ["Berlin Sound"]
    assert client.get("/organizers", params={"need": "nope"}).status_code == 422
    assert client.get("/organizers/1").json()["request_url"] == "https://r.test/1"
