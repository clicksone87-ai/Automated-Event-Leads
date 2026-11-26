"""Idempotent upserts used by run.py.

Select-then-update keeps this portable (SQLite tests, Postgres prod) and is fast enough for
a few thousand rows per day.

Invariants:
  * events are keyed by canonical URL (unique)
  * organizers are keyed by (normalized_name, country)
  * a lead's `status` is never touched here (humans own it via the dashboard/API)
  * existing non-empty values are not overwritten by empty ones

TODO: bulk INSERT ... ON CONFLICT on Postgres if daily volume grows past ~50k events.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from pipeline.cleaner.normalize import CleanEvent
from pipeline.db.models import Event, Lead, LeadStatus, Organizer
from pipeline.enricher.organizer import organizer_key
from pipeline.textutils import classify_link, host_of


def upsert_organizer(session: Session, event: CleanEvent) -> Organizer | None:
    """Get-or-create the organizer of `event` and merge in any new details."""
    if not event.organizer_name or not (key := organizer_key(event.organizer_name)):
        return None
    org = session.scalar(
        select(Organizer).where(
            Organizer.normalized_name == key, Organizer.country == event.country
        )
    )
    if org is None:
        org = Organizer(
            name=event.organizer_name, normalized_name=key, country=event.country, socials={},
            emails=[], phones=[],
        )  # fmt: skip
        session.add(org)

    # organizer_url may be a real website, a ticketing profile or a social link
    for url in (event.organizer_url, event.organizer_profile_url):
        kind = classify_link(url)
        if kind == "website" and not org.website:
            org.website, org.domain = url, host_of(url)
        elif kind == "platform" and not org.profile_url:
            org.profile_url = url
        elif kind == "social" and url not in (org.socials or {}).values():
            org.socials = {**(org.socials or {}), "other": url}
    if event.organizer_socials:
        org.socials = {**event.organizer_socials, **(org.socials or {})}
    if event.organizer_email and event.organizer_email not in (org.emails or []):
        org.emails = [*(org.emails or []), event.organizer_email]
    if event.organizer_phone and event.organizer_phone not in (org.phones or []):
        org.phones = [*(org.phones or []), event.organizer_phone]
    session.flush()
    return org


def upsert_event(
    session: Session, event: CleanEvent, *, organizer_id: int | None, run_id: int | None
) -> tuple[Event, bool]:
    row = session.scalar(select(Event).where(Event.url == event.url))
    created = row is None
    if row is None:
        row = Event(url=event.url, source=event.source, first_seen_run_id=run_id)
        session.add(row)

    row.title = event.title
    row.country = event.country
    row.region = event.region
    row.keyword = row.keyword or event.keyword
    row.lang = row.lang or event.lang
    if event.start_date or row.start_date is None:
        row.start_date, row.end_date = event.start_date, event.end_date
    row.date_tba = row.start_date is None
    for attr in ("city", "venue", "description", "source_id"):
        if value := getattr(event, attr):
            setattr(row, attr, value)
    if organizer_id:
        row.organizer_id = organizer_id
    row.raw = event.raw
    row.last_seen_at = datetime.now(UTC)
    return row, created


def upsert_lead(
    session: Session,
    organizer: Organizer,
    *,
    score: float,
    needs: list[str],
    breakdown: dict[str, float],
) -> Lead:
    lead = session.scalar(select(Lead).where(Lead.organizer_id == organizer.id))
    if lead is None:
        lead = Lead(organizer_id=organizer.id, status=LeadStatus.NEW)
        session.add(lead)
    lead.score = score
    lead.needs = list(needs)
    lead.score_breakdown = dict(breakdown)
    return lead
