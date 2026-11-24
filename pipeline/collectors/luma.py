"""Luma: discovery through Google (SerpAPI `site:` query) + JSON-LD on each public event page.

Luma's API only covers calendars you own (Luma Plus), and there is no public discovery API.
Fetching public event pages is NOT APPROVED until legal review (docs/sources-and-terms.md),
so keep `luma` out of COLLECTORS in production. Page fetches respect robots.txt.

TODO: confirm Luma's current Terms allow this; if not, delete this collector.
TODO: Playwright fallback if JSON-LD disappears (HttpFetcher(browser_fallback=True)).
"""

from __future__ import annotations

import logging
import re
from typing import Any, ClassVar

from pipeline.collectors.base import Collector, CollectorError, RawEvent, jsonld_events
from pipeline.collectors.serpapi_google import google_organic
from pipeline.config import country_name

log = logging.getLogger(__name__)

EVENT_URL_RE = re.compile(r"^https://(?:www\.)?(?:lu\.ma|luma\.com)/[A-Za-z0-9-]+/?$")


def _first(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value


class LumaCollector(Collector):
    name: ClassVar[str] = "luma"
    required_settings: ClassVar[tuple[str, ...]] = ("serpapi_key",)
    max_pages: ClassVar[int] = 10

    def fetch(self, country: str, keyword: str, lang: str) -> list[RawEvent]:
        results = google_organic(
            self.http,
            self.settings.serpapi_key,
            f"(site:lu.ma OR site:luma.com) {keyword} {country_name(country)}",
            lang=lang,
            country=country,
        )
        links = [r["link"] for r in results if EVENT_URL_RE.match(r.get("link", ""))]
        events: list[RawEvent] = []
        for link in links[: self.max_pages]:
            try:
                html = self.http.get_html(link)
            except CollectorError as exc:
                log.info("luma: skip %s (%s)", link, exc)
                continue
            found = jsonld_events(html)
            if found:
                events.append(self.parse_jsonld(found[0], link, country, keyword, lang))
        return events

    @staticmethod
    def parse_jsonld(
        ev: dict[str, Any], url: str, country: str, keyword: str, lang: str
    ) -> RawEvent:
        location = _first(ev.get("location")) or {}
        address = location.get("address") if isinstance(location, dict) else None
        city = None
        address_text = None
        if isinstance(address, dict):
            city = address.get("addressLocality")
            address_text = ", ".join(
                str(address[k])
                for k in ("streetAddress", "addressLocality", "addressCountry")
                if isinstance(address.get(k), str)
            )
        elif isinstance(address, str):
            address_text = address
        organizer = _first(ev.get("organizer")) or {}
        if not isinstance(organizer, dict):
            organizer = {"name": str(organizer)}
        return RawEvent(
            source="luma",
            url=url,
            title=ev.get("name") or "",
            country=country,
            keyword=keyword,
            lang=lang,
            start=ev.get("startDate"),
            end=ev.get("endDate"),
            city=city,
            address=address_text or None,
            venue=location.get("name") if isinstance(location, dict) else None,
            description=(ev.get("description") or "")[:2000] or None,
            organizer_name=organizer.get("name"),
            organizer_url=organizer.get("url"),
            raw={"jsonld_type": ev.get("@type")},
        )
