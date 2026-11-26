"""Apollo company facts: off by default, capped, organisations only. No network."""

from __future__ import annotations

import dataclasses
import logging
from datetime import timedelta

import httpx
import pytest

from pipeline.budget import ApiBudget, BudgetExceeded
from pipeline.collectors.base import CollectorError
from pipeline.db.models import ApiUsage, Event, Lead, Organizer, Run
from pipeline.enricher import apollo
from pipeline.outreach.do_not_contact import block
from pipeline.run import RunOptions, run_pipeline
from pipeline.scoring.needs_tagger import tag_needs
from pipeline.settings import get_settings

KEY = "secret-apollo-key"
FULL = {
    "primary_domain": "x.test", "name": "Expo", "industry": "retail", "country": "United Kingdom",
    "estimated_num_employees": 150, "phone": "+44 1", "raw_address": "1 Street",
    "annual_revenue": 5, "org_chart_root_people_ids": ["p1"], "facebook_url": "javascript:alert(1)",
    "linkedin_url": "https://www.linkedin.com/company/x", "twitter_url": "https://twitter.com/x",
    "technology_names": ["Experient", "Whova", "Grip", "Cloudflare", None],
}  # fmt: skip


@pytest.fixture
def on(settings):
    return dataclasses.replace(
        settings, apollo_key=KEY, apollo_daily_limit=5, apollo_monthly_limit=5
    )


def make(settings, answer, calls, session_factory=None):
    def handler(request):
        calls.append(request)
        result = answer(request) if callable(answer) else answer
        return (
            result
            if isinstance(result, httpx.Response)
            else httpx.Response(200, json={"organization": result})
        )

    budget = ApiBudget.from_settings(settings, session_factory) if session_factory else None
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    return apollo.make_http(settings, client=client, budget=budget)


def add(s, name="Expo", country="GB", website="https://x.test", score=70.0):
    org = Organizer(
        name=name, normalized_name=name.lower(), country=country, website=website, socials={},
        emails=[],
    )  # fmt: skip
    s.add(org)
    s.flush()
    s.add(Lead(organizer_id=org.id, score=score, needs=[]))
    s.commit()
    return org


def test_off_by_default(monkeypatch, session_factory):
    for name in ("APOLLO_DAILY_LIMIT", "APOLLO_MONTHLY_LIMIT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("APOLLO_KEY", KEY)
    settings = get_settings()
    assert not apollo.is_enabled(settings)
    with pytest.raises(BudgetExceeded):
        ApiBudget.from_settings(settings, session_factory).consume_url(apollo.URL)


@pytest.mark.parametrize("change", ["apollo_key", "apollo_daily_limit", "apollo_monthly_limit"])
def test_needs_key_and_both_limits(on, change):
    assert apollo.is_enabled(on)
    off = dataclasses.replace(on, **{change: "" if change == "apollo_key" else 0})
    assert not apollo.is_enabled(off)


def test_keeps_only_approved_company_facts(on, session_factory):
    calls = []
    with session_factory() as s:
        org = add(s)
        org.socials = {"linkedin": "https://linkedin.com/company/mine"}
        s.commit()
        assert apollo.enrich_companies(s, make(on, FULL, calls), KEY, limit=5) == (1, {org.id})
        assert org.company == {
            "source": "apollo", "industry": "retail", "employees": "51-200",
            "country": "United Kingdom", "tools": {"ticketing": ["Experient"], "app": ["Whova"]},
        }  # fmt: skip
        assert org.socials == {
            "linkedin": "https://linkedin.com/company/mine", "x": "https://twitter.com/x",
        }  # fmt: skip
        assert org.emails == [] and org.company_checked_at
    request = calls[0]
    assert (request.method, str(request.url)) == ("GET", f"{apollo.URL}?domain=x.test")
    assert request.headers["x-api-key"] == KEY


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0, None), (None, None), ("9", None), (True, None), (10, "1-10"), (11, "11-50"),
     (1000, "201-1000"), (1001, "1000+")],
)  # fmt: skip
def test_employee_range(value, expected):
    assert apollo.parse({"estimated_num_employees": value})["employees"] == expected


@pytest.mark.parametrize(
    "answer",
    [
        None,
        {"name": "no domain"},
        {"primary_domain": "other.test"},
        httpx.Response(404),
        httpx.Response(422),
    ],
)
def test_no_match_is_tried_once(on, session_factory, answer):
    calls = []
    with session_factory() as s:
        org = add(s)
        http = make(on, answer, calls)
        assert apollo.enrich_companies(s, http, KEY, limit=5) == (1, set())
        assert apollo.enrich_companies(s, http, KEY, limit=5) == (0, set())
        assert org.company is None and len(calls) == 1


