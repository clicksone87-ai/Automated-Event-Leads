"""UAE: generic business emails only, from every source; other countries untouched."""

from __future__ import annotations

import dataclasses

import httpx
import pytest
from sqlalchemy import text

from pipeline.cleaner.normalize import CleanEvent
from pipeline.collectors.base import HttpFetcher
from pipeline.db.models import Event, Organizer, ServiceRequest
from pipeline.db.repository import upsert_event, upsert_organizer
from pipeline.enricher.contacts import ContactFinder, ContactResult
from pipeline.enricher.organizer import OrganizerEnricher
from pipeline.it_requests import find_requests
from pipeline.outreach.gmail_drafts import CONSENT_COUNTRIES, CONSENT_TLDS
from pipeline.privacy import REDACTED, allowed_emails, is_generic_email, redact
from pipeline.run import RunStats, find_contacts

GENERIC, NAMED = "info@expo.ae", "fatima.hassan@expo.ae"


@pytest.mark.parametrize(
    "email",
    [
        "info@x.ae", "Contact@x.ae", "hello@x.com", "sales@x.ae", "info.dubai@x.ae",
        "sales-uae@x.ae", "events2027@x.ae", "customer.service@x.ae", "info@gmail.com",
    ],
)  # fmt: skip
def test_generic(email):
    assert is_generic_email(email)


@pytest.mark.parametrize(
    "email",
    [
        "fatima@x.ae", "f.hassan@x.ae", "fatima.sales@x.ae", "sales.fatima@x.ae",
        "info+fatima@x.ae", "informationfatima@x.ae", "dubai@x.ae", "ali2027@gmail.com",
        "salesé@x.ae", "فاطمة@x.ae", "123@x.ae", "info", "",
    ],
)  # fmt: skip
def test_not_generic(email):
    assert not is_generic_email(email)


