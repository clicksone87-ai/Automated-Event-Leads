"""serpapi_web, organiser fallback, draft country block, contact re-check, reply detection."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from typing import ClassVar

import httpx
import pytest

from pipeline.cleaner.normalize import CleanEvent
from pipeline.collectors.base import CollectorError, HttpFetcher
from pipeline.collectors.serpapi_google import SerpApiGoogleCollector
from pipeline.collectors.serpapi_web import SerpApiWebCollector
from pipeline.db.models import DraftReservation, Event, Lead, LeadStatus, Organizer
from pipeline.enricher.contacts import ContactResult
from pipeline.enricher.organizer import OrganizerEnricher
from pipeline.outreach.gmail_drafts import (
    Draft,
    GmailDrafter,
    create_drafts_for_leads,
    mark_replies,
)
from pipeline.run import RunStats, find_contacts


def http_for(handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return HttpFetcher(client=client, delay=0, respect_robots=False)


def test_serpapi_web_keeps_only_organiser_sites(settings):
    links = [
        "https://congreso.test/2027",
        "https://www.instagram.com/p/x/",
        "https://www.eventbrite.es/e/x-123456789",
        "https://10times.com/madrid",
        "https://congreso.test/programa.pdf",
    ]
    queries = []

    def handler(request):
        queries.append(request.url.params["q"])
        return httpx.Response(
            200, json={"organic_results": [{"title": "T", "link": x} for x in links]}
        )

    events = SerpApiWebCollector(settings, http_for(handler)).fetch("ES", "congreso", "es")
    assert [e.url for e in events] == ["https://congreso.test/2027"]
    assert events[0].city and events[0].city in queries[0]


def test_google_events_without_links_is_an_error_not_silence(settings):
    body = {"events_results": [{"title": "ASLAN", "event_token": "x"}]}
    collector = SerpApiGoogleCollector(settings, http_for(lambda r: httpx.Response(200, json=body)))
    with pytest.raises(CollectorError, match="no event links"):
        collector.fetch("ES", "congreso", "es")


def clean(source, url="https://congreso.test/2027"):
    return CleanEvent(
        source=source, url=url, title="T", country="ES", region="Europe", keyword="k", lang="es"
    )


def test_site_owner_is_the_fallback_organiser_for_web_results_only(today):
    page = '<meta property="og:site_name" content="Congreso SA">'
    http = http_for(lambda r: httpx.Response(200, text=page))
    web, other = clean("serpapi_web"), clean("reddit")
    OrganizerEnricher(http).enrich([web, other], today=today)
    assert (web.organizer_name, web.organizer_url) == ("Congreso SA", "https://congreso.test")
    assert other.organizer_name is None


def seed(session, name, country, email, **lead):
    org = Organizer(
        name=name, normalized_name=name, country=country, emails=[email], socials={},
        website="https://x.test",
    )  # fmt: skip
    org.events = [
        Event(
            source="t", url=f"https://x.test/{name}", title="E", country=country, region="Europe",
            keyword="k", lang="en", start_date=datetime(2030, 1, 1).date(),
        )
    ]  # fmt: skip
    org.lead = Lead(score=90, needs=[], **lead)
    session.add(org)
    session.commit()
    return org


class FakeDrafter:
    def __init__(self):
        self.to = []

    def create_draft(self, *, to, **_):
        self.to.append(to)
        return Draft("D", "T")


def test_draft_cap_is_shared_across_runs_and_resets_next_day(settings, session_factory, today):
    limited = dataclasses.replace(settings, daily_draft_limit=1, max_drafts_per_run=500)
    with session_factory() as session:
        for name in ("first", "second"):
            seed(session, name, "ES", f"{name}@example.test")
        drafter = FakeDrafter()
        assert create_drafts_for_leads(session, drafter, limited, today=today) == 1
        assert create_drafts_for_leads(session, drafter, limited, today=today) == 0
        previous = session.query(DraftReservation).one()
        previous.day -= timedelta(days=1)
        session.commit()
        assert create_drafts_for_leads(session, drafter, limited, today=today) == 1
        assert len(set(drafter.to)) == 2


def test_no_drafts_for_germany_and_austria(settings, session_factory, today):
    with session_factory() as s:
        seed(s, "es", "ES", "a@x.es")
        seed(s, "de", "DE", "a@x.com")
        seed(s, "at", "AT", "a@x.com")
        seed(s, "es2", "ES", "a@x.de")  # event abroad, German recipient
        drafter = FakeDrafter()
        assert create_drafts_for_leads(s, drafter, settings, today=today) == 1
        assert drafter.to == ["a@x.es"]


def test_events_that_have_started_before_today_are_skipped(
    settings, session_factory, today
):
    with session_factory() as session:
        past = seed(session, "past", "ES", "past@example.test")
        ongoing = seed(session, "ongoing", "ES", "ongoing@example.test")
        for org in (past, ongoing):
            org.events[0].start_date = today - timedelta(days=2)
        ongoing.events[0].end_date = today
        session.commit()
        drafter = FakeDrafter()
        assert create_drafts_for_leads(session, drafter, settings, today=today) == 0
        assert drafter.to == []


def test_contacts_rechecked_after_90_days(session_factory):
    class Finder:
        seen: ClassVar[list[str]] = []

        def find(self, website):
            self.seen.append(website)
            return ContactResult()

    with session_factory() as s:
        for name, age in (("fresh", 10), ("stale", 91)):
            org = seed(s, name, "ES", "a@x.es")
            org.website = f"https://{name}.test"
            org.contacts_checked_at = datetime.now(UTC) - timedelta(days=age)
        s.commit()
        find_contacts(s, Finder(), {1, 2}, RunStats(), 10)
        assert Finder.seen == ["https://stale.test"]


@pytest.mark.parametrize(
    ("labels", "sender", "start", "expected"),
    [
        (["INBOX"], "Org <info@org.test>", LeadStatus.CONTACTED, LeadStatus.REPLIED),
        (["SENT"], "me@studio.test", LeadStatus.CONTACTED, LeadStatus.CONTACTED),
        (["DRAFT"], "me@studio.test", LeadStatus.NEW, LeadStatus.NEW),
        (["INBOX"], "mailer-daemon@google.com", LeadStatus.CONTACTED, LeadStatus.CONTACTED),
        (["INBOX"], "Org <info@org.test>", LeadStatus.CLOSED, LeadStatus.CLOSED),
    ],
)
def test_reply_detection(settings, session_factory, labels, sender, start, expected):
    settings = dataclasses.replace(settings, gmail_sender="me@studio.test")

    def handler(request):
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "t"})
        assert request.method == "GET"
        headers = [{"name": "From", "value": sender}]
        return httpx.Response(
            200, json={"messages": [{"labelIds": labels, "payload": {"headers": headers}}]}
        )

    drafter = GmailDrafter(settings, client=httpx.Client(transport=httpx.MockTransport(handler)))
    with session_factory() as s:
        org = seed(s, "o", "ES", "a@x.es", status=start, gmail_thread_id="T")
        mark_replies(s, drafter)
        assert org.lead.status == expected


def test_deleted_thread_is_skipped(settings, session_factory):
    def handler(request):
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "t"})
        return httpx.Response(404)

    drafter = GmailDrafter(settings, client=httpx.Client(transport=httpx.MockTransport(handler)))
    with session_factory() as s:
        seed(s, "o", "ES", "a@x.es", gmail_thread_id="gone")
        assert mark_replies(s, drafter) == 0
