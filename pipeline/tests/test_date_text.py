"""Dates in free text. English cases are real search snippets."""

from __future__ import annotations

from datetime import date

import httpx
import pytest

from pipeline.cleaner.normalize import CleanEvent
from pipeline.collectors.base import HttpFetcher
from pipeline.collectors.serpapi_web import better_city
from pipeline.enricher.date_text import date_from_page, date_from_snippet
from pipeline.enricher.organizer import OrganizerEnricher


def d(m, day, y=2027):
    return date(y, m, day)


@pytest.mark.parametrize(
    ("text", "start", "end"),
    [
        ("From 12–15 May 2027, students", d(5, 12), d(5, 15)),
        ("Convention Centre on 2-3 March 2027.", d(3, 2), d(3, 3)),
        ("Start Date. July 12, 2027 - 7:00 AM ; End Date. July 15, 2027", d(7, 12), None),
        ("From May 12 to 15, 2027, Toronto", d(5, 12), d(5, 15)),
        ("Apr 14 — 18, 2027. The American", d(4, 14), d(4, 18)),
        ("will take place May 30 to June 1, 2027, in", d(5, 30), d(6, 1)),
        ("Jul 30 – Aug 1, 2027 VELD", d(7, 30), d(8, 1)),
        ("Dates: February 17 to February 28, 2027 Early Bird", d(2, 17), d(2, 28)),
        ("del 4 al 6 de mayo de 2027", d(5, 4), d(5, 6)),
        ("30 de abril al 2 de mayo de 2027", d(4, 30), d(5, 2)),
        ("5. Mai 2027 in Berlin", d(5, 5), None),
        ("12. bis 14. März 2027", d(3, 12), d(3, 14)),
        ("du 3 au 5 février 2027", d(2, 3), d(2, 5)),
        ("dal 7 al 9 settembre 2027", d(9, 7), d(9, 9)),
        ("10 a 12 de março de 2027", d(3, 10), d(3, 12)),
        ("30 Dec - 2 Jan 2027", d(12, 30, 2026), d(1, 2)),
        ("2027-06-09 09:00", d(6, 9), None),
    ],
)
def test_finds(text, start, end, today):
    assert date_from_snippet(text, today=today) == (start, end)


@pytest.mark.parametrize(
    "text",
    [
        "Registration deadline: January 4, 2027",
        "Early Bird Registration: 15 December 2026",
        "Conference, 3 March 2019",
        "Annual meeting 2027",
        "(Aug 1–3) fan club",
        "31 June 2027",
        "Shows: 3 March 2027, 9 July 2027, 2 October 2027",
    ],
)
def test_ignores(text, today):
    assert date_from_snippet(text, today=today) is None


def test_page_with_conflicting_dates_gives_nothing(today):
    assert date_from_page("3 March 2027 ... 9 April 2027", today=today) is None


def test_city_is_corrected_from_the_title():
    assert better_city("Toronto", "CA", "Trade Show - Vancouver 2027", None) == "Vancouver"
    assert better_city("Toronto", "CA", "Vancouver and Toronto tour", None) == "Toronto"
    assert better_city("Toronto", "CA", "Annual Meeting", None) == "Toronto"


def event(**kw):
    base = dict(
        source="serpapi_web", url="https://c.test/x", title="Expo", country="CA", region="r",
        keyword="k", lang="en", date_tba=True,
    )  # fmt: skip
    return CleanEvent(**{**base, **kw})


def enricher(status, page=""):
    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(status, text=page))
    )
    return OrganizerEnricher(HttpFetcher(client=client, delay=0, respect_robots=False))


def test_snippet_date_survives_a_blocked_page(today):
    e = event(description="On 2-3 March 2027.")
    enricher(403).enrich([e], today=today)
    assert (e.start_date, e.end_date, e.date_tba) == (d(3, 2), d(3, 3), False)


def test_stale_jsonld_is_replaced_and_socials_are_read(today):
    page = """<script type="application/ld+json">{"@type":"Event","startDate":"2025-03-01"}</script>
      <body><h1>Expo 4 March 2027</h1><a href="https://instagram.com/expo">ig</a>
      <a href="https://www.facebook.com/sharer/sharer.php?u=x">share</a>
      <a href="https://www.linkedin.com/shareArticle?url=x">share</a></body>"""
    e = event()
    enricher(200, page).enrich([e], today=today)
    assert e.start_date == d(3, 4)
    assert e.organizer_socials == {"instagram": "https://instagram.com/expo"}
