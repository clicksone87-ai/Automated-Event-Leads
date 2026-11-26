"""Event pages and social posts found through the shared web search (pipeline/search.py).

`social_search` reads only what the search engine shows about public Facebook events and
Instagram posts. It never opens Facebook or Instagram. See docs/sources-and-terms.md.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import ClassVar
from urllib.parse import urlsplit

from pipeline.cleaner.normalize import cities_for_country
from pipeline.collectors.base import Collector, RawEvent
from pipeline.collectors.serpapi_web import (
    ROTATION_DAYS,
    TOP_CITIES,
    better_city,
    is_listing,
    is_roundup,
)
from pipeline.config import country_name, load_countries, load_keywords
from pipeline.enricher.contacts import emails_from_text, phones_from_text
from pipeline.enricher.date_text import date_from_snippet
from pipeline.search import Hit, WebSearch, configured
from pipeline.textutils import classify_link, social_platform


def query_place(country: str, today: date) -> str:
    cities = cities_for_country(country)[:TOP_CITIES]
    if not cities:
        return country_name(country)
    return cities[today.toordinal() // ROTATION_DAYS % len(cities)].name


def query_city(country: str, keyword: str, lang: str, today: date) -> tuple[str, str]:
    """(city to store, city as written in the query)."""
    spec = load_countries().get(country)
    if spec is None or not spec.cities:
        place = query_place(country, today)
        return place, place
    pairs = [(ln, kw) for ln in spec.langs for kw in load_keywords().get(ln, ())]
    index = pairs.index((lang, keyword)) if (lang, keyword) in pairs else 0
    index = (index + today.toordinal() // ROTATION_DAYS) % len(spec.cities)
    city = spec.cities[index]
    return city, spec.cities_ar[index] if lang == "ar" and spec.cities_ar else city


def query_year(today: date) -> int:
    return (today + timedelta(days=90)).year


class _SearchCollector(Collector):
    def missing_settings(self) -> list[str]:
        return [] if configured(self.settings) else ["serper_key or serpapi_key"]

    def search(self, q: str, lang: str, country: str) -> list[Hit]:
        return WebSearch(self.settings, self.http).search(q, lang=lang, country=country)


class WebSearchCollector(_SearchCollector):
    name: ClassVar[str] = "web_search"

    def fetch(self, country: str, keyword: str, lang: str) -> list[RawEvent]:
        today = date.today()
        city, place = query_city(country, keyword, lang, today)
        hits = self.search(f"{keyword} {place} {query_year(today)}", lang, country)
        return [
            RawEvent(
                source=self.name,
                url=h.url,
                title=h.title,
                country=country,
                keyword=keyword,
                lang=lang,
                city=better_city(city, country, h.title, h.snippet),
                description=h.snippet or None,
                raw={"provider": h.provider},
            )
            for h in hits
            if classify_link(h.url) == "website"
            and not is_listing(h.url)
            and not is_roundup(h.title)
            and not urlsplit(h.url).path.lower().endswith(".pdf")
        ]


_FB_EVENT = re.compile(r"/events/(?:.*/)?\d{6,}")
_FB_HOST = re.compile(
    r"\b(?:event by|hosted by|evento de|evento di|veranstaltung von|"
    r"[ée]v[ée]nement (?:de|par))\s+([^.|·•\n]{2,80})",
    re.IGNORECASE,
)
_IG_POST = re.compile(r"^/(?:[\w.]+/)?(?:p|reel)/[\w-]+")
_IG_PROFILE = re.compile(r"^/([\w.]{2,30})/?$")
_IG_HANDLE = re.compile(r"\(@([\w.]{2,30})\)")
_IG_OWNER = re.compile(
    r"^(.{2,80}?)\s+(?:\(@[\w.]+\)|on Instagram|en Instagram|no Instagram|"
    r"auf Instagram|sur Instagram|su Instagram)"
)
_SUFFIX = re.compile(r"\s*[|•-]\s*(?:Facebook|Instagram[\w ]*)\s*$", re.IGNORECASE)


def parse_social(
    hit: Hit, *, source: str, country: str, city: str, keyword: str, lang: str, today: date
) -> RawEvent | None:
    """A social event, or None when the hit is not clearly one event.

    Instagram hits need an upcoming date, because most posts there are not announcements.
    """
    platform = social_platform(hit.url)
    path = urlsplit(hit.url).path
    found = date_from_snippet(f"{hit.title}. {hit.snippet}", today=today)
    organizer: str | None = None
    socials: dict[str, str] = {}
    if platform == "facebook":
        if not _FB_EVENT.search(path):
            return None
        if m := _FB_HOST.search(hit.snippet):
            organizer = m.group(1).strip()
    elif platform == "instagram":
        profile = _IG_PROFILE.match(path)
        if not found or not (_IG_POST.match(path) or profile):
            return None
        handle = _IG_HANDLE.search(hit.title) or profile
        if m := _IG_OWNER.match(hit.title):
            organizer = m.group(1).strip()
        if handle:
            organizer = organizer or handle.group(1)
            socials["instagram"] = f"https://www.instagram.com/{handle.group(1)}/"
    else:
        return None
    start, end = found or (None, None)
    emails = emails_from_text(hit.snippet)
    phones = phones_from_text(hit.snippet)
    return RawEvent(
        source=source,
        url=hit.url,
        title=_SUFFIX.sub("", hit.title),
        country=country,
        keyword=keyword,
        lang=lang,
        start=start.isoformat() if start else None,
        end=end.isoformat() if end else None,
        city=better_city(city, country, hit.title, hit.snippet),
        description=hit.snippet or None,
        organizer_name=organizer,
        organizer_socials=socials,
        organizer_email=emails[0] if emails else None,
        organizer_phone=phones[0] if phones else None,
        raw={"provider": hit.provider, "platform": platform},
    )


class SocialSearchCollector(_SearchCollector):
    name: ClassVar[str] = "social_search"

    def fetch(self, country: str, keyword: str, lang: str) -> list[RawEvent]:
        today = date.today()
        city, place = query_city(country, keyword, lang, today)
        sites = "(site:facebook.com/events OR site:instagram.com)"
        hits = self.search(f"{sites} {keyword} {place} {query_year(today)}", lang, country)
        parsed = (
            parse_social(
                h, source=self.name, country=country, city=city, keyword=keyword, lang=lang,
                today=today,
            )
            for h in hits
        )  # fmt: skip
        return [e for e in parsed if e]
