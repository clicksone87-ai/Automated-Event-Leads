"""Endpoint tests. TODO: property-based tests for filter combinations (hypothesis)."""

from __future__ import annotations

from datetime import date, timedelta

from pipeline.db.models import DoNotContact, Event, Organizer, Run


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_moved_events_leave_inbox_but_remain_in_overview(client, session_factory):
    with session_factory.begin() as session:
        session.get(Event, 1).moved_to_drafts_on = date.today()
    archived = client.get("/events", params={"moved_to_drafts": True}).json()
    assert [event["id"] for event in archived["items"]] == [1]
    assert client.get("/events", params={"moved_to_drafts": False}).json()["total"] == 2
    assert client.get("/events?upcoming_only=true").json()["total"] == 3
    assert client.get("/events/stats").json()["kpis"]["total_events"] == 4


def test_latest_run_and_contact_filters(client, session_factory):
    with session_factory.begin() as session:
        session.get(Run, 1).stats = {"events_new": 0, "events_updated": 4}
        org = session.get(Organizer, 2)
        org.phones = ["+34912345678"]
        org.emails = ["info@example.es"]
    kpis = client.get("/events/stats").json()["kpis"]
    assert (kpis["last_run_new"], kpis["last_run_updated"]) == (0, 4)
    assert client.get("/organizers?has_phone=true").json()["total"] == 1
    assert client.get("/organizers?has_phone=false").json()["total"] == 1
    assert client.get("/organizers?organizer_id=2").json()["items"][0]["name"] == "Madrid Arte"
    assert client.get("/organizers?organizer_id=2&has_phone=false").json()["total"] == 0
    assert client.get("/organizers?drafted=false").json()["total"] == 0
    client.patch("/leads/2", json={"status": "new"})
    assert client.get("/organizers?drafted=false").json()["total"] == 1
    client.patch("/leads/2", json={"status": "closed"})
    assert client.get("/organizers?drafted=false").json()["total"] == 0


def test_list_events_default_sort_and_nulls_last(client):
    data = client.get("/events").json()
    assert data["total"] == 4
    starts = [e["start_date"] for e in data["items"]]
    assert starts[-1] is None and starts[:-1] == sorted(starts[:-1])
    assert data["items"][0]["organizer_name"] == "Berlin Sound"


def test_event_filters(client):
    assert client.get("/events", params={"country": "de"}).json()["total"] == 2
    assert client.get("/events", params={"region": "South America"}).json()["total"] == 1
    assert client.get("/events", params={"keyword": "fiesta"}).json()["total"] == 1
    assert client.get("/events", params={"status": "contacted"}).json()["total"] == 1
    soon = (date.today() + timedelta(days=30)).isoformat()
    assert client.get("/events", params={"to": soon}).json()["total"] == 1
    assert client.get("/events", params={"from": soon}).json()["total"] == 2


def test_event_sort_by_score_desc(client):
    items = client.get("/events", params={"sort": "score", "order": "desc"}).json()["items"]
    assert [i["lead_score"] for i in items] == [80, 80, 40, None]


def test_invalid_sort_is_rejected(client):
    assert client.get("/events", params={"sort": "nope"}).status_code == 422


def test_stats(client):
    stats = client.get("/events/stats").json()
    assert stats["kpis"]["total_events"] == 4
    assert stats["kpis"]["upcoming_events"] == 3
    assert stats["kpis"]["organizers"] == 2
    assert stats["kpis"]["leads_by_status"]["new"] == 1
    assert stats["top_cities"][0] == {"city": "Berlin", "country": "DE", "count": 2}
    assert sum(m["count"] for m in stats["events_by_month"]) == 3
    assert stats["kpis"]["last_run_status"] == "success"


def test_facets(client):
    facets = client.get("/events/facets").json()
    assert facets["countries"] == ["BR", "DE", "ES"]
    assert "new" in facets["statuses"]


def test_organizers_list_and_detail(client):
    page = client.get("/organizers").json()
    assert [o["name"] for o in page["items"]] == ["Berlin Sound", "Madrid Arte"]
    assert page["items"][0]["event_count"] == 2
    assert client.get("/organizers", params={"has_email": True}).json()["total"] == 1
    assert client.get("/organizers", params={"has_contact": True}).json()["total"] == 1
    detail = client.get(f"/organizers/{page['items'][0]['id']}").json()
    assert len(detail["events"]) == 2 and detail["lead"]["score"] == 80
    assert detail["phones"] == []


def test_lead_history_includes_drafts_and_leads_without_upcoming_events(client, session_factory):
    with session_factory.begin() as session:
        session.get(Organizer, 1).lead.gmail_draft_id = "saved-draft"
        session.get(Event, 3).start_date = date.today() - timedelta(days=1)
        session.add(Organizer(name="No lead", normalized_name="no lead", country="GB"))

    page = client.get("/organizers", params={"has_lead": True}).json()
    assert page["total"] == 2
    assert [o["lead"]["id"] for o in page["items"]] == [1, 2]
    assert page["items"][1]["next_event_date"] is None
    assert client.get("/organizers", params={"has_lead": False}).json()["total"] == 1
    assert client.get("/organizers", params={"drafted": False}).json()["total"] == 0
    assert client.get("/organizers/countries").json() == ["DE", "ES", "GB"]
    assert client.get("/organizers/countries?has_lead=true").json() == ["DE", "ES"]


def test_patch_lead_status(client):
    lead = client.get("/leads", params={"status": "new"}).json()["items"][0]
    resp = client.patch(f"/leads/{lead['id']}", json={"status": "contacted", "notes": "sent"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "contacted" and body["contacted_at"] and body["notes"] == "sent"
    assert client.patch(f"/leads/{lead['id']}", json={}).status_code == 422
    assert client.patch(f"/leads/{lead['id']}", json={"status": "bogus"}).status_code == 422
    assert client.patch("/leads/9999", json={"status": "closed"}).status_code == 404


def test_api_token(client, monkeypatch):
    monkeypatch.setenv("API_TOKEN", "s3cret")
    assert client.get("/events").status_code == 401
    ok = client.get("/events", headers={"Authorization": "Bearer s3cret"})
    assert ok.status_code == 200
    assert client.get("/health").status_code == 200  # health stays open for probes


def test_do_not_contact_and_site_issues(client, session_factory):
    with session_factory() as s:
        org = s.query(Organizer).filter_by(name="Berlin Sound").one()
        org.site_check = {"status": "ok", "mobile": False}
        s.commit()
        path = f"/organizers/{org.id}"
    before = client.get(path).json()
    assert before["emails"] == ["info@bs.test"] and not before["do_not_contact"]
    assert before["site_issues"] == ["Website is not set up for phones"]

    body = client.patch(path, json={"do_not_contact": True}).json()
    assert body["do_not_contact"] and body["emails"] == []
    listed = {o["name"]: o for o in client.get("/organizers").json()["items"]}
    assert listed["Berlin Sound"]["do_not_contact"]
    assert not listed["Madrid Arte"]["do_not_contact"]

    body = client.patch(path, json={"do_not_contact": False}).json()
    assert body["emails"] == ["info@bs.test"] and not body["do_not_contact"]
    with session_factory() as s:
        assert s.query(DoNotContact).count() == 0
    assert client.patch("/organizers/9999", json={"do_not_contact": True}).status_code == 404
    assert client.patch(path, json={}).status_code == 422


def test_do_not_contact_needs_a_login(client, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    assert client.patch("/organizers/1", json={"do_not_contact": True}).status_code == 401
