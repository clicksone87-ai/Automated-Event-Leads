"""Deterministic fake collector for local dev, docker compose and tests. No network.

Output is stable for a given (country, keyword, lang, today) and deliberately dirty so the
cleaner has work to do:
  * ~8% "TBA" dates, ~4% events from 2015 (must be rejected),
  * ~10% exact duplicates with tracking params, ~5% fuzzy duplicates (shouty title),
  * organisers recur across queries so "events per organizer" scoring is meaningful.

TODO: optionally emit organisers with no website/socials in bulk to stress the needs tagger.
"""

from __future__ import annotations

import random
import re
import zlib
from dataclasses import dataclass
from datetime import date, timedelta
from typing import ClassVar

from pipeline.cleaner.normalize import cities_for_country
from pipeline.collectors.base import Collector, HttpFetcher, RawEvent
from pipeline.settings import Settings

PREFIXES = ("Sound", "Tech", "Arte", "Pulse", "Nova", "Urban", "Studio", "Wave", "Fiesta", "Summit")
SUFFIXES = ("Collective", "Events", "Productions", "Week", "Club", "Society", "Lab", "Live")


def _seed(*parts: str) -> int:
    return zlib.crc32("|".join(parts).encode())


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


@dataclass(frozen=True)
class _MockOrganizer:
    name: str
    city: str
    website: str | None
    instagram: str | None
    email: str | None


class MockCollector(Collector):
    name: ClassVar[str] = "mock"

    def __init__(
        self, settings: Settings, http: HttpFetcher | None = None, today: date | None = None
    ) -> None:
        super().__init__(settings, http)
        self.today = today

    def _organizers(self, country: str) -> list[_MockOrganizer]:
        rng = random.Random(_seed("organizers", country))
        cities = [c.name for c in cities_for_country(country)[:4]] or [country]
        pool = []
        for _ in range(8):
            city = rng.choice(cities)
            name = f"{city} {rng.choice(PREFIXES)} {rng.choice(SUFFIXES)}"
            slug = _slug(name)
            has_site = rng.random() < 0.6
            pool.append(
                _MockOrganizer(
                    name=name,
                    city=city,
                    website=f"https://{slug}.example.org" if has_site else None,
                    instagram=f"https://instagram.com/{slug}" if rng.random() < 0.5 else None,
                    email=f"hello@{slug}.example.org" if has_site else None,
                )
            )
        return pool

    def fetch(self, country: str, keyword: str, lang: str) -> list[RawEvent]:
        today = self.today or date.today()
        rng = random.Random(_seed(country, keyword, lang, today.isoformat()))
        pool = self._organizers(country)
        events: list[RawEvent] = []
        for i in range(rng.randint(3, 6)):
            org = rng.choice(pool)
            start = today + timedelta(days=rng.randint(-30, 240))
            end = start + timedelta(days=rng.choice((0, 0, 0, 1, 2)))
            title = f"{org.city} {keyword.title()} {start.year}"
            url = (
                f"https://events.example.com/{country.lower()}/"
                f"{_slug(title)}-{_seed(title, str(i), org.name) % 100000}"
            )
            start_text: str | None = start.isoformat()
            end_text: str | None = end.isoformat()
            roll = rng.random()
            if roll < 0.08:
                start_text, end_text = "TBA", None
            elif roll < 0.12:
                start_text, end_text = "2015-05-01", "2015-05-02"

            event = RawEvent(
                source="mock",
                url=url,
                title=title,
                country=country,
                keyword=keyword,
                lang=lang,
                start=start_text,
                end=end_text,
                city=org.city,
                venue=f"{org.city} Hall {rng.randint(1, 9)}",
                description=f"Mock {keyword} in {org.city}.",
                source_id=f"mock-{country}-{i}",
                organizer_name=org.name,
                organizer_url=org.website,
                organizer_socials={"instagram": org.instagram} if org.instagram else {},
                organizer_email=org.email,
                raw={"mock": True},
            )
            events.append(event)

            if rng.random() < 0.10:  # exact duplicate, different tracking params
                events.append(_copy(event, url=f"{url}?utm_source=mock&utm_medium=feed"))
            if rng.random() < 0.05:  # fuzzy duplicate: other URL, same date/city
                events.append(_copy(event, url=f"{url}-alt", title=f"{title.upper()}!"))
        return events


def _copy(event: RawEvent, **changes: object) -> RawEvent:
    data = {f: getattr(event, f) for f in RawEvent.__slots__}
    data.update(changes)
    return RawEvent(**data)
