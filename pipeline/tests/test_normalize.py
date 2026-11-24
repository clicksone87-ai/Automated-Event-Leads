"""Cleaner: dates, TBA, geography. TODO: localized month names once supported."""

from __future__ import annotations

from datetime import date

import pytest

from pipeline.cleaner.normalize import normalize_event, parse_date, resolve_location
from pipeline.collectors.base import RawEvent
from pipeline.textutils import canonical_url

TODAY = date(2026, 11, 24)


def raw(**kw) -> RawEvent:
    base = {
        "source": "test",
        "url": "https://x.test/e/1",
        "title": "Test Fest",
        "country": "ES",
        "keyword": "fiesta",
        "lang": "es",
        "city": "Madrid",
    }
    return RawEvent(**{**base, **kw})


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2027-03-14", date(2027, 3, 14)),
        ("2027-03-14T20:00:00Z", date(2027, 3, 14)),
        ("14/03/2027", date(2027, 3, 14)),
        ("Dec 7", date(2026, 12, 7)),
        ("Jan 5", date(2027, 1, 5)),  # yearless date in the past -> next year
        ("TBA", None),
        ("Fecha por confirmar", None),
        ("", None),
        ("online", None),
    ],
)
def test_parse_date(text, expected):
    assert parse_date(text, today=TODAY) == expected


def test_us_dates_are_month_first():
    assert parse_date("03/14/2027", today=TODAY, dayfirst=False) == date(2027, 3, 14)


def test_rejects_start_before_2018():
    event, reason = normalize_event(raw(start="2015-05-01"), today=TODAY)
    assert event is None and reason == "start_before_2018"


def test_rejects_end_more_than_two_years_after_start():
    event, reason = normalize_event(raw(start="2027-01-01", end="2029-06-01"), today=TODAY)
    assert event is None and reason == "end_after_start_plus_2y"


def test_tba_flag_when_no_date():
    event, _ = normalize_event(raw(start="TBA"), today=TODAY)
    assert event and event.date_tba and event.start_date is None


def test_year_wrap_end_date():
    event, _ = normalize_event(raw(start="Dec 30", end="Jan 2"), today=TODAY)
    assert event and event.start_date == date(2026, 12, 30)
    assert event.end_date == date(2027, 1, 2)


def test_out_of_scope_country_rejected():
    event, reason = normalize_event(raw(city=None, country="JP"), today=TODAY)
    assert event is None and reason == "country_out_of_scope"


@pytest.mark.parametrize(
    ("city", "address", "hint", "expected"),
    [
        ("Valencia", None, "ES", ("Valencia", "ES")),
        ("Valencia", None, "VE", ("Valencia", "VE")),
        ("Munich", None, "DE", ("München", "DE")),
        (None, "Teatro Real, Munich, Germany", "ES", ("München", "DE")),
        ("Lisbon", None, "PT", ("Lisboa", "PT")),
        ("Unknown Town", None, "FR", ("Unknown Town", "FR")),
    ],
)
def test_resolve_location(city, address, hint, expected):
    assert resolve_location(city, address, hint) == expected


def test_region_and_canonical_url():
    event, _ = normalize_event(
        raw(url="HTTP://X.test/e/1/?utm_source=a&b=2#frag", start="2027-02-01"), today=TODAY
    )
    assert event and event.region == "Europe"
    assert event.url == "https://x.test/e/1?b=2"
    assert canonical_url("https://x.test/") == "https://x.test/"
