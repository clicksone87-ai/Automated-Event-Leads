"""HttpFetcher retries/backoff/robots + JSON-LD helpers. TODO: test the Playwright fallback."""

from __future__ import annotations

import httpx
import pytest

from pipeline.collectors.base import CollectorError, HttpFetcher, jsonld_events


def make_fetcher(handler, **kwargs) -> tuple[HttpFetcher, list[float]]:
    sleeps: list[float] = []
    fetcher = HttpFetcher(
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=sleeps.append,
        delay=0,
        **kwargs,
    )
    return fetcher, sleeps


def test_retries_then_succeeds():
    calls = iter([503, 429, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(next(calls), json={"ok": True})

    fetcher, sleeps = make_fetcher(handler, max_retries=3)
    assert fetcher.get_json("https://api.test/x") == {"ok": True}
    assert len(sleeps) == 2


def test_honours_retry_after():
    calls = iter([httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200)])
    fetcher, sleeps = make_fetcher(lambda r: next(calls))
    fetcher.request("GET", "https://api.test/x")
    assert sleeps == [7.0]


def test_gives_up_and_hides_query_string():
    fetcher, _ = make_fetcher(lambda r: httpx.Response(503), max_retries=2)
    with pytest.raises(CollectorError) as exc:
        fetcher.request("GET", "https://api.test/x?api_key=SECRET")
    assert "SECRET" not in str(exc.value)
    assert exc.value.status_code == 503


def test_client_errors_are_not_retried():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(404)

    fetcher, _ = make_fetcher(handler)
    with pytest.raises(CollectorError):
        fetcher.request("GET", "https://api.test/missing")
    assert len(calls) == 1


def test_robots_txt_is_respected():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
        return httpx.Response(200, text="<html>ok</html>")

    fetcher, _ = make_fetcher(handler)
    assert "ok" in fetcher.get_html("https://site.test/public")
    with pytest.raises(CollectorError, match="robots"):
        fetcher.get_html("https://site.test/private/page")


def test_jsonld_events_handles_graph_and_lists():
    html = """
    <script type="application/ld+json">{"@graph": [{"@type": "Organization"},
      {"@type": "MusicEvent", "name": "Gig"}]}</script>
    <script type="application/ld+json">[{"@type": ["Event"], "name": "Talk"}]</script>
    <script type="application/ld+json">not json</script>
    """
    assert sorted(e["name"] for e in jsonld_events(html)) == ["Gig", "Talk"]
