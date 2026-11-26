"""RawEvent -> CleanEvent: dates, country/city resolution, TBA flag, URL canonicalisation.

Rules:
  * start < 2018-01-01                      -> rejected ("start_before_2018")
  * end > start + 2 years                   -> rejected ("end_after_start_plus_2y")
  * end < start (e.g. "Dec 30 - Jan 2")     -> end year +1 if that gives a short event, else dropped
  * no parseable start / "TBA"-like text    -> kept with date_tba=True
  * dates without a year ("Dec 7")          -> nearest sensible year (not >60 days in the past)
  * country outside countries.yaml          -> rejected ("country_out_of_scope")

Cities come from `data/cities.csv`, a GeoNames subset (CC BY 4.0, https://www.geonames.org).
Rebuild it with the full cities15000 dump: `python -m pipeline.scripts.build_geonames`.

TODO: reject events starting > 3 years in the future (likely parse errors).
TODO: language-aware month names for dateutil ("7 de diciembre", "7. Dezember").
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from dateutil import parser as date_parser

from pipeline.config import load_countries
from pipeline.textutils import canonical_url, clean_text, fold

if TYPE_CHECKING:  # runtime import would be circular (collectors.mock uses this module)
    from pipeline.collectors.base import RawEvent

MIN_START_DATE = date(2018, 1, 1)
MAX_EVENT_SPAN = timedelta(days=730)
CITIES_CSV = Path(__file__).parent / "data" / "cities.csv"

TBA_RE = re.compile(
    r"\b(tba|tbd|tbc|to be (announced|confirmed|determined)|por confirmar|a confirmar|"
    r"a definir|por definir|à confirmer|a confirmer|à définir|da definire|da confermare|"
    r"noch offen|wird bekannt gegeben)\b",
    re.IGNORECASE,
)
YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")


@dataclass(slots=True)
class CleanEvent:
    source: str
    url: str
    title: str
    country: str
    region: str
    keyword: str
    lang: str
    start_date: date | None = None
    end_date: date | None = None
    date_tba: bool = False
    city: str | None = None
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


# -- dates --------------------------------------------------------------------------------


def parse_date(value: object, *, today: date, dayfirst: bool = True) -> date | None:
    """Best-effort date parsing. Returns None for empty/TBA/unparseable input."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text or TBA_RE.search(text):
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    try:
        parsed = date_parser.parse(
            text, fuzzy=True, dayfirst=dayfirst, default=datetime(today.year, 1, 1)
        ).date()
    except (ValueError, OverflowError):
        return None
    if not YEAR_RE.search(text) and parsed < today - timedelta(days=60):
        try:
            parsed = parsed.replace(year=parsed.year + 1)
        except ValueError:  # Feb 29
            parsed = parsed + timedelta(days=365)
    return parsed


# -- geography ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class City:
    name: str
    country: str
    population: int


@cache
def _city_index() -> dict[str, tuple[City, ...]]:
    index: dict[str, list[City]] = {}
    with CITIES_CSV.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            city = City(row["name"], row["country_code"], int(row["population"] or 0))
            names = {row["name"], row["ascii_name"], *row["alternate_names"].split("|")}
            for name in filter(None, names):
                bucket = index.setdefault(fold(name), [])
                if city not in bucket:
                    bucket.append(city)
    return {
        key: tuple(sorted(cities, key=lambda c: -c.population)) for key, cities in index.items()
    }


@cache
def _country_index() -> dict[str, str]:
    index: dict[str, str] = {}
    for code, country in load_countries().items():
        for name in (code, country.name, *country.aliases):
            index[fold(name)] = code
    return index


def cities_for_country(code: str) -> list[City]:
    seen = {c for cities in _city_index().values() for c in cities if c.country == code.upper()}
    return sorted(seen, key=lambda c: -c.population)


def lookup_city(name: str, country_hint: str | None = None) -> City | None:
    candidates = _city_index().get(fold(re.sub(r"\d+", "", name)), ())
    if not candidates:
        return None
    if country_hint:
        for city in candidates:
            if city.country == country_hint:
                return city
    return candidates[0]


def resolve_country(text: str | None) -> str | None:
    if not text:
        return None
    return _country_index().get(fold(text))


def resolve_location(
    city_text: str | None, address: str | None, country_hint: str | None
) -> tuple[str | None, str | None]:
    """Return (city, ISO2 country). Explicit city/address beats the query's country."""
    parts = [p.strip() for p in (address or "").split(",") if p.strip()]
    explicit_country = next((c for p in reversed(parts) if (c := resolve_country(p))), None)
    hint = explicit_country or (country_hint.upper() if country_hint else None)

    for candidate in [city_text, *reversed(parts)]:
        if candidate and (city := lookup_city(candidate, hint)):
            return city.name, explicit_country or city.country
    return clean_text(city_text, 200), hint


# -- event --------------------------------------------------------------------------------


def normalize_event(raw: RawEvent, *, today: date) -> tuple[CleanEvent | None, str | None]:
    """Return (event, None) or (None, rejection_reason)."""
    countries = load_countries()
    title = clean_text(raw.title, 500)
    if not title:
        return None, "missing_title"
    if not raw.url or not raw.url.lower().startswith(("http://", "https://")):
        return None, "missing_url"

    city, country = resolve_location(raw.city, raw.address, raw.country)
    if not country or country not in countries:
        return None, "country_out_of_scope"

    dayfirst = country != "US"
    start = parse_date(raw.start, today=today, dayfirst=dayfirst)
    end = parse_date(raw.end, today=today, dayfirst=dayfirst) if start else None

    if start and start < MIN_START_DATE:
        return None, "start_before_2018"
    if start and end and end < start:
        try:
            bumped: date | None = end.replace(year=end.year + 1)
        except ValueError:
            bumped = None
        end = bumped if bumped and bumped - start <= timedelta(days=60) else None
    if start and end and end - start > MAX_EVENT_SPAN:
        return None, "end_after_start_plus_2y"

    return (
        CleanEvent(
            source=raw.source,
            url=canonical_url(raw.url),
            title=title,
            country=country,
            region=countries[country].region,
            keyword=raw.keyword,
            lang=raw.lang,
            start_date=start,
            end_date=end,
            date_tba=start is None,
            city=city,
            venue=clean_text(raw.venue, 300),
            description=clean_text(raw.description, 5000),
            source_id=raw.source_id,
            organizer_name=clean_text(raw.organizer_name, 300),
            organizer_url=raw.organizer_url,
            organizer_profile_url=raw.organizer_profile_url,
            organizer_socials=dict(raw.organizer_socials),
            organizer_email=(raw.organizer_email or "").strip().lower() or None,
            organizer_phone=(raw.organizer_phone or "").strip() or None,
            raw=raw.raw,
        ),
        None,
    )


def normalize_events(
    raws: Iterable[RawEvent], *, today: date | None = None
) -> tuple[list[CleanEvent], Counter[str]]:
    today = today or date.today()
    clean: list[CleanEvent] = []
    rejected: Counter[str] = Counter()
    for raw in raws:
        event, reason = normalize_event(raw, today=today)
        if event:
            clean.append(event)
        else:
            rejected[reason or "unknown"] += 1
    return clean, rejected