def http_for(handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return HttpFetcher(client=client, delay=0, respect_robots=False)


def clean(country, email=None, **kw):
    return CleanEvent(
        source="web_search", url=f"https://expo.ae/{country}", title="Expo", country=country,
        region="r", keyword="k", lang="en", organizer_name="Expo", organizer_email=email, **kw,
    )  # fmt: skip


@pytest.mark.parametrize(("country", "kept"), [("AE", []), ("GB", [NAMED]), ("DE", [NAMED])])
def test_event_source_email(session_factory, country, kept):
    with session_factory() as s:
        assert upsert_organizer(s, clean(country, NAMED)).emails == kept
        org = upsert_organizer(s, clean(country, GENERIC))
        assert org.emails == [*kept, GENERIC]


@pytest.mark.parametrize("country", ["AE", "GB"])
def test_page_jsonld_email(session_factory, country, today):
    page = (
        '<script type="application/ld+json">{"@type":"Event","organizer":'
        f'{{"name":"Expo","email":"{NAMED}"}}}}</script>'
    )
    event = clean(country)
    event.organizer_name = None
    OrganizerEnricher(http_for(lambda r: httpx.Response(200, text=page))).enrich(
        [event], today=today
    )
    assert event.organizer_email == NAMED
    with session_factory() as s:
        assert upsert_organizer(s, event).emails == ([] if country == "AE" else [NAMED])


@pytest.mark.parametrize("source", ["website", "hunter"])
@pytest.mark.parametrize("country", ["AE", "GB"])
def test_contact_lookup(session_factory, country, source):
    def handler(request):
        if request.url.host == "api.hunter.io":
            emails = [{"value": e, "confidence": 90} for e in (NAMED, GENERIC)]
            return httpx.Response(200, json={"data": {"emails": emails}})
        return httpx.Response(200, text=f"{NAMED} {GENERIC}" if source == "website" else "x")

    with session_factory() as s:
        org = upsert_organizer(s, clean(country, organizer_url="https://expo.ae"))
        s.commit()
        find_contacts(s, ContactFinder(http_for(handler), hunter_key="k"), {org.id}, RunStats(), 5)
        s.commit()
        assert set(org.emails) == ({GENERIC} if country == "AE" else {GENERIC, NAMED})


def test_contact_count_ignores_rejected_emails(session_factory):
    class Finder:
        def find(self, website):
            return ContactResult(emails=[NAMED])

    stats = RunStats()
    with session_factory() as s:
        org = upsert_organizer(s, clean("AE", organizer_url="https://expo.ae"))
        s.commit()
        find_contacts(s, Finder(), {org.id}, stats, 5)
        assert org.emails == [] and stats.contacts_found == 0


@pytest.mark.parametrize(
    ("country", "body", "expected"),
    [
        ("AE", NAMED, None),
        ("AE", f"{NAMED} {GENERIC}", GENERIC),
        ("GB", NAMED, NAMED),
    ],
)
def test_it_request_contact_and_text(settings, session_factory, today, country, body, expected):
    settings = dataclasses.replace(settings, serper_key="k", search_providers=("serper",))
    hit = {
        "title": "We need a website for our event", "link": "https://expo.ae/ask",
        "snippet": f"Write to {NAMED}",
    }  # fmt: skip

    def handler(request):
        if request.url.host == "google.serper.dev":
            return httpx.Response(200, json={"organic": [hit]})
        return httpx.Response(200, text=body)

    with session_factory() as s:
        find_requests(
            s, settings, http_for(handler), [("q", country, "en")], today=today, run_id=None,
            errors=[],
        )  # fmt: skip
        row = s.query(ServiceRequest).one()
        assert row.contact_email == expected
        assert row.organizer.emails == ([expected] if expected else [])
        assert (NAMED in row.snippet) is (country != "AE")


@pytest.mark.parametrize("country", ["AE", "GB"])
def test_event_text_and_raw(session_factory, country):
    event = clean(
        country, description=f"Ask {NAMED} or {GENERIC}.", raw={"a": [NAMED], "b": {"c": NAMED}}
    )
    with session_factory() as s:
        for _ in range(2):  # insert, then update
            row, _new = upsert_event(s, event, organizer_id=None, run_id=None)
            s.commit()
            assert GENERIC in row.description
            assert (NAMED in row.description) is (country != "AE")
            assert (NAMED in str(row.raw)) is (country != "AE")


def test_existing_emails_are_never_removed(session_factory):
    with session_factory() as s:
        org = upsert_organizer(s, clean("AE"))
        s.commit()
        s.execute(text("update organizers set emails = :e"), {"e": f'["{NAMED}"]'})
        s.commit()
        s.refresh(org)
        org.emails = [*org.emails, "ali@expo.ae", GENERIC]
        s.commit()
        assert org.emails == [NAMED, GENERIC]


def test_direct_save_cannot_bypass(session_factory):
    with session_factory() as s:
        s.add(Organizer(name="x", normalized_name="x", country="AE", emails=[NAMED], socials={}))
        s.add(
            ServiceRequest(
                url="u", title=f"Mail {NAMED}", platform="web", country="AE", lang="en",
                query="q", contact_email=NAMED, services=[],
            )
        )  # fmt: skip
        s.add(
            Event(
                source="x", url="https://e.ae", title=f"Expo {NAMED}", country="AE", region="r",
                keyword="k", lang="en", raw={},
            )
        )  # fmt: skip
        s.commit()
        row = s.query(ServiceRequest).one()
        assert s.query(Organizer).one().emails == []
        assert row.contact_email is None and REDACTED in row.title
        assert REDACTED in s.query(Event).one().title


def test_other_countries_pass_through():
    emails = [NAMED, "Odd Value", GENERIC]
    assert allowed_emails("GB", emails) == emails
    assert redact("GB", {"a": NAMED}) == {"a": NAMED}
    assert allowed_emails(None, emails) == emails


def test_uae_drafts_stay_blocked():
    assert "AE" in CONSENT_COUNTRIES and ".ae" in CONSENT_TLDS
