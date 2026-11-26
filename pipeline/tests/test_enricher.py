"""Organiser extraction + contact discovery. TODO: Hunter response fixture test."""

from __future__ import annotations

import httpx

from pipeline.collectors.base import HttpFetcher
from pipeline.enricher.contacts import (
    ContactFinder,
    emails_from_html,
    normalize_phone,
    phones_from_html,
    rank_emails,
)
from pipeline.enricher.organizer import extract_organizer, organizer_key

PAGE = """
<html><head><script type="application/ld+json">
{"@type": "Event", "name": "X", "startDate": "2027-05-01",
 "organizer": {"name": "Sound Collective GmbH", "url": "https://soundcollective.test",
               "sameAs": ["https://instagram.com/sc", "https://www.eventbrite.de/o/sc-1"]}}
</script></head><body></body></html>
"""


def test_extract_organizer_from_jsonld():
    info = extract_organizer(PAGE, "https://events.test/x")
    assert info.name == "Sound Collective GmbH"
    assert info.website == "https://soundcollective.test"
    assert info.socials == {"instagram": "https://instagram.com/sc"}
    assert info.profile_url == "https://www.eventbrite.de/o/sc-1"
    assert info.start == "2027-05-01"


def test_extract_organizer_html_fallback():
    html = '<div class="event-Organizer"><a href="https://org.test">Org Name</a></div>'
    info = extract_organizer(html, "https://events.test/x")
    assert info.name == "Org Name" and info.website == "https://org.test"


def test_organizer_key_strips_legal_suffixes_and_accents():
    assert organizer_key("Sound Collective GmbH") == organizer_key("sound  collective")
    assert organizer_key("Música Viva S.L.") == "musica viva"


def test_emails_from_html_filters_noise():
    html = """<a href="mailto:Info@Org.test?subject=hi">mail</a>
              <p>press@org.test logo@2x.png someone@sentry.io</p>"""
    assert emails_from_html(html) == ["info@org.test", "press@org.test"]


def test_rank_emails_prefers_same_domain_role_accounts():
    ranked = rank_emails(["jane@gmail.com", "maria@org.test", "info@org.test"], "org.test")
    assert ranked == ["info@org.test", "maria@org.test", "jane@gmail.com"]


def test_contact_finder_follows_contact_page():
    pages = {
        "/robots.txt": "",
        "/": '<a href="/kontakt">Kontakt</a>',
        "/kontakt": "Schreib uns: hallo@org.test",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=pages.get(request.url.path, ""))

    http = HttpFetcher(client=httpx.Client(transport=httpx.MockTransport(handler)), delay=0)
    result = ContactFinder(http).find("https://org.test/")
    assert result.emails == ["hallo@org.test"]
    assert result.contact_page == "https://org.test/kontakt"


def test_phones_extraction_and_normalization():
    html = """
    <a href="tel:+971 50 123 4567">Call</a>
    <a href="https://wa.me/447700900123">WhatsApp</a>
    <p>Event 2027-05-01 | Tel: +1 (416) 555-0199</p>
    """
    assert phones_from_html(html) == ["+971501234567", "+447700900123", "+14165550199"]
    assert normalize_phone("2027-05-01") is None
    assert normalize_phone("00000000") is None
