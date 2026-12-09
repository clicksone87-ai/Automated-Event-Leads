"""UAE market: active, all cities covered, Arabic handled, other markets unchanged."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from pipeline.budget import ApiBudget, BudgetExceeded
from pipeline.cleaner.normalize import lookup_city, normalize_event, resolve_country
from pipeline.collectors.base import Collector, RawEvent
from pipeline.collectors.web_search import query_city, query_place
from pipeline.config import active_countries, load_countries, load_keywords, region_for
from pipeline.db.models import Event, Lead, Organizer
from pipeline.enricher.date_text import date_from_snippet
from pipeline.it_requests import build_request_queries, classify
from pipeline.outreach.gmail_drafts import create_drafts_for_leads, render_email
from pipeline.run import RunOptions, build_queries, daily_slice, interleave, run_pipeline
from pipeline.settings import get_settings

UAE = load_countries()["AE"]
OTHERS = [
    "GB",
    "IE",
    "DE",
    "AT",
    "CH",
    "FR",
    "BE",
    "NL",
    "LU",
    "ES",
    "PT",
    "IT",
    "PL",
    "CZ",
    "SE",
    "DK",
    "NO",
    "FI",
    "US",
    "CA",
    "MX",
    "BR",
    "AR",
    "CL",
    "CO",
    "PE",
    "UY",
    "EC",
    "PY",
    "BO",
    "VE",
]


def test_uae_is_active_and_every_other_market_is_kept():
    assert sorted(active_countries()) == sorted([*OTHERS, "AE", "SA"])
    assert region_for("AE") == "Middle East"
    assert region_for("SA") == "Middle East"
    queries = build_queries(RunOptions())
    assert len([q for q in queries if q.country not in ("AE", "SA")]) == 210
    assert len([q for q in queries if q.country == "AE"]) == 10
    assert len([q for q in queries if q.country == "SA"]) == 10


def test_full_rotation_reaches_uae_and_everything_else(today):
    queries = interleave(build_queries(RunOptions()))
    seen = set()
    for i in range(-(-len(queries) // 13) + 1):
        seen.update(daily_slice(queries, 13, today + timedelta(days=i)))
    assert seen == set(queries)


def test_one_pass_covers_every_uae_city(today):
    pairs = [(kw, lang) for lang in UAE.langs for kw in load_keywords()[lang]]
    assert {query_city("AE", kw, lang, today)[0] for kw, lang in pairs} == set(UAE.cities)
    moved = today + timedelta(days=27)
    assert query_city("AE", "conference", "en", moved) != query_city(
        "AE", "conference", "en", today
    )


def test_arabic_queries_use_arabic_city_names(today):
    city, place = query_city("AE", "مؤتمر", "ar", today)
    assert UAE.cities_ar[UAE.cities.index(city)] == place
    assert city.isascii() and not place.isascii()


@pytest.mark.parametrize("country", OTHERS)
def test_other_countries_search_the_same_city_as_before(country, today):
    place = query_place(country, today)
    assert query_city(country, "conference", "en", today) == (place, place)


@pytest.mark.parametrize("city", UAE.cities)
def test_uae_events_are_tagged_uae(city, today):
    assert lookup_city(city, "AE").country == "AE"
    raw = RawEvent(
        source="web_search", url="https://x.ae/e", title="Expo", country="AE", keyword="k",
        lang="ar", city=city,
    )  # fmt: skip
    event, reason = normalize_event(raw, today=today)
    assert reason is None and (event.country, event.region) == ("AE", "Middle East")


def test_country_names_resolve_to_uae():
    assert {resolve_country(n) for n in ("UAE", "United Arab Emirates", "الإمارات")} == {"AE"}


def test_arabic_dates(today):
    assert date_from_snippet("من 5 إلى 7 أبريل 2027", today=today) == (
        date(2027, 4, 5),
        date(2027, 4, 7),
    )
    assert date_from_snippet("12 مايو 2027", today=today) == (date(2027, 5, 12), None)


@pytest.mark.parametrize(
    ("text", "services"),
    [
        ("مطلوب مطور مواقع لتصميم موقع إلكتروني لفعالية في دبي", ["website"]),
        ("مناقصة تطوير تطبيق للمؤتمر 2027", ["app"]),
        ("نبحث عن شركة لتطوير تطبيق مؤتمر", ["app"]),
        ("نقدم تصميم موقع إلكتروني لكل معرض، مطلوب", None),
        ("مطلوب مصور لفعالية", None),
        ("وظائف: مطلوب مطور موقع إلكتروني معرض", None),
    ],
)
def test_arabic_requests(text, services, today):
    match = classify(text, "", "https://x.ae", today=today)
    assert (match.services if match else None) == services


def test_uae_request_queries_and_english_email_fallback(today):
    queries = build_request_queries(["AE"], None, today=today, count=10)
    assert {lang for _, _, lang in queries} == {"en", "ar"}
    subject, body = render_email(
        "ar", organizer_name="O", event_title="E", city="Dubai", start_date=None, needs=["app"],
        sender_name="S",
    )  # fmt: skip
    assert subject.startswith("Design support") and "an event app" in body


class FixedCollector(Collector):
    name = "fixed"

    def fetch(self, country, keyword, lang):
        return [
            RawEvent(
                source="web_search", url="https://expo.ae/2027", title="Expo", country=country,
                keyword=keyword, lang=lang, city="Dubai", start="2027-02-01",
                organizer_name="Expo LLC", organizer_url="https://expo.ae",
                organizer_email="info@expo.ae",
            )
        ]  # fmt: skip


class NoDrafter:
    def create_draft(self, **kwargs):
        raise AssertionError(f"drafted to {kwargs['to']}")


def test_uae_leads_are_stored_without_gmail_and_never_drafted(settings, session_factory, today):
    assert not settings.gmail_enabled
    stats = run_pipeline(
        RunOptions(
            countries=["AE"], max_queries=1, enrich=False, contacts=False, alerts=False,
            today=today,
        ),
        settings=settings, session_factory=session_factory, collectors=[FixedCollector(settings)],
    )  # fmt: skip
    assert stats.drafts_created == 0 and not stats.errors
    with session_factory() as s:
        event, org, lead = s.query(Event).one(), s.query(Organizer).one(), s.query(Lead).one()
        assert (event.country, event.region, event.city) == ("AE", "Middle East", "Dubai")
        assert (org.country, org.emails) == ("AE", ["info@expo.ae"])
        lead.score = 100
        s.commit()
        assert create_drafts_for_leads(s, NoDrafter(), settings, today=today) == 0
        org.country = "GB"  # an .ae address is blocked wherever the event is
        s.commit()
        assert create_drafts_for_leads(s, NoDrafter(), settings, today=today) == 0


def test_apify_is_off_unless_switched_on(monkeypatch, session_factory):
    monkeypatch.delenv("APIFY_DAILY_LIMIT", raising=False)
    settings = get_settings()
    assert settings.apify_daily_limit == 0
    with pytest.raises(BudgetExceeded):
        ApiBudget.from_settings(settings, session_factory).consume("apify")
