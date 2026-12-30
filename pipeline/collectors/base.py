"""Collector interface plus the polite HTTP client every collector/enricher shares.

    Collector.fetch(country, keyword, lang) -> list[RawEvent]

`HttpFetcher` gives you:
  * a minimum delay (+ jitter) between requests,
  * retries with exponential backoff on network errors / 408 / 425 / 429 / 5xx
    (honouring `Retry-After`),
  * robots.txt checks for HTML page fetches (`get_html`),
  * an opt-in Playwright fallback for JS-only pages (install the `browser` extra).

Errors never include query strings, because query strings can carry API keys
(SerpAPI) and error text is stored in the `runs` table.

TODO: per-host rate limits (one shared fetcher crawling many organiser sites).
TODO: on-disk HTTP cache (hishel) to make re-runs and debugging cheaper.
"""

from __future__ import annotations

import json
import logging
import random
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, ClassVar
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from pipeline.budget import METERED_HOSTS, ApiBudget, BudgetExceeded
from pipeline.settings import Settings
from pipeline.textutils import strip_query

log = logging.getLogger(__name__)

RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
DEFAULT_USER_AGENT = "event-leads/0.1 (+https://example.com/bot)"


class CollectorError(Exception):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(slots=True)
class RawEvent:
    """An event as returned by a source, before any cleaning. Dates are raw strings."""

    source: str
    url: str
    title: str
    country: str  # ISO2 of the *query*; normalize may override from the address
    keyword: str
    lang: str
    start: str | None = None
    end: str | None = None
    city: str | None = None
    address: str | None = None
    venue: str | None = None
    description: str | None = None
    source_id: str | None = None
    organizer_name: str | None = None
    organizer_url: str | None = None
    organizer_profile_url: str | None = None
    organizer_socials: dict[str, str] = field(default_factory=dict)
    organizer_email: str | None = None
    organizer_phone: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After", "")
    return min(float(value), 120.0) if value.isdigit() else None


