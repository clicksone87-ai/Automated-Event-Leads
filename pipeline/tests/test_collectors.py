"""Collector parsing against representative payloads + mock determinism.

TODO: replace the inline payloads with recorded fixtures (tests/fixtures/*.json) from
      real API responses once keys are available.
"""

from __future__ import annotations

import httpx

from pipeline.collectors.base import HttpFetcher
from pipeline.collectors.eventbrite import EVENT_ID_RE, EventbriteCollector
from pipeline.collectors.luma import LumaCollector
from pipeline.collectors.mock import MockCollector
from pipeline.collectors.reddit import RedditCollector
from pipeline.collectors.serpapi_google import SerpApiGoogleCollector


def test_mock_is_deterministic(settings, today):
    a = MockCollector(settings, today=today).fetch("DE", "Konferenz", "de")
    b = MockCollector(settings, today=today).fetch("DE", "Konferenz", "de")
    assert [e.url for e in a] == [e.url for e in b]
    assert len(a) >= 3 and all(e.country == "DE" for e in a)


def test_serpapi_google_events(settings):
    payload = {
        "events_results": [
            {
                "title": "Lisbon Design Week",
                "date": {"start_date": "Mar 14", "when": "Sat, Mar 14, 8 PM"},
                "address": ["LX Factory, R. Rodrigues de Faria 103", "Lisboa, Portugal"],
                "link": "https://example.pt/ldw",
                "venue": {"name": "LX Factory"},
            },
            {"title": "no link"},
        ]
    }
    http = HttpFetcher(
        client=httpx.Client(
            transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload))
        ),
        delay=0,
    )
    collector = SerpApiGoogleCollector(settings, http=http)
    events = collector.fetch("PT", "feira", "pt")
    assert len(events) == 1
    assert events[0].city == "Lisboa" and events[0].start == "Mar 14"
    assert events[0].venue == "LX Factory"


def test_reddit_prefers_external_link():
    post = {
        "name": "t3_abc",
        "title": "Free salsa party this Friday",
        "permalink": "/r/madrid/comments/abc/x/",
        "url_overridden_by_dest": "https://salsa.example.es/party",
        "selftext": "",
    }
    event = RedditCollector.parse(post, "ES", "fiesta", "es")
    assert event.url == "https://salsa.example.es/party"
    assert event.raw["permalink"].startswith("https://www.reddit.com/r/madrid")


def test_eventbrite_id_and_parse():
    url = "https://www.eventbrite.co.uk/e/london-design-meetup-tickets-123456789012?aff=x"
    assert EVENT_ID_RE.search(url).group(1) == "123456789012"
    data = {
        "id": "123456789012",
        "url": url,
        "name": {"text": "London Design Meetup"},
        "start": {"local": "2027-02-10T18:30:00"},
        "end": {"local": "2027-02-10T21:00:00"},
        "venue": {"name": "Hub", "address": {"city": "London", "country": "GB"}},
        "organizer": {"id": "1", "name": "Design Club", "website": "https://designclub.test",
                      "url": "https://www.eventbrite.co.uk/o/design-club-1", "twitter": "dc"},
    }  # fmt: skip
    event = EventbriteCollector.parse(data, "GB", "meetup", "en")
    assert event.organizer_name == "Design Club"
    assert event.organizer_url == "https://designclub.test"
    assert event.organizer_socials == {"x": "https://x.com/dc"}


def test_luma_jsonld():
    ev = {
        "@type": "Event",
        "name": "Founders Breakfast",
        "startDate": "2027-01-20T09:00:00-03:00",
        "location": {"@type": "Place", "name": "Café", "address": {
            "addressLocality": "São Paulo", "addressCountry": "BR"}},
        "organizer": [{"name": "SP Founders", "url": "https://spfounders.test"}],
    }  # fmt: skip
    event = LumaCollector.parse_jsonld(ev, "https://lu.ma/abc", "BR", "encontro", "pt")
    assert event.city == "São Paulo" and event.organizer_name == "SP Founders"
