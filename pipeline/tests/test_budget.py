"""Free-tier caps and daily query rotation."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest

from pipeline.budget import ApiBudget, BudgetExceeded, Limit
from pipeline.collectors.base import HttpFetcher
from pipeline.collectors.serpapi_google import SerpApiGoogleCollector
from pipeline.enricher.contacts import ContactFinder
from pipeline.run import Query, RunOptions, RunStats, build_queries, collect
from pipeline.scheduler import sync_free_searches


def make_budget(session_factory, today, daily=2, monthly=3):
    clock = [today]
    limits = {"serpapi": Limit(daily, monthly), "hunter": Limit(daily, monthly)}
    return ApiBudget(session_factory, limits, today=lambda: clock[0]), clock


def make_http(handler, budget, **kw):
    return HttpFetcher(
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda _: None,
        delay=0,
        budget=budget,
        **kw,
    )


def test_daily_and_rolling_caps_persist(session_factory, today):
    budget, clock = make_budget(session_factory, today)
    budget.consume("serpapi")
    budget.consume("serpapi")
    again, _ = make_budget(session_factory, today)  # new process, same database
    with pytest.raises(BudgetExceeded, match="daily"):
        again.consume("serpapi")
    again.consume("hunter")  # providers are independent
    clock[0] = today + timedelta(days=30)
    budget.consume("serpapi")
    with pytest.raises(BudgetExceeded, match="31 days"):
        budget.consume("serpapi")
    clock[0] = today + timedelta(days=31)
    budget.consume("serpapi")


def test_zero_limit_blocks_every_call(session_factory, today):
    budget, _ = make_budget(session_factory, today, daily=0)
    with pytest.raises(BudgetExceeded):
        budget.consume("serpapi")


def test_provider_retry_deadline_survives_restart(session_factory, today):
    budget, _ = make_budget(session_factory, today)
    http = make_http(lambda _: httpx.Response(429, headers={"Retry-After": "7200"}), budget)
    with pytest.raises(BudgetExceeded, match="429"):
        http.request("GET", "https://serpapi.com/search")
    again, _ = make_budget(session_factory, today)
    assert again.remaining("serpapi") == 0
    assert again.remaining("hunter") == 2
    with pytest.raises(BudgetExceeded, match="retry deadline"):
        again.consume("serpapi")


def test_retries_count_and_other_hosts_are_free(session_factory, today):
    budget, _ = make_budget(session_factory, today)
    calls = []

    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(503 if request.url.host == "serpapi.com" else 200, json={})

    http = make_http(handler, budget, max_retries=5)
    with pytest.raises(BudgetExceeded):
        http.get_json("https://serpapi.com/search.json")
    assert calls.count("serpapi.com") == 2
    for _ in range(4):
        http.get_json("https://organiser.test/x")


def test_serper_credit_error_pauses_only_serper(session_factory):
    budget = ApiBudget(session_factory, {"serper": Limit(5, 5), "serpapi": Limit(5, 5)})
    http = make_http(lambda _: httpx.Response(400, json={"message": "Not enough credits"}), budget)
    with pytest.raises(BudgetExceeded, match="400"):
        http.request("POST", "https://google.serper.dev/search")
    assert budget.remaining("serper") == 0
    assert budget.remaining("serpapi") == 5


def test_free_balance_accounts_for_previous_billing_cycle(settings, session_factory, monkeypatch):
    budget = ApiBudget.from_settings(settings, session_factory)
    budget.consume("serpapi")
    balance = {
        "account_status": "Active",
        "plan_name": "Free Plan",
        "plan_searches_left": 2,
    }
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **kw: httpx.Response(200, request=httpx.Request("GET", url), json=balance),
    )
    assert sync_free_searches(settings, budget) == 3
    assert budget.remaining("serpapi") == 2
    balance["plan_searches_left"] = 0
    assert sync_free_searches(settings, budget) == 1
    assert budget.remaining("serpapi") == 0


def test_collect_stops_cleanly_when_budget_is_used(settings, session_factory, today):
    budget, _ = make_budget(session_factory, today)
    item = {"title": "Expo", "link": "https://expo.test"}
    http = make_http(lambda r: httpx.Response(200, json={"events_results": [item]}), budget)
    stats = RunStats()
    queries = [Query("DE", f"k{i}", "de") for i in range(5)]
    raws = collect([SerpApiGoogleCollector(settings, http)], queries, stats)
    assert len(raws) == 2 and stats.attempts == 2
    assert not stats.errors and stats.budget_stops == 1


def test_hunter_cap_defers_the_lookup(session_factory, today):
    budget, _ = make_budget(session_factory, today, daily=0)
    http = make_http(lambda r: httpx.Response(200, text="<p>hi</p>"), budget)
    http.respect_robots = False
    result = ContactFinder(http, hunter_key="k").find("https://org.test")
    assert result.deferred and not result.emails


def test_rotation_covers_every_query(today):
    opts = RunOptions(max_queries=8)
    everything = set(build_queries(RunOptions()))
    seen = set()
    for i in range(-(-len(everything) // 8) + 1):
        day = build_queries(opts, rotate_on=today + timedelta(days=i), step=8)
        assert len(day) == 8
        seen.update(day)
    assert seen == everything
