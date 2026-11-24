"""Dedupe by URL and fuzzy (title, date, city). TODO: cross-run DB dedupe tests."""

from __future__ import annotations

from datetime import date

from pipeline.cleaner.dedupe import dedupe_events
from pipeline.cleaner.normalize import CleanEvent

D = date(2027, 3, 14)


def ev(url: str, title: str = "Berlin Jazz Festival 2027", city: str | None = "Berlin", **kw):
    return CleanEvent(
        source="t", url=url, title=title, country="DE", region="Europe", keyword="k",
        lang="de", start_date=kw.pop("start_date", D), city=city, **kw,
    )  # fmt: skip


def test_same_url_with_tracking_and_www_is_merged():
    events = [
        ev("https://www.x.test/a", organizer_name="Org"),
        ev("https://x.test/a/?utm_source=nl", venue="Hall 1"),
    ]
    unique, dupes = dedupe_events(events)
    assert dupes == 1 and len(unique) == 1
    assert unique[0].organizer_name == "Org" and unique[0].venue == "Hall 1"


def test_fuzzy_title_same_date_and_city_is_merged():
    unique, dupes = dedupe_events(
        [ev("https://a.test/1"), ev("https://b.test/2", title="BERLIN JAZZ FESTIVAL!")]
    )
    assert dupes == 1 and len(unique) == 1
    assert unique[0].raw["merged_urls"]


def test_different_city_or_date_is_kept():
    events = [
        ev("https://a.test/1"),
        ev("https://b.test/2", city="Hamburg"),
        ev("https://c.test/3", start_date=date(2027, 3, 15)),
        ev("https://d.test/4", title="Berlin Techno Night"),
    ]
    unique, dupes = dedupe_events(events)
    assert dupes == 0 and len(unique) == 4


def test_tba_events_only_deduped_by_url():
    unique, dupes = dedupe_events(
        [ev("https://a.test/1", start_date=None), ev("https://b.test/2", start_date=None)]
    )
    assert dupes == 0 and len(unique) == 2
