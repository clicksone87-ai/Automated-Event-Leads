"""Fill in organiser, city and date of Facebook events we already found, through Apify.

Google finds the event link but rarely shows who runs it. One Apify run opens up to
APIFY_EVENTS_PER_RUN of those exact links (about $0.013 each on the free plan). Each event is
tried once. Runs are capped as described in pipeline/collectors/apify.py.

Needs the business's decision on Meta's terms (docs/sources-and-terms.md). Only event facts and
the organising page are kept: no guests, interested counts or comments.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from pipeline.cleaner.normalize import CleanEvent, parse_date, resolve_location
from pipeline.collectors.apify import ApifyFacebookCollector
from pipeline.config import load_countries
from pipeline.db.models import Event
from pipeline.db.repository import upsert_organizer
from pipeline.enricher.contacts import emails_from_text, phones_from_text
from pipeline.textutils import clean_text, is_platform

log = logging.getLogger(__name__)

_EVENT_ID = re.compile(r"/events/(?:.*/)?(\d{6,})")
# Ticket shops sometimes co-host an event; they are not the organiser.
_TICKET_SHOPS = frozenset({"eventbrite", "ticketmaster", "dice", "skiddle", "see tickets"})


def facebook_event_id(url: str) -> str | None:
    match = _EVENT_ID.search(urlsplit(url).path)
    return match.group(1) if match else None


def pending_events(session: Session, *, today: date, limit: int) -> list[Event]:
    """Upcoming Facebook events with no organiser that were not tried before."""
    stmt = (
        select(Event)
        .where(
            Event.url.contains("facebook.com/events/"),
            Event.organizer_id.is_(None),
            or_(Event.start_date.is_(None), Event.start_date >= today),
        )
        .order_by(Event.start_date.asc().nulls_last(), Event.id)
    )
    rows = [
        e
        for e in session.scalars(stmt)
        if facebook_event_id(e.url) and not (e.raw or {}).get("apify_checked")
    ]
    return rows[:limit]


def _host(item: dict[str, Any]) -> tuple[str | None, str | None]:
    """(name, Facebook page) of the organiser."""
    for host in item.get("organizators") or []:
        name = clean_text(host.get("name"), 300) if isinstance(host, dict) else None
        if name and name.lower() not in _TICKET_SHOPS:
            return name, host.get("url")
    text = re.sub(r"^event by\s+", "", item.get("organizedBy") or "", flags=re.IGNORECASE)
    name = clean_text(text, 300)
    return (None, None) if not name or name.lower() in _TICKET_SHOPS else (name, None)


def _apply(session: Session, event: Event, item: dict[str, Any], today: date) -> int | None:
    location = item.get("location") or {}
    code = str(location.get("countryCode") or "").upper()
    country = code if code in load_countries() else event.country
    city, _ = resolve_location(location.get("city"), None, country)
    if city:
        event.city = city
    if country != event.country:
        event.country = country
        event.region = load_countries()[country].region
    start = parse_date(item.get("utcStartDate"), today=today)
    if start and event.start_date is None:
        event.start_date, event.date_tba = start, False
    event.venue = event.venue or clean_text(location.get("name"), 300)
    event.description = clean_text(item.get("description"), 2000) or event.description

    name, page = _host(item)
    if not name:
        return None
    ticket = (item.get("ticketsInfo") or {}).get("buyUrl")
    desc = item.get("description") or ""
    emails = emails_from_text(desc)
    phones = phones_from_text(desc)
    clean = CleanEvent(
        source=event.source, url=event.url, title=event.title, country=event.country,
        region=event.region, keyword=event.keyword, lang=event.lang, organizer_name=name,
        organizer_profile_url=ticket if ticket and is_platform(ticket) else None,
        organizer_socials={"facebook": page} if page else {},
        organizer_email=emails[0] if emails else None,
        organizer_phone=phones[0] if phones else None,
    )  # fmt: skip
    org = upsert_organizer(session, clean)
    if org is None:
        return None
    event.organizer_id = org.id
    return org.id


def enrich_facebook_events(
    session: Session, apify: ApifyFacebookCollector, *, today: date, limit: int
) -> tuple[int, set[int]]:
    """Returns (events tried, organizer ids found). Raises CollectorError if Apify fails."""
    events = pending_events(session, today=today, limit=limit)
    if not events:
        return 0, set()
    by_id = {facebook_event_id(e.url): e for e in events}
    urls = [{"url": f"https://www.facebook.com/events/{i}"} for i in by_id]
    session.commit()  # the usage ledger writes from its own session
    items = apify.run_actor({"startUrls": urls, "searchQueries": [], "maxEvents": 1})
    organizers: set[int] = set()
    for item in items:
        event = by_id.get(str(item.get("id") or facebook_event_id(item.get("url") or "")))
        if event is None or item.get("isCanceled"):
            continue
        if org_id := _apply(session, event, item, today):
            organizers.add(org_id)
    checked = datetime.now(UTC).date().isoformat()
    for event in events:
        event.raw = {**(event.raw or {}), "apify_checked": checked}
    session.commit()
    log.info("facebook events: %d tried, %d organisers", len(events), len(organizers))
    return len(events), organizers
