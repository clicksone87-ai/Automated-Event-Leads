"""Shared search, social and Apify collectors, IT requests. Payloads are hand-written."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime, timedelta
from unittest import mock

import httpx
import pytest

from pipeline.budget import ApiBudget, BudgetExceeded, Limit
from pipeline.cleaner.normalize import CleanEvent
from pipeline.collectors.apify import ApifyFacebookCollector, ApifyInstagramCollector
from pipeline.collectors.base import CollectorError, HttpFetcher
from pipeline.collectors.serpapi_web import is_roundup
from pipeline.collectors.web_search import parse_social
from pipeline.db.models import LeadStatus, ServiceRequest
from pipeline.enricher.organizer import OrganizerEnricher, _not_an_organiser
from pipeline.it_requests import build_request_queries, classify, find_requests, requester_name
from pipeline.run import (
    RunOptions,
    RunStats,
    build_queries,
    daily_slice,
    interleave,
    run_pipeline,
    score_organizers,
    search_shares,
)
from pipeline.scheduler import next_run
from pipeline.scoring.needs_tagger import tag_needs
from pipeline.search import Hit, WebSearch


def http_for(handler, **kw):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return HttpFetcher(client=client, delay=0, sleep=lambda _: None, **kw)


@pytest.fixture
def both(settings):
    return dataclasses.replace(
        settings, serper_key="a", serpapi_key="b", search_providers=("serper", "serpapi"),
        serper_daily_limit=25, serpapi_daily_limit=8,
    )  # fmt: skip


def serve(request):
    if request.url.host == "google.serper.dev":
        return httpx.Response(200, json={"organic": [{"title": "S", "link": "https://s.test"}]})
    return httpx.Response(200, json={"organic_results": [{"title": "P", "link": "https://p.test"}]})


def test_search_order_and_fallback(both, session_factory, today):
    find = lambda http: WebSearch(both, http).search("q", lang="en", country="GB")  # noqa: E731
    assert find(http_for(serve))[0].provider == "serper"

    def refuse(request):
        return httpx.Response(400) if request.url.host == "google.serper.dev" else serve(request)

    assert find(http_for(refuse))[0].provider == "serpapi"
    limits = {"serper": Limit(0, 0), "serpapi": Limit(1, 1)}
    http = http_for(serve, budget=ApiBudget(session_factory, limits, today=lambda: today))
    assert find(http)[0].provider == "serpapi"
    with pytest.raises(BudgetExceeded):
        find(http)


def test_no_search_key_is_an_error(settings):
    with pytest.raises(CollectorError):
        WebSearch(settings, http_for(serve)).search("q", lang="en", country="GB")


def test_lifetime_limit(session_factory, today):
    clock = [today]
    budget = ApiBudget(session_factory, {"serper": Limit(9, 99, 2)}, today=lambda: clock[0])
    budget.consume("serper")
    budget.consume("serper")
    clock[0] = today.replace(year=today.year + 1)
    with pytest.raises(BudgetExceeded, match="free calls"):
        budget.consume("serper")


@pytest.mark.parametrize(
    ("title", "roundup"),
    [
        ("Festivals in Amsterdam 2026/2027 – Full Calendar", True),
        ("73 festivals en Juillet 2027 | Agenda, billets", True),
        ("14 of the Best Marketing Events in the UK in 2027", True),
        ("Conferences in Warsaw July 2027", True),
        ("Machine Learning (ML) meetups in London 2026 / 2027", False),
        ("Dublin Tech Summit | May, 2027 | RDS Dublin", False),
        ("Annual Meeting of the ESA | Toronto, Canada", False),
        ("Festival We Love Green", False),
    ],
)
def test_roundups(title, roundup):
    assert is_roundup(title) is roundup


def test_google_redirects_are_dropped(both):
    hit = {"title": "x", "link": "https://www.google.com/goto?x=1"}
    http = http_for(lambda r: httpx.Response(200, json={"organic": [hit]}))
    assert WebSearch(both, http).search("q", lang="es", country="ES") == []


@pytest.mark.parametrize(
    ("head", "name"),
    [
        ('<meta property="article:published_time" content="2026">', "Expo Org"),
        ('<script type="application/ld+json">{"@type":"BlogPosting"}</script>', "Expo Org"),
        ('<script type="application/ld+json">{"@type":"NewsArticle"}</script>', None),
        ("", "Expo Org"),
    ],
)
def test_news_sites_are_not_organisers(head, name, today):
    page = f'<head>{head}<meta property="og:site_name" content="Expo Org"></head>'
    event = CleanEvent(
        source="web_search", url="https://x.test/e", title="E", country="ES", region="r",
        keyword="k", lang="es",
    )  # fmt: skip
    http = http_for(lambda r: httpx.Response(200, text=page), respect_robots=False)
    OrganizerEnricher(http).enrich([event], today=today)
    assert event.organizer_name == name


@pytest.mark.parametrize(
    ("site", "blocked"),
    [
        ("Avicii Arena", True),
        ("The Chancery Hotel Dublin", True),
        ("Metro Toronto Convention Centre", True),
        ("Hotel, Restaurant & Catering 2027", False),
        ("Veld Music Festival", False),
    ],
)
def test_venues_are_not_organisers(site, blocked):
    assert _not_an_organiser(site) is blocked


def test_shares_use_only_what_is_left(both, session_factory, today):
    limits = {"serper": Limit(10, 99, 99), "serpapi": Limit(8, 8)}
    budget = ApiBudget(session_factory, limits, today=lambda: today)
    for _ in range(8):
        budget.consume("serpapi")
    assert (budget.remaining("serper"), budget.remaining("serpapi")) == (10, 0)
    assert search_shares(both, budget) == {"web_search": 4, "social_search": 3, "it_requests": 3}


def test_requests_run_before_event_searches(both, session_factory, today):
    queries = []

    def handler(request):
        queries.append(json.loads(request.content)["q"])
        return httpx.Response(200, json={"organic": []})

    http = http_for(handler)
    with (
        mock.patch.object(HttpFetcher, "from_settings", lambda *a, **k: http),
        mock.patch("pipeline.collectors.web_search.query_city", return_value=("London", "London")),
    ):
        run_pipeline(
            RunOptions(
                collectors=["web_search", "it_requests"], countries=["GB"], max_queries=1,
                today=today, alerts=False,
            ),
            settings=both, session_factory=session_factory,
        )  # fmt: skip
    assert len(queries) == 2
    assert "London" in queries[1] and "London" not in queries[0]


def test_day_is_shared_and_spread_over_countries(both, today):
    only_serpapi = dataclasses.replace(both, serper_key="")
    assert search_shares(only_serpapi) == {"web_search": 3, "social_search": 2, "it_requests": 3}
    assert sum(search_shares(both).values()) == 33
    queries = interleave(build_queries(RunOptions()))
    assert len(set(queries)) == len(build_queries(RunOptions()))
    assert len({q.country for q in daily_slice(queries, 8, today)}) == 8


def social(url, title, snippet, today):
    return parse_social(
        Hit(title, url, snippet, "serper"), source="social_search", country="CA", city="Toronto",
        keyword="festival", lang="en", today=today,
    )  # fmt: skip


def test_facebook_and_instagram_hits(today):
    fb = social(
        "https://www.facebook.com/events/123456789/", "Food Fest | Facebook",
        "Event by Taste Toronto. May 4, 2027", today,
    )  # fmt: skip
    assert (fb.title, fb.organizer_name, fb.start) == ("Food Fest", "Taste Toronto", "2027-05-04")
    ig = social(
        "https://www.instagram.com/p/ABC/", "Taste Toronto (@tasteto) • Instagram photo",
        "Join us 4-6 May 2027!", today,
    )  # fmt: skip
    assert ig.organizer_socials == {"instagram": "https://www.instagram.com/tasteto/"}
    assert (ig.organizer_name, ig.end) == ("Taste Toronto", "2027-05-06")
    assert social("https://www.instagram.com/p/ABC/", "x", "no date", today) is None
    assert social("https://www.facebook.com/somepage", "x", "May 4, 2027", today) is None
    assert social("https://example.com/", "x", "May 4, 2027", today) is None


def test_enricher_never_opens_social_pages(today):
    def handler(request):
        raise AssertionError(f"fetched {request.url}")

    event = CleanEvent(
        source="social_search", url="https://www.facebook.com/events/123456789", title="Fest",
        country="CA", region="r", keyword="k", lang="en", description="May 4, 2027",
    )  # fmt: skip
    OrganizerEnricher(http_for(handler)).enrich([event], today=today)
    assert event.start_date.isoformat() == "2027-05-04"


def test_apify_caps_cost_and_never_retries(settings):
    settings = dataclasses.replace(settings, apify_token="t", apify_max_charge_usd=0.07)
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(503)

    collector = ApifyFacebookCollector(settings, http_for(handler, max_retries=0))
    with pytest.raises(CollectorError):
        collector.fetch("CA", "festival", "en")
    assert len(calls) == 1
    assert calls[0].url.params["maxTotalChargeUsd"] == "0.07"
    assert "token" not in str(calls[0].url)
    assert ApifyFacebookCollector(settings).http.max_retries == 0


def test_apify_parsing_keeps_only_event_facts(today):
    fb = ApifyFacebookCollector.parse(
        {
            "id": 1, "url": "https://facebook.com/events/1", "name": "Fest",
            "utcStartDate": "2027-05-04T10:00:00.000Z", "organizedBy": "Event by Taste",
            "location": {"city": "Toronto", "countryCode": "CA"}, "usersGoing": 9,
        }, "CA", "festival", "en",
    )  # fmt: skip
    assert (fb.organizer_name, fb.city, fb.raw) == ("Taste", "Toronto", {"id": 1})
    post = {
        "url": "https://instagram.com/p/x",
        "ownerUsername": "taste",
        "caption": "Fest\n4 May 2027",
    }
    parse = lambda p: ApifyInstagramCollector.parse(p, "CA", "Toronto", "f", "en", today)  # noqa: E731
    assert parse(post).title == "Fest"
    assert parse({**post, "caption": "nice day"}) is None


@pytest.mark.parametrize(
    ("title", "services"),
    [
        ("Looking for a web developer to build our conference website", ["website"]),
        ("RFP: event app for the 2027 summit, responses due by 1 March", ["app"]),
        ("Busco desarrollador web para un evento", ["website"]),
        ("Ausschreibung: Website für den Kongress", ["website"]),
        ("Appel d'offres site internet du festival", ["website"]),
        ("We need live streaming for our festival, plus a registration system",
         ["registration", "streaming"]),
        ("Looking for a branding and graphic design agency for our 2027 conference",
         ["graphic_design", "branding"]),
        ("We need motion graphics and presentation design for our summit",
         ["presentation_design", "motion_animation"]),
    ],
)  # fmt: skip
def test_classifier_accepts_requests(title, services, today):
    assert classify(title, "", "https://x.test", today=today).services == services


@pytest.mark.parametrize(
    "title",
    [
        "We build event websites. Looking for a quote? Hire us",
        "Top 10 event apps for your conference: tender tips",
        "Looking for a web developer, full-time, for our events team",
        "Looking for a photographer for my wedding",
        "Looking for a web developer for my bakery",
        "RFP: conference website 2019",
        "RFP event app",
        # real false positives from the first live run
        "Group sales and event management software for hotels. From RFP to final invoice",
        "Event RFP Tool Guide for Venues. Event management software has picked up many of",
        "Licitaciones: Helice es una plataforma SaaS de gestión de eventos, web y app",
        "Licitación: la app es una plataforma de eventos",
        "Build your event tech RFP in minutes. Choose registration, the event app, or the event",
    ],
)
def test_classifier_rejects_everything_else(title, today):
    assert classify(title, "", "https://x.test", today=today) is None
    assert classify("RFP event app 2027", "", "https://uk.indeed.com/x", today=today) is None


def test_real_request_from_first_live_run(today):
    snippet = (
        "The Town of Gilbert Finance & Management and Parks & Recreation Department issued an RFP "
        "for Recreation and Event Management Software to solicit proposals for ."
    )
    title = "event management Bids, RFP & Government Contracts"
    assert classify(title, snippet, "https://www.instantmarkets.com/q/x", today=today)


def test_requests_are_stored_once_and_status_survives(both, session_factory, today):
    hits = [
        {
            "title": "RFP issued: conference website",
            "link": "https://org.test/rfp",
            "snippet": "2027",
        },
        {"title": "Need a website for my event", "link": "https://facebook.com/groups/1/posts/2"},
        {"title": "Cats", "link": "https://cats.test"},
    ]
    opened = []

    def handler(request):
        if request.url.host == "google.serper.dev":
            return httpx.Response(200, json={"organic": hits})
        opened.append(request.url.host)
        return httpx.Response(200, text="write to info@org.test")

    queries = build_request_queries(["GB"], None, today=today, count=1)
    with session_factory() as s:
        run = lambda: find_requests(  # noqa: E731
            s, both, http_for(handler, respect_robots=False), queries, today=today, run_id=None,
            errors=[],
        )  # fmt: skip
        seen, new, asking = run()
        assert (seen, new, len(asking)) == (3, 2, 2)
        rows = {r.platform: r for r in s.query(ServiceRequest)}
        score_organizers(s, asking, today, RunStats())
        s.commit()
        web = rows["web"].organizer
        fb = rows["facebook"].organizer
        assert web.emails == ["info@org.test"]
        assert web.lead.needs == ["website"] and web.lead.score == rows["web"].score
        assert fb.lead is None  # no contact info -> no lead created
        web.lead.status = LeadStatus.REPLIED
        s.commit()
        assert run()[1:] == (0, asking)
        score_organizers(s, asking, today, RunStats())
        assert web.lead.status == LeadStatus.REPLIED
        assert fb.lead is None
    assert opened == ["org.test"]


def test_scheduler_time():
    now = datetime(2026, 11, 25, 1, 0, tzinfo=UTC)
    assert next_run(now, 2).day == 25
    assert next_run(now.replace(hour=2), 2).day == 26


def test_requester_name_and_app_need(today):
    row = ServiceRequest(title="Bids", snippet="The Town of Gilbert issued an RFP for software")
    assert requester_name(row) == "Town of Gilbert"
    row = ServiceRequest(title="Food Fest on Facebook: need a website", snippet="")
    assert requester_name(row) == "Food Fest"

    class Org:
        website, socials = "https://o.test", {}

    class Ev:
        url, start_date = "https://o.test/x", today + timedelta(days=200)
        end_date = today + timedelta(days=203)

    assert tag_needs(Org(), [Ev()], today) == ["app"]
    assert tag_needs(Org(), [Ev()], today, ["streaming"]) == ["app", "streaming"]
