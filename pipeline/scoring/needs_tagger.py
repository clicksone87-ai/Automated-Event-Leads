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

import re
from collections.abc import Sequence
from datetime import date
from typing import Protocol

from pipeline.textutils import classify_link, host_of

POSTER = "poster"
CAROUSEL = "carousel"
GRAPHIC_DESIGN = "graphic_design"
BRANDING = "branding"
UI_UX = "ui_ux"
PRESENTATION_DESIGN = "presentation_design"
SOCIAL_MEDIA_DESIGN = "social_media_design"
MOTION_ANIMATION = "motion_animation"
VIDEO_MULTIMEDIA = "video_multimedia"
ILLUSTRATION_ART = "illustration_art"
ADVERTISING_MARKETING = "advertising_marketing"
ECOMMERCE_DESIGN = "ecommerce_design"
PRINT_PUBLICATION = "print_publication"
FASHION_APPAREL = "fashion_apparel"
EMAIL_NEWSLETTER = "email_newsletter"
LANDING_PAGE = "landing_page"
WEBSITE = "website"
APP = "app"
TICKETING = "ticketing"
REGISTRATION = "registration"
STREAMING = "streaming"
SOFTWARE = "software"

DESIGN_NEEDS = (
    POSTER,
    CAROUSEL,
    GRAPHIC_DESIGN,
    BRANDING,
    UI_UX,
    PRESENTATION_DESIGN,
    SOCIAL_MEDIA_DESIGN,
    MOTION_ANIMATION,
    VIDEO_MULTIMEDIA,
    ILLUSTRATION_ART,
    ADVERTISING_MARKETING,
    ECOMMERCE_DESIGN,
    PRINT_PUBLICATION,
    FASHION_APPAREL,
    EMAIL_NEWSLETTER,
)
IT_NEEDS = (LANDING_PAGE, WEBSITE, APP, TICKETING, REGISTRATION, STREAMING, SOFTWARE)
ALL_NEEDS = DESIGN_NEEDS + IT_NEEDS
APP_MIN_DAYS = 3
APP_MIN_EVENTS = 3

POSTER_WINDOW_DAYS = 120

_CONF_RE = re.compile(
    r"\b(conference|summit|congress|trade\s?show|expo|exhibition|workshop|meetup|"
    r"congreso|feria|taller|congresso|feira|konferenz|messe|conférence|salon|"
    r"conferenza|fiera|مؤتمر|معرض)\b",
    re.IGNORECASE,
)
_FEST_RE = re.compile(
    r"\b(festival|music|concert|party|fiesta|festa|soirée|live|show|مهرجان)\b",
    re.IGNORECASE,
)
_FASHION_RE = re.compile(r"\b(fashion|apparel|clothing|streetwear|runway|merch|couture)\b", re.I)
_ECOM_RE = re.compile(r"\b(shop|store|merch|ecommerce|e-commerce|marketplace|retail)\b", re.I)
_ART_RE = re.compile(r"\b(art|illustration|design|creative|gallery|exhibition|digital art)\b", re.I)


class EventLike(Protocol):
    url: str
    start_date: date | None


class OrganizerLike(Protocol):
    website: str | None
    socials: dict


def _days(event: EventLike) -> int:
    end = getattr(event, "end_date", None)
    return (end - event.start_date).days + 1 if end and event.start_date else 1


def _event_text(events: Sequence[EventLike]) -> str:
    parts = [
        f"{getattr(e, 'title', '') or ''} {getattr(e, 'keyword', '') or ''} "
        f"{getattr(e, 'description', '') or ''}".strip()
        for e in events
    ]
    return " ".join(p for p in parts if p)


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
    promo_window = any(
        e.start_date and (e.start_date - today).days <= POSTER_WINDOW_DAYS for e in upcoming
    )
    if promo_window:
        needs.add(POSTER)
    socials = organizer.socials or {}
    if socials.get("instagram") or socials.get("tiktok") or len(events) >= 2:
        needs.add(CAROUSEL)

    # Fine-grained agency service tags when real event text/metadata is present
    text = _event_text(upcoming or events)
    if text:
        if promo_window:
            needs.update((GRAPHIC_DESIGN, ADVERTISING_MARKETING))
        if socials.get("instagram") or socials.get("tiktok") or socials.get("facebook"):
            needs.add(SOCIAL_MEDIA_DESIGN)
        if not website or issues or APP in needs or LANDING_PAGE in needs:
            needs.add(UI_UX)
        if _CONF_RE.search(text):
            needs.update((PRESENTATION_DESIGN, BRANDING, PRINT_PUBLICATION, EMAIL_NEWSLETTER))
        if _FEST_RE.search(text):
            needs.update((GRAPHIC_DESIGN, MOTION_ANIMATION, VIDEO_MULTIMEDIA))
        if _FASHION_RE.search(text):
            needs.add(FASHION_APPAREL)
        if _ECOM_RE.search(text) or TICKETING in needs:
            needs.add(ECOMMERCE_DESIGN)
        if _ART_RE.search(text):
            needs.add(ILLUSTRATION_ART)

    return [n for n in ALL_NEEDS if n in needs]
