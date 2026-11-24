"""Visit the event page -> organiser name, platform profile, own website, socials.

Extraction order:
  1. JSON-LD `Event.organizer` ({name, url, sameAs, email}); also fills missing start/end dates
  2. microdata / class-name heuristics (`[itemprop=organizer]`, `.organizer`, ...)

Links are classified (pipeline.textutils.classify_link) into socials, ticketing-platform
profiles and the organiser's own website.

TODO: per-platform extractors (Eventbrite organiser card, Meetup group, Sympla produtor).
TODO: follow the platform profile page to find the organiser's website when missing.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from pipeline.cleaner.normalize import CleanEvent, parse_date
from pipeline.collectors.base import CollectorError, HttpFetcher, jsonld_events
from pipeline.textutils import classify_link, clean_text, fold, social_platform

log = logging.getLogger(__name__)

_LEGAL_SUFFIX = re.compile(
    r"\b(gmbh|ag|ltd|llc|inc|s\.?l\.?u?|s\.?a\.?|sas|sarl|srl|s\.?r\.?l\.?|bv|ltda|e\.?v\.?|"
    r"co|company)\b\.?"
)


def organizer_key(name: str) -> str:
    """Normalised organiser identity: 'Sound Collective GmbH' -> 'sound collective'."""
    text = _LEGAL_SUFFIX.sub(" ", fold(name))
    return re.sub(r"[^\w]+", " ", text).strip()


@dataclass
class OrganizerInfo:
    name: str | None = None
    website: str | None = None
    profile_url: str | None = None
    socials: dict[str, str] = field(default_factory=dict)
    email: str | None = None
    start: str | None = None
    end: str | None = None

    def add_link(self, url: str | None) -> None:
        kind = classify_link(url)
        if kind == "social" and url:
            self.socials.setdefault(social_platform(url) or "other", url)
        elif kind == "platform":
            self.profile_url = self.profile_url or url
        elif kind == "website":
            self.website = self.website or url


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def extract_organizer(html: str, page_url: str) -> OrganizerInfo:
    info = OrganizerInfo()
    for event in jsonld_events(html):
        info.start = info.start or event.get("startDate")
        info.end = info.end or event.get("endDate")
        for org in _as_list(event.get("organizer")):
            if isinstance(org, str):
                info.name = info.name or clean_text(org, 300)
                continue
            if not isinstance(org, dict):
                continue
            info.name = info.name or clean_text(org.get("name"), 300)
            if org.get("url"):
                info.add_link(urljoin(page_url, str(org["url"])))
            for same_as in _as_list(org.get("sameAs")):
                info.add_link(str(same_as))
            if isinstance(org.get("email"), str):
                info.email = info.email or org["email"].removeprefix("mailto:").strip().lower()

    if not info.name:
        soup = BeautifulSoup(html, "html.parser")
        node = soup.select_one(
            '[itemprop="organizer"], [class*="organizer" i], [data-testid*="organizer" i]'
        )
        if node:
            name_node = node.select_one('[itemprop="name"]') or node
            info.name = clean_text(name_node.get_text(" ", strip=True), 120)
            for a in node.select("a[href]"):
                info.add_link(urljoin(page_url, str(a["href"])))
    return info


class OrganizerEnricher:
    """Fill organiser fields (and missing dates) on CleanEvents by fetching their pages."""

    def __init__(self, http: HttpFetcher, *, max_pages: int = 200) -> None:
        self.http = http
        self.max_pages = max_pages
        self._cache: dict[str, OrganizerInfo | None] = {}

    def _info(self, url: str) -> OrganizerInfo | None:
        if url not in self._cache:
            try:
                self._cache[url] = extract_organizer(self.http.get_html(url), url)
            except CollectorError as exc:
                log.info("enrich: %s", exc)
                self._cache[url] = None
        return self._cache[url]

    def enrich(self, events: list[CleanEvent], *, today: date | None = None) -> int:
        today = today or date.today()
        enriched = 0
        for event in events:
            if event.organizer_name and event.organizer_url and event.start_date:
                continue
            if len(self._cache) >= self.max_pages and event.url not in self._cache:
                break
            info = self._info(event.url)
            if not info:
                continue
            event.organizer_name = event.organizer_name or info.name
            event.organizer_url = event.organizer_url or info.website
            event.organizer_profile_url = event.organizer_profile_url or info.profile_url
            event.organizer_socials = {**info.socials, **event.organizer_socials}
            event.organizer_email = event.organizer_email or info.email
            if event.start_date is None and info.start:
                event.start_date = parse_date(info.start, today=today)
                event.end_date = parse_date(info.end, today=today) if event.start_date else None
                event.date_tba = event.start_date is None
            enriched += 1
        return enriched