@pytest.mark.parametrize("status", [302, 401, 403, 429, 500])
def test_refusal_stops_without_retry_or_leak(on, session_factory, caplog, status):
    calls = []
    answer = httpx.Response(status, headers={"location": "https://evil.test/"}, text="x")
    with session_factory() as s, caplog.at_level(logging.DEBUG):
        first = add(s, "A", website="https://a.test")
        add(s, "B", website="https://b.test")
        with pytest.raises(CollectorError) as err:
            apollo.enrich_companies(s, make(on, answer, calls), KEY, limit=5)
        assert len(calls) == 1 and first.company_checked_at is None
    assert calls[0].url.host == "api.apollo.io"
    assert KEY not in str(err.value) + caplog.text


def test_selection(on, session_factory):
    with session_factory() as s:
        best, good = add(s, "Best", score=90), add(s, "Good", website="https://g.test", score=60)
        add(s, "Low", score=59.9)
        add(s, "Dubai", country="AE", score=99)
        add(s, "Dubai site", website="https://x.ae", score=99)
        add(s, "None", website=None, score=99)
        add(s, "Social", website="https://facebook.com/x", score=99)
        add(s, "Blocked", website="https://no.test", score=99)
        block(s, ["no.test"])
        s.commit()
        assert apollo.pending(s, 10) == [best, good]
        assert apollo.pending(s, 1) == [best]


def test_shared_website_costs_one_credit(on, session_factory):
    calls = []
    with session_factory() as s:
        ids = {add(s, "A").id, add(s, "B").id}
        assert apollo.enrich_companies(s, make(on, FULL, calls), KEY, limit=5) == (1, ids)
    assert len(calls) == 1


def test_daily_cap_holds_and_progress_is_kept(on, session_factory):
    settings = dataclasses.replace(on, apollo_daily_limit=1)
    calls = []
    with session_factory() as s:
        a, b = add(s, "A", website="https://a.test"), add(s, "B", website="https://b.test")
        with pytest.raises(BudgetExceeded):
            apollo.enrich_companies(s, make(settings, None, calls, session_factory), KEY, limit=5)
        assert a.company_checked_at and not b.company_checked_at
        assert len(calls) == 1 and s.query(ApiUsage).one().calls == 1


def test_tools_lower_guesses_but_not_requests(session_factory, today):
    with session_factory() as s:
        org = add(s)
        s.add(
            Event(
                source="web_search", url="https://x.test/e", title="Expo", start_date=today,
                end_date=today + timedelta(days=4), country="GB", region="Europe", keyword="k",
                lang="en", organizer_id=org.id, raw={},
            )
        )  # fmt: skip
        s.commit()
        org.site_check = {"status": "ok", "tickets": False}
        before = tag_needs(org, org.events, today)
        assert {"app", "ticketing"} <= set(before)
        org.company = apollo.parse({})
        assert tag_needs(org, org.events, today) == before
        org.company = apollo.parse(FULL)
        assert not {"app", "ticketing"} & set(tag_needs(org, org.events, today))
        asked = tag_needs(org, org.events, today, ["app", "ticketing"])
        assert {"app", "ticketing"} <= set(asked)


# -- in a run -----------------------------------------------------------------------------


def run(settings, session_factory, today, names):
    opts = RunOptions(collectors=names, alerts=False, today=today)
    return run_pipeline(opts, settings=settings, session_factory=session_factory)


def use(monkeypatch, settings, answer, calls, session_factory):
    http = make(settings, answer, calls, session_factory)
    monkeypatch.setattr(apollo, "make_http", lambda *a, **k: http)


def test_run_enriches_and_rescores(on, session_factory, today, monkeypatch):
    calls = []
    use(monkeypatch, on, FULL, calls, session_factory)
    with session_factory() as s:
        add(s)
    stats = run(on, session_factory, today, ["apollo_companies"])
    assert (stats.companies_checked, stats.companies_matched, stats.errors) == (1, 1, [])
    with session_factory() as s:
        assert s.query(Organizer).one().company["industry"] == "retail"
        assert s.query(ApiUsage).one().provider == "apollo" and s.query(Run).count() == 1


@pytest.mark.parametrize("names", [["apollo_companies"], ["mock"]])
def test_run_makes_no_call_when_off_or_not_named(on, session_factory, today, monkeypatch, names):
    calls = []
    settings = on if names == ["mock"] else dataclasses.replace(on, apollo_daily_limit=0)
    use(monkeypatch, settings, FULL, calls, session_factory)
    with session_factory() as s:
        add(s)
    opts = RunOptions(
        collectors=names, alerts=False, today=today, enrich=False, contacts=False,
        max_queries=1, countries=["GB"],
    )  # fmt: skip
    run_pipeline(opts, settings=settings, session_factory=session_factory)
    assert calls == []


def test_apollo_failure_does_not_fail_the_run(on, session_factory, today, monkeypatch):
    calls = []
    use(monkeypatch, on, httpx.Response(401), calls, session_factory)
    with session_factory() as s:
        add(s)
    stats = run(on, session_factory, today, ["apollo_companies"])
    assert len(stats.errors) == 1 and "401" in stats.errors[0] and KEY not in stats.errors[0]
