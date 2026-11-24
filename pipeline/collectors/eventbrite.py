"""Eventbrite: discovery through Google (SerpAPI `site:` query), details from the official API.

Eventbrite removed public event *search* from its API in 2020 and its Terms forbid
scraping, so we never crawl eventbrite.* search pages. Instead:
  1. SerpAPI Google search `site:eventbrite.<tld> <keyword> <country>` -> event URLs,
  2. extract the numeric event id from each URL,
  3. GET /v3/events/{id}/?expand=venue,organizer with our private token.

ToS: conditional (API only, no scraping). See docs/sources-and-terms.md.
TODO: verify the TLD map below against live Google results; add missing markets.
TODO: cache event ids already in the DB to avoid re-spending API calls.
"""

from __future__ import annotations

import logging
import re
from typing import Any, ClassVar

from pipeline.collectors.base import Collector, CollectorError, RawEvent
from pipeline.collectors.serpapi_google import google_organic
from pipeline.config import country_name

log = logging.getLogger(__name__)

API_URL = "https://www.eventbriteapi.com/v3"
EVENT_ID_RE = re.compile(r"eventbrite\.[a-z.]+/e/(?:[^/?#]*-)?(\d{9,})")
SITE_BY_COUNTRY = {
    "GB": "eventbrite.co.uk",
    "IE": "eventbrite.ie",
    "DE": "eventbrite.de",
    "ES": "eventbrite.es",
    "FR": "eventbrite.fr",
    "IT": "eventbrite.it",
    "NL": "eventbrite.nl",
    "CA": "eventbrite.ca",
    "MX": "eventbrite.com.mx",
    "BR": "eventbrite.com.br",
    "AR": "eventbrite.com.ar",
}


class EventbriteCollector(Collector):
    name: ClassVar[str] = "eventbrite"
    required_settings: ClassVar[tuple[str, ...]] = ("eventbrite_token", "serpapi_key")
    max_events: ClassVar[int] = 10

    def fetch(self, country: str, keyword: str, lang: str) -> list[RawEvent]:
        site = SITE_BY_COUNTRY.get(country, "eventbrite.com")
        results = google_organic(
            self.http,
            self.settings.serpapi_key,
            f"site:{site} {keyword} {country_name(country)}",
            lang=lang,
            country=country,
        )
        ids: list[str] = []
        for result in results:
            match = EVENT_ID_RE.search(result.get("link", ""))
            if match and match.group(1) not in ids:
                ids.append(match.group(1))

        events = []
        for event_id in ids[: self.max_events]:
            try:
                data = self.http.get_json(
                    f"{API_URL}/events/{event_id}/",
                    params={"expand": "venue,organizer"},
                    headers={"Authorization": f"Bearer {self.settings.eventbrite_token}"},
                )
            except CollectorError as exc:
                if exc.status_code == 404:  # event deleted / private
                    continue
                raise
            events.append(self.parse(data, country, keyword, lang))
        return events

    @staticmethod
    def parse(data: dict[str, Any], country: str, keyword: str, lang: str) -> RawEvent:
        venue = data.get("venue") or {}
        address = venue.get("address") or {}
        organizer = data.get("organizer") or {}
        socials = {
            platform: f"https://{host}/{handle}"
            for platform, host in (("x", "x.com"), ("facebook", "facebook.com"))
            if (handle := organizer.get("twitter" if platform == "x" else platform))
        }
        return RawEvent(
            source="eventbrite",
            source_id=str(data.get("id")),
            url=data["url"],
            title=(data.get("name") or {}).get("text") or "",
            country=address.get("country") or country,
            keyword=keyword,
            lang=lang,
            start=(data.get("start") or {}).get("local"),
            end=(data.get("end") or {}).get("local"),
            city=address.get("city"),
            address=address.get("localized_address_display"),
            venue=venue.get("name"),
            description=data.get("summary"),
            organizer_name=organizer.get("name"),
            organizer_url=organizer.get("website"),
            organizer_profile_url=organizer.get("url"),
            organizer_socials=socials,
            raw={"id": data.get("id"), "organizer_id": organizer.get("id")},
        )