class HttpFetcher:
    def __init__(
        self,
        *,
        delay: float = 1.5,
        max_retries: int = 3,
        timeout: float = 20.0,
        user_agent: str = DEFAULT_USER_AGENT,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        respect_robots: bool = True,
        browser_fallback: bool = False,
        budget: ApiBudget | None = None,
    ) -> None:
        self.delay = delay
        self.max_retries = max_retries
        self.timeout = timeout
        self.user_agent = user_agent
        self.respect_robots = respect_robots
        self.browser_fallback = browser_fallback
        self.budget = budget
        self._client = client
        self._owns_client = client is None
        self._sleep = sleep
        self._last_request: float | None = None
        self._robots: dict[str, RobotFileParser | None] = {}

    @classmethod
    def from_settings(cls, settings: Settings, **overrides: Any) -> HttpFetcher:
        kwargs: dict[str, Any] = {
            "delay": settings.request_delay,
            "max_retries": settings.max_retries,
            "timeout": settings.request_timeout,
            "user_agent": settings.user_agent,
        }
        kwargs.update(overrides)
        return cls(**kwargs)

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                timeout=self.timeout,
                follow_redirects=True,
                headers={"User-Agent": self.user_agent},
            )
        return self._client

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self) -> HttpFetcher:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- core -------------------------------------------------------------------------------

    def _throttle(self) -> None:
        if self.delay <= 0:
            return
        if self._last_request is not None:
            wait = self.delay - (time.monotonic() - self._last_request)
            if wait > 0:
                self._sleep(wait + random.uniform(0, self.delay * 0.2))
        self._last_request = time.monotonic()

    def _backoff(self, attempt: int) -> float:
        return min(60.0, (2**attempt) * max(self.delay, 0.5)) + random.uniform(0, 0.5)

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        safe_url = strip_query(url)
        attempt = 0
        while True:
            if self.budget is not None:
                self.budget.consume_url(url)
            self._throttle()
            try:
                response = self.client.request(method, url, **kwargs)
            except httpx.TransportError as exc:
                if attempt >= self.max_retries:
                    raise CollectorError(
                        f"{method} {safe_url} failed after {attempt + 1} attempts: "
                        f"{type(exc).__name__}"
                    ) from exc
                wait = self._backoff(attempt)
            else:
                provider = METERED_HOSTS.get(urlsplit(url).hostname or "")
                depleted = (
                    provider == "serper"
                    and response.status_code == 400
                    and "not enough credits" in response.text.lower()
                )
                if (
                    self.budget
                    and provider
                    and (depleted or response.status_code in {401, 402, 403, 429})
                ):
                    delay = 900 if response.status_code == 429 else 86400
                    retry = response.headers.get("Retry-After", "")
                    with suppress(TypeError, ValueError, OverflowError):
                        delay = (
                            int(retry)
                            if retry.isdigit()
                            else (parsedate_to_datetime(retry) - datetime.now(UTC)).total_seconds()
                        )
                    self.budget.defer(provider, max(1, delay))
                    if response.status_code in {401, 403}:
                        raise CollectorError(
                            f"{provider}: HTTP {response.status_code}",
                            status_code=response.status_code,
                        )
                    raise BudgetExceeded(f"{provider}: paused after HTTP {response.status_code}")
                if response.status_code not in RETRYABLE_STATUS:
                    if response.is_error:
                        raise CollectorError(
                            f"{method} {safe_url} -> HTTP {response.status_code}",
                            status_code=response.status_code,
                        )
                    return response
                if attempt >= self.max_retries:
                    raise CollectorError(
                        f"{method} {safe_url} -> HTTP {response.status_code} "
                        f"after {attempt + 1} attempts",
                        status_code=response.status_code,
                    )
                wait = _retry_after(response) or self._backoff(attempt)
            attempt += 1
            log.debug("retry %d for %s %s in %.1fs", attempt, method, safe_url, wait)
            self._sleep(wait)

    def get_json(self, url: str, **kwargs: Any) -> Any:
        response = self.request("GET", url, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise CollectorError(f"GET {strip_query(url)} returned invalid JSON") from exc

    # -- html pages ---------------------------------------------------------------------------

    def allowed(self, url: str) -> bool:
        """robots.txt check. 4xx robots -> allow all, 5xx -> disallow all (RFC 9309)."""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            parser: RobotFileParser | None = RobotFileParser()
            try:
                self._throttle()
                resp = self.client.get(origin + "/robots.txt")
            except httpx.HTTPError:
                parser = None  # unreachable robots.txt: treat as no restrictions
            else:
                if resp.status_code >= 500:
                    parser.disallow_all = True
                elif resp.status_code >= 400:
                    parser.allow_all = True
                else:
                    parser.parse(resp.text.splitlines())
            self._robots[origin] = parser
        parser = self._robots[origin]
        return parser is None or parser.can_fetch(self.user_agent, url)

    def get_html(self, url: str) -> str:
        if self.respect_robots and not self.allowed(url):
            raise CollectorError(f"robots.txt disallows {strip_query(url)}")
        html = ""
        error: CollectorError | None = None
        try:
            html = self.request("GET", url, headers={"Accept": "text/html,*/*;q=0.8"}).text
        except CollectorError as exc:
            error = exc
        if self.browser_fallback and (error or looks_js_rendered(html)):
            rendered = render_with_playwright(url, self.user_agent, self.timeout)
            if rendered:
                return rendered
        if error:
            raise error
        return html


def looks_js_rendered(html: str) -> bool:
    """Heuristic: an app shell with almost no text. TODO: tune against real pages."""
    if not html:
        return True
    markers = ('id="__next"', 'id="root"', 'id="app"', "<noscript")
    text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    return len(text) < 400 and any(m in html for m in markers)


def render_with_playwright(url: str, user_agent: str, timeout: float) -> str | None:
    """Fallback only. Requires `uv sync --extra browser` + `playwright install chromium`."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        log.info("playwright not installed; no browser fallback for %s", strip_query(url))
        return None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                page = browser.new_page(user_agent=user_agent)
                page.goto(url, timeout=timeout * 1000, wait_until="networkidle")
                return page.content()
            finally:
                browser.close()
    except Exception as exc:  # playwright raises many error types; fallback must not crash
        log.warning("playwright failed for %s: %s", strip_query(url), exc)
        return None


# -- JSON-LD ------------------------------------------------------------------------------


def parse_jsonld(html: str) -> list[dict[str, Any]]:
    """All JSON-LD objects in a page, flattened (lists and @graph unrolled)."""
    out: list[dict[str, Any]] = []

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            out.append(node)
            if "@graph" in node:
                walk(node["@graph"])

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            walk(json.loads(tag.get_text() or "null"))
        except json.JSONDecodeError:
            continue
    return out


def jsonld_events(html: str) -> list[dict[str, Any]]:
    """JSON-LD objects whose @type is Event or a subtype (MusicEvent, BusinessEvent, ...)."""

    def is_event(value: Any) -> bool:
        types = value if isinstance(value, list) else [value]
        return any(isinstance(t, str) and t.endswith("Event") for t in types)

    return [d for d in parse_jsonld(html) if is_event(d.get("@type"))]


# -- collector interface ------------------------------------------------------------------


class Collector(ABC):
    """Base class for sources. Subclasses set `name`, `required_settings` and implement fetch.

    `fetch` should raise CollectorError (or let it propagate) on failure; the orchestrator
    counts it towards the error rate and carries on with the next query.
    """

    name: ClassVar[str]
    required_settings: ClassVar[tuple[str, ...]] = ()

    def __init__(self, settings: Settings, http: HttpFetcher | None = None) -> None:
        self.settings = settings
        self._http = http

    @property
    def http(self) -> HttpFetcher:
        if self._http is None:
            self._http = HttpFetcher.from_settings(self.settings)
        return self._http

    def missing_settings(self) -> list[str]:
        return [s for s in self.required_settings if not getattr(self.settings, s)]

    def is_configured(self) -> bool:
        return not self.missing_settings()

    @abstractmethod
    def fetch(self, country: str, keyword: str, lang: str) -> list[RawEvent]:
        """Return events for one (country ISO2, keyword, language) query."""

    def close(self) -> None:
        if self._http is not None:
            self._http.close()
