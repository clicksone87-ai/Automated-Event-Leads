"""SerpAPI: Google Events engine (primary source) + plain Google search helper.

Docs: https://serpapi.com/google-events-api
One request = one search credit; pages of 10 results (`start` = 0, 10, ...).
`date.start_date` has no year ("Dec 7"); the cleaner infers it.

ToS: approved, see docs/sources-and-terms.md.
TODO: query per major city ("conference in Berlin") instead of per country for better recall.
TODO: record fixtures from a real response into tests/fixtures/serpapi_google_events.json.
"""

from __future__ import annotations

from typing import Any, ClassVar

from pipeline.collectors.base import Collector, CollectorError, HttpFetcher, RawEvent
from pipeline.config import country_name

SERPAPI_URL = "https://serpapi.com/search.json"
NO_RESULTS = "hasn't returned any results"
# Google's `gl` codes differ from ISO-3166 in a few places.
GL_OVERRIDES = {"GB": "uk"}


def gl_code(country: str) -> str:
    return GL_OVERRIDES.get(country.upper(), country.lower())


def google_organic(
    http: HttpFetcher, api_key: str, query: str, *, lang: str, country: str, num: int = 10
) -> list[dict[str, Any]]:
    """Plain Google results; used by eventbrite/luma for discovery via `site:` queries."""
    data = http.get_json(
        SERPAPI_URL,
        params={
            "engine": "google",
            "q": query,
            "hl": lang,
            "gl": gl_code(country),
            "num": num,
            "api_key": api_key,
        },
    )
    error = data.get("error")
    if error and NO_RESULTS not in error:
        raise CollectorError(f"serpapi: {error}")
    return data.get("organic_results") or []


class SerpApiGoogleCollector(Collector):
    name: ClassVar[str] = "serpapi_google"
    required_settings: ClassVar[tuple[str, ...]] = ("serpapi_key",)
    max_pages: ClassVar[int] = 2

    def fetch(self, country: str, keyword: str, lang: str) -> list[RawEvent]:
        query = f"{keyword} {country_name(country)}"
        events: list[RawEvent] = []
        for page in range(self.max_pages):
            data = self.http.get_json(
                SERPAPI_URL,
                params={
                    "engine": "google_events",
                    "q": query,
                    "hl": lang,
                    "gl": gl_code(country),
                    "start": page * 10,
                    "api_key": self.settings.serpapi_key,
                },
            )
            if error := data.get("error"):
                if NO_RESULTS in error:
                    break
                raise CollectorError(f"serpapi: {error}")
            results = data.get("events_results") or []
            events.extend(
                self.parse(item, country, keyword, lang)
                for item in results
                if item.get("link") and item.get("title")
            )
            if len(results) < 10:
                break
        return events

    @staticmethod
    def parse(item: dict[str, Any], country: str, keyword: str, lang: str) -> RawEvent:
        date_info = item.get("date") or {}
        address: list[str] = item.get("address") or []
        # address is typically ["Venue, Street", "City, Region/Country"]
        city = address[-1].split(",")[0].strip() if len(address) >= 2 else None
        return RawEvent(
            source="serpapi_google",
            url=item["link"],
            title=item["title"],
            country=country,
            keyword=keyword,
            lang=lang,
            start=date_info.get("start_date"),
            city=city,
            address=", ".join(address) or None,
            venue=(item.get("venue") or {}).get("name"),
            description=item.get("description"),
            raw={
                k: item.get(k) for k in ("title", "date", "address", "link", "ticket_info", "venue")
            },
        )
