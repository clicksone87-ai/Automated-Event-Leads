"""Tag the design and IT work an organiser probably needs.

Rule-based for now (explainable, zero cost):
  * website       no own website (none, or only a social/linktree/ticketing profile), or a
                  website check found a problem (site_issues below)
  * landing_page  has upcoming events, but none hosted on their own domain
  * poster        an event starts within the next 120 days (promo window)
  * app           a multi-day event (3+ days) or 3+ upcoming events
  * ticketing, registration, streaming, software: only when the organiser asked for them
    (pipeline/it_requests.py); anything they asked for is always tagged
  * ticketing     also when neither the homepage nor the next event's page sells or registers
  * app           not when their site already links to an app
  * ticketing/app not guessed when Apollo lists a tool of that kind
  * carousel      active on Instagram/TikTok, or runs recurring events (>= 2)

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
APP = "app"
TICKETING = "ticketing"
REGISTRATION = "registration"
STREAMING = "streaming"
SOFTWARE = "software"
DESIGN_NEEDS = (POSTER, CAROUSEL)
IT_NEEDS = (LANDING_PAGE, WEBSITE, APP, TICKETING, REGISTRATION, STREAMING, SOFTWARE)
ALL_NEEDS = DESIGN_NEEDS + IT_NEEDS
APP_MIN_DAYS = 3
APP_MIN_EVENTS = 3

POSTER_WINDOW_DAYS = 120


class EventLike(Protocol):
    url: str
    start_date: date | None


class OrganizerLike(Protocol):
    website: str | None
    socials: dict


def _days(event: EventLike) -> int:
    end = getattr(event, "end_date", None)
    return (end - event.start_date).days + 1 if end and event.start_date else 1


SITE_ISSUES = {
    "broken": "Website did not work on two checks",
    "parked": "Website is parked or suspended",
    "social": "Website only forwards to a profile page",
    "no_https": "Website has no secure (https) version",
    "not_mobile": "Website is not set up for phones",
    "no_tickets": "No ticket or registration link found",
}


def site_issues(organizer: object) -> list[str]:
    """Problems found by pipeline/enricher/site_check.py. Unknown results are not problems."""
    check = getattr(organizer, "site_check", None) or {}
    status = check.get("status")
    if status in ("down", "missing"):
        return ["broken"] if check.get("failures", 0) >= 2 else []
    if status in ("parked", "social"):
        return [status]
    found = {"no_https": "https", "not_mobile": "mobile", "no_tickets": "tickets"}
    return [issue for issue, key in found.items() if check.get(key) is False]


def tag_needs(
    organizer: OrganizerLike,
    events: Sequence[EventLike],
    today: date,
    requested: Sequence[str] = (),
) -> list[str]:
    needs: set[str] = set(requested)
    if requested and not events:  # known only from a request: don't guess beyond it
        return [n for n in ALL_NEEDS if n in needs]
    website = organizer.website if classify_link(organizer.website) == "website" else None
    own_domain = host_of(website)
    upcoming = [e for e in events if e.start_date and e.start_date >= today]

    if len(upcoming) >= APP_MIN_EVENTS or any(_days(e) >= APP_MIN_DAYS for e in upcoming):
        needs.add(APP)
    if not website:
        needs.add(WEBSITE)
    issues = set(site_issues(organizer))
    if website and issues - {"no_tickets"}:
        needs.add(WEBSITE)
    if website and upcoming and "no_tickets" in issues:
        needs.add(TICKETING)
    if (getattr(organizer, "site_check", None) or {}).get("app") and APP not in requested:
        needs.discard(APP)
    tools = (getattr(organizer, "company", None) or {}).get("tools") or {}
    needs -= {n for n in (TICKETING, APP) if tools.get(n) and n not in requested}
    if upcoming and not any(own_domain and host_of(e.url) == own_domain for e in upcoming):
        needs.add(LANDING_PAGE)
    if any(e.start_date and (e.start_date - today).days <= POSTER_WINDOW_DAYS for e in upcoming):
        needs.add(POSTER)
    socials = organizer.socials or {}
    if socials.get("instagram") or socials.get("tiktok") or len(events) >= 2:
        needs.add(CAROUSEL)

    return [n for n in ALL_NEEDS if n in needs]
