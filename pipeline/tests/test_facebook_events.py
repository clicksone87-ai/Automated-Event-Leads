"""Apify lookups of Facebook events already found. Payloads are hand-written."""

from __future__ import annotations

import dataclasses
import json

import httpx
import pytest

from pipeline.collectors.apify import ApifyFacebookCollector
from pipeline.collectors.base import CollectorError, HttpFetcher
from pipeline.db.models import Event, Organizer
from pipeline.enricher.facebook_events import enrich_facebook_events, facebook_event_id


@pytest.fixture
def seeded(session_factory):
    with session_factory() as s:
        for url in (
            "https://www.facebook.com/events/venue-x/food-fest/123456789",
            "https://www.facebook.com/events/987654321",
            "https://www.instagram.com/p/abc",
        ):
            s.add(
                Event(
                    source="social_search", url=url, title="E", country="GB", region="Europe",
                    keyword="k", lang="en", raw={},
                )
            )  # fmt: skip
        s.commit()
        yield s


def apify(settings, body, status=200):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(status, json=body)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    settings = dataclasses.replace(settings, apify_token="t")
    http = HttpFetcher(client=client, delay=0, max_retries=0)
    return ApifyFacebookCollector(settings, http), sent


ITEM = {
    "id": "123456789",
    "organizators": [
        {"name": "Eventbrite"},
        {"name": "Taste Ltd", "url": "https://facebook.com/t"},
    ],
    "location": {"city": "Dublin", "countryCode": "IE"},
    "utcStartDate": "2027-05-04T10:00:00.000Z",
    "usersGoing": 9,
}


def test_fills_organiser_city_and_date_once(settings, seeded, today):
    collector, sent = apify(settings, [ITEM])
    tried, orgs = enrich_facebook_events(seeded, collector, today=today, limit=5)
    assert (tried, len(orgs)) == (2, 1)
    assert [u["url"].rsplit("/", 1)[1] for u in sent[0]["startUrls"]] == ["123456789", "987654321"]
    event = seeded.query(Event).filter(Event.url.contains("123456789")).one()
    assert (event.city, event.country, str(event.start_date)) == ("Dublin", "IE", "2027-05-04")
    org = seeded.get(Organizer, event.organizer_id)
    assert (org.name, org.socials) == ("Taste Ltd", {"facebook": "https://facebook.com/t"})
    assert "usersGoing" not in json.dumps(event.raw)
    # nothing is paid for twice
    assert enrich_facebook_events(seeded, collector, today=today, limit=5) == (0, set())
    assert len(sent) == 1


def test_limit_and_no_call_without_events(settings, seeded, today):
    collector, sent = apify(settings, [])
    assert enrich_facebook_events(seeded, collector, today=today, limit=1)[0] == 1
    assert len(sent[0]["startUrls"]) == 1


@pytest.mark.parametrize(
    ("body", "status", "message"),
    [
        ([{"error": "no_items", "errorDescription": "Empty or private data"}], 200, "Empty or"),
        ({}, 403, "free credit"),
    ],
)
def test_apify_problems_are_reported_and_events_stay_pending(
    settings, seeded, today, body, status, message
):
    collector, _ = apify(settings, body, status)
    with pytest.raises(CollectorError, match=message):
        enrich_facebook_events(seeded, collector, today=today, limit=5)
    assert not any("apify_checked" in e.raw for e in seeded.query(Event))


def test_event_id():
    assert facebook_event_id("https://www.facebook.com/events/a/b/123456789/") == "123456789"
    assert facebook_event_id("https://www.facebook.com/events/explore") is None
