"""Endpoint tests. TODO: property-based tests for filter combinations (hypothesis)."""

from __future__ import annotations

from datetime import date, timedelta


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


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
    detail = client.get(f"/organizers/{page['items'][0]['id']}").json()
    assert len(detail["events"]) == 2 and detail["lead"]["score"] == 80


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
