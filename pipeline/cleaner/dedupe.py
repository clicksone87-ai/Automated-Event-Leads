"""De-duplication within a run.

  1. Exact: same canonical URL (ignoring `www.`, case, tracking params, fragments).
  2. Fuzzy: same start date + same city and title similarity >= threshold
     (rapidfuzz token_sort_ratio on accent-folded titles with years removed).

When two records merge, the richer one wins and missing fields are filled from the other.
Cross-run duplicates are handled by the DB upsert (unique events.url).

TODO: fuzzy-match against recent DB events too (same organizer, +-1 day) to catch
      the same event listed on different platforms on different days.
"""

from __future__ import annotations

import re
from dataclasses import fields

from rapidfuzz import fuzz

from pipeline.cleaner.normalize import CleanEvent
from pipeline.textutils import canonical_url, fold

DEFAULT_THRESHOLD = 90
_RICHNESS_FIELDS = (
    "start_date",
    "end_date",
    "city",
    "venue",
    "description",
    "organizer_name",
    "organizer_url",
    "organizer_email",
)


def url_key(url: str) -> str:
    return canonical_url(url).replace("://www.", "://", 1).lower()


def title_key(title: str) -> str:
    text = re.sub(r"\b(19|20)\d{2}\b", " ", fold(title))
    return re.sub(r"[^\w]+", " ", text).strip()


def _richness(event: CleanEvent) -> int:
    return sum(bool(getattr(event, f)) for f in _RICHNESS_FIELDS) + len(event.organizer_socials)


def merge(a: CleanEvent, b: CleanEvent) -> CleanEvent:
    """Keep the richer record; fill its empty fields from the other one."""
    primary, other = (a, b) if _richness(a) >= _richness(b) else (b, a)
    for f in fields(CleanEvent):
        if not getattr(primary, f.name) and getattr(other, f.name):
            setattr(primary, f.name, getattr(other, f.name))
    primary.organizer_socials = {**other.organizer_socials, **primary.organizer_socials}
    primary.date_tba = primary.start_date is None
    merged = primary.raw.setdefault("merged_urls", [])
    if other.url != primary.url and other.url not in merged:
        merged.append(other.url)
    return primary


def dedupe_events(
    events: list[CleanEvent], threshold: int = DEFAULT_THRESHOLD
) -> tuple[list[CleanEvent], int]:
    """Return (unique events, number of duplicates removed)."""
    duplicates = 0

    by_url: dict[str, CleanEvent] = {}
    for event in events:
        key = url_key(event.url)
        if key in by_url:
            by_url[key] = merge(by_url[key], event)
            duplicates += 1
        else:
            by_url[key] = event

    result: list[CleanEvent] = []
    buckets: dict[tuple, list[CleanEvent]] = {}
    for event in by_url.values():
        if event.start_date is None or not event.city:
            result.append(event)  # not enough signal for fuzzy matching
            continue
        bucket = buckets.setdefault((event.start_date, fold(event.city)), [])
        key = title_key(event.title)
        for i, existing in enumerate(bucket):
            if fuzz.token_sort_ratio(key, title_key(existing.title)) >= threshold:
                bucket[i] = merge(existing, event)
                duplicates += 1
                break
        else:
            bucket.append(event)

    for bucket in buckets.values():
        result.extend(bucket)
    return result, duplicates
