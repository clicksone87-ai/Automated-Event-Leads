"""Tag what design work an organiser probably needs: poster / carousel / landing_page / website.

Rule-based for now (explainable, zero cost):
  * website       no own website (none, or only a social/linktree/ticketing profile)
  * landing_page  has upcoming events, but none hosted on their own domain
  * poster        an event starts within the next 120 days (promo window)
  * carousel      active on Instagram/TikTok, or runs recurring events (>= 2)

TODO: check the website itself (outdated design, no HTTPS, not mobile friendly) -> "website".
TODO: optional LLM classifier on event descriptions for finer-grained needs.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Protocol

from pipeline.textutils import classify_link, host_of

POSTER = "poster"
CAROUSEL = "carousel"
LANDING_PAGE = "landing_page"
WEBSITE = "website"
ALL_NEEDS = (POSTER, CAROUSEL, LANDING_PAGE, WEBSITE)

POSTER_WINDOW_DAYS = 120


class EventLike(Protocol):
    url: str
    start_date: date | None


class OrganizerLike(Protocol):
    website: str | None
    socials: dict


def tag_needs(organizer: OrganizerLike, events: Sequence[EventLike], today: date) -> list[str]:
    needs: set[str] = set()
    website = organizer.website if classify_link(organizer.website) == "website" else None
    own_domain = host_of(website)
    upcoming = [e for e in events if e.start_date and e.start_date >= today]

    if not website:
        needs.add(WEBSITE)
    if upcoming and not any(own_domain and host_of(e.url) == own_domain for e in upcoming):
        needs.add(LANDING_PAGE)
    if any(e.start_date and (e.start_date - today).days <= POSTER_WINDOW_DAYS for e in upcoming):
        needs.add(POSTER)
    socials = organizer.socials or {}
    if socials.get("instagram") or socials.get("tiktok") or len(events) >= 2:
        needs.add(CAROUSEL)

    return [n for n in ALL_NEEDS if n in needs]
