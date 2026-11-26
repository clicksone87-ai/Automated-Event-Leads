"""One web search over several providers, tried in SEARCH_PROVIDERS order.

A provider without a key is ignored. When one runs out of allowance or fails, the next is used.

Brave is off by default: it wants a card on file, and its site says storing results needs a custom
plan (https://brave.com/search/api/). Add it to SEARCH_PROVIDERS only once that is settled.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pipeline.budget import BudgetExceeded
from pipeline.collectors.base import CollectorError, HttpFetcher
from pipeline.settings import Settings
from pipeline.textutils import host_of

log = logging.getLogger(__name__)

SERPER_URL = "https://google.serper.dev/search"
SERPAPI_URL = "https://serpapi.com/search.json"
BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
_TAG = re.compile(r"<[^>]+>")


@dataclass(frozen=True, slots=True)
class Hit:
    title: str
    url: str
    snippet: str
    provider: str
    date: str | None = None


def _hit(provider: str, item: dict[str, Any], url: str, snippet: str) -> Hit | None:
    if not item.get("title") or not item.get(url):
        return None
    return Hit(
        title=_TAG.sub("", item["title"]),
        url=item[url],
        snippet=_TAG.sub("", item.get(snippet) or ""),
        provider=provider,
        date=item.get("date") or item.get("age"),
    )


def _redirect(url: str) -> bool:
    """Google's own redirect links hide the real address."""
    host = host_of(url) or ""
    return host == "google.com" or host.startswith("google.") or host.endswith(".google.com")


def _gl(country: str) -> str:
    return "uk" if country.upper() == "GB" else country.lower()


def _serper(http: HttpFetcher, key: str, q: str, lang: str, country: str, recent: bool):
    body = {"q": q, "gl": _gl(country), "hl": lang, "num": 10}
    if recent:
        body["tbs"] = "qdr:m6"
    response = http.request("POST", SERPER_URL, json=body, headers={"X-API-KEY": key})
    return [_hit("serper", r, "link", "snippet") for r in response.json().get("organic") or []]


def _serpapi(http: HttpFetcher, key: str, q: str, lang: str, country: str, recent: bool):
    params = {"engine": "google", "q": q, "hl": lang, "gl": _gl(country), "api_key": key}
    if recent:
        params["tbs"] = "qdr:m6"
    data = http.get_json(SERPAPI_URL, params=params)
    error = data.get("error")
    if error and "hasn't returned any results" not in error:
        raise CollectorError(f"serpapi: {error}")
    return [_hit("serpapi", r, "link", "snippet") for r in data.get("organic_results") or []]


def _brave(http: HttpFetcher, key: str, q: str, lang: str, country: str, recent: bool):
    params = {"q": q, "country": country.upper(), "search_lang": lang, "count": 20}
    if recent:
        params["freshness"] = "py"
    data = http.get_json(BRAVE_URL, params=params, headers={"X-Subscription-Token": key})
    results = (data.get("web") or {}).get("results") or []
    return [_hit("brave", r, "url", "description") for r in results]


PROVIDERS: dict[str, Callable[..., list[Hit | None]]] = {
    "serper": _serper,
    "serpapi": _serpapi,
    "brave": _brave,
}


def configured(settings: Settings) -> list[str]:
    unknown = set(settings.search_providers) - set(PROVIDERS)
    if unknown:
        raise ValueError(f"SEARCH_PROVIDERS: unknown {sorted(unknown)}")
    return [p for p in settings.search_providers if getattr(settings, f"{p}_key")]


def daily_capacity(settings: Settings) -> int:
    return sum(getattr(settings, f"{p}_daily_limit") for p in configured(settings))


class WebSearch:
    def __init__(self, settings: Settings, http: HttpFetcher) -> None:
        self.settings = settings
        self.http = http

    def search(self, q: str, *, lang: str, country: str, recent: bool = False) -> list[Hit]:
        error: Exception | None = None
        for name in configured(self.settings):
            key = getattr(self.settings, f"{name}_key")
            try:
                hits = PROVIDERS[name](self.http, key, q, lang, country, recent)
            except BudgetExceeded as exc:
                error = error or exc
            except (CollectorError, ValueError) as exc:
                log.warning("search: %s failed, trying the next provider: %s", name, exc)
                error = exc
            else:
                return [h for h in hits if h and not _redirect(h.url)]
        raise error or CollectorError("no search provider configured")
