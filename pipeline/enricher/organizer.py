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
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from pipeline.cleaner.normalize import CleanEvent, parse_date
from pipeline.collectors.base import CollectorError, HttpFetcher, jsonld_events, parse_jsonld
from pipeline.enricher.contacts import normalize_phone, phones_from_html
from pipeline.enricher.date_text import date_from_page, date_from_snippet
from pipeline.textutils import classify_link, clean_text, fold, social_platform

log = logging.getLogger(__name__)

# Only explicit news markup: blogs and WordPress event pages often carry article tags too.
_NEWS_TYPES = frozenset({"NewsArticle", "ReportageNewsArticle", "NewsMediaOrganization"})
_VENUE = re.compile(
    r"\b(hotels?|arena|stadium|stadion|auditorium|convention cent(?:re|er)|"
    r"exhibition cent(?:re|er)|tickets?|ticketing|magazine|news|tourism|turismo|visit)\b"
)
_SHOW = re.compile(r"\b(20\d{2}|expo|show|festival|conference|congress|summit)\b")


def _not_an_organiser(site_name: str | None) -> bool:
    """Venues, ticket shops and media, unless the name is itself an event's."""
    name = fold(site_name or "")
    return bool(_VENUE.search(name)) and not _SHOW.search(name)


WEB_SOURCES = frozenset({"serpapi_web", "web_search"})
SOCIAL_SOURCES = frozenset({"social_search", "apify_facebook", "apify_instagram"})
_LEGAL_SUFFIX = re.compile(
    r"\b(gmbh|ag|ltd|llc|inc|s\.?l\.?u?|s\.?a\.?|sas|sarl|srl|s\.?r\.?l\.?|bv|ltda|e\.?v\.?|"
    r"co|company)\b\.?"
)


def organizer_key(name: str) -> str:
    """Normalised organiser identity: 'Sound Collective GmbH' -> 'sound collective'."""
    text = _LEGAL_SUFFIX.sub(" ", fold(name))
    return re.sub(r"[^\w]+", " ", text).strip()


_SHARE_LINK = re.compile(
    r"/share|sharer|sharing|/intent/|/status/|/p/|/reel/|/watch|/posts/|/hashtag/|/playlist",
    re.IGNORECASE,
)
_SKIP_TAGS = {"script", "style", "noscript", "template"}


def _visible_text(soup: BeautifulSoup, limit: int = 5000) -> str:
    parts: list[str] = []
    size = 0
    for node in soup.find_all(string=True):
        if node.parent is None or node.parent.name in _SKIP_TAGS or not (text := node.strip()):
            continue
        parts.append(text)
        size += len(text) + 1
        if size > limit:
            break
    return " ".join(parts)


@dataclass
class OrganizerInfo:
    name: str | None = None
    website: str | None = None
    profile_url: str | None = None
    socials: dict[str, str] = field(default_factory=dict)
    email: str | None = None
    phone: str | None = None
    start: str | None = None
    end: str | None = None
    site_name: str | None = None  # og:site_name
    is_news: bool = False  # the site owner reports on the event, and does not run it
    page_socials: dict[str, str] = field(default_factory=dict)
    text: str = ""  # visible opening text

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
            if isinstance(org.get("telephone"), str):
                info.phone = info.phone or normalize_phone(org["telephone"])

    soup = BeautifulSoup(html, "html.parser")
    info.is_news = any(
        t in _NEWS_TYPES
        for d in parse_jsonld(html)
        for t in _as_list(d.get("@type"))
        if isinstance(t, str)
    )
    if meta := soup.select_one('meta[property="og:site_name"]'):
        info.site_name = clean_text(meta.get("content"), 120)
    for a in soup.select("a[href]"):
        href = urljoin(page_url, str(a["href"]))
        if (platform := social_platform(href)) and not _SHARE_LINK.search(href):
            info.page_socials.setdefault(platform, href)
    info.text = _visible_text(soup)
    if not info.name:
        node = soup.select_one(
            '[itemprop="organizer"], [class*="organizer" i], [data-testid*="organizer" i]'
        )
        if node:
            name_node = node.select_one('[itemprop="name"]') or node
            info.name = clean_text(name_node.get_text(" ", strip=True), 120)
            for a in node.select("a[href]"):
                info.add_link(urljoin(page_url, str(a["href"])))
                if not info.phone and str(a["href"]).lower().startswith("tel:"):
                    info.phone = normalize_phone(str(a["href"])[4:])
    if not info.phone and (phones := phones_from_html(html)):
        info.phone = phones[0]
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
            if classify_link(event.url) == "social":  # never open social networks
                self._date_from_text(event, None, today)
                continue
            if len(self._cache) >= self.max_pages and event.url not in self._cache:
                break
            info = self._info(event.url)
            if not info:
                self._date_from_text(event, None, today)
                continue
            event.organizer_name = event.organizer_name or info.name
            event.organizer_url = event.organizer_url or info.website
            if event.source in WEB_SOURCES:
                # Found on a non-platform site: its owner is the best guess for the organiser.
                parts = urlsplit(event.url)
                blocked = info.is_news or _not_an_organiser(info.site_name)
                if not blocked:
                    event.organizer_name = event.organizer_name or info.site_name
                    event.organizer_url = event.organizer_url or f"{parts.scheme}://{parts.netloc}"
                    event.organizer_socials = {**info.page_socials, **event.organizer_socials}
            event.organizer_profile_url = event.organizer_profile_url or info.profile_url
            event.organizer_socials = {**info.socials, **event.organizer_socials}
            event.organizer_email = event.organizer_email or info.email
            event.organizer_phone = event.organizer_phone or info.phone
            if event.start_date is None and info.start:
                event.start_date = parse_date(info.start, today=today)
                event.end_date = parse_date(info.end, today=today) if event.start_date else None
                event.date_tba = event.start_date is None
            self._date_from_text(event, info, today)
            enriched += 1
        return enriched

    @staticmethod
    def _date_from_text(event: CleanEvent, info: OrganizerInfo | None, today: date) -> None:
        """Web results only: fill a missing or past date from the snippet, then the page."""
        if event.source not in WEB_SOURCES | SOCIAL_SOURCES or (
            event.start_date and event.start_date >= today
        ):
            return
        snippet = f"{event.title}. {event.description or ''}"
        found = date_from_snippet(snippet, today=today)
        if not found and info:
            found = date_from_page(info.text, today=today)
        if found:
            event.start_date, event.end_date = found
            event.date_tba = False
