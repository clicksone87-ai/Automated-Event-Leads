"""Organizers with their lead, event count and next event date.

TODO: merge endpoint (POST /organizers/{id}/merge) for duplicates the dedupe missed.
TODO: GDPR erase endpoint that also blocklists the organizer for future runs.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import String, case, cast, func, select
from sqlalchemy.orm import selectinload

from api.deps import SessionDep
from api.schemas import EventOut, LeadOut, OrganizerDetail, OrganizerOut, OrganizerPage
from pipeline.db.models import Event, Lead, LeadStatus, Organizer

router = APIRouter(prefix="/organizers", tags=["organizers"])


def _event_stats(today: date):
    return (
        select(
            Event.organizer_id.label("organizer_id"),
            func.count(Event.id).label("event_count"),
            func.min(case((Event.start_date >= today, Event.start_date))).label("next_event"),
        )
        .where(Event.organizer_id.is_not(None))
        .group_by(Event.organizer_id)
        .subquery()
    )


def _organizer_out(org: Organizer, lead: Lead | None, count, next_event) -> OrganizerOut:
    return OrganizerOut.model_validate(org).model_copy(
        update={
            "event_count": count or 0,
            "next_event_date": next_event,
            "lead": LeadOut.model_validate(lead) if lead else None,
        }
    )


@router.get("", response_model=OrganizerPage)
def list_organizers(
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    country: str | None = None,
    status: LeadStatus | None = None,
    min_score: float | None = None,
    has_email: bool | None = None,
    sort: Literal["score", "events", "name", "next_event"] = "score",
    order: Literal["asc", "desc"] = "desc",
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OrganizerPage:
    stats = _event_stats(date.today())
    stmt = (
        select(Organizer, Lead, stats.c.event_count, stats.c.next_event)
        .outerjoin(Lead, Lead.organizer_id == Organizer.id)
        .outerjoin(stats, stats.c.organizer_id == Organizer.id)
    )
    if q:
        stmt = stmt.where(Organizer.name.ilike(f"%{q}%"))
    if country:
        stmt = stmt.where(Organizer.country == country.upper())
    if status:
        stmt = stmt.where(Lead.status == status)
    if min_score is not None:
        stmt = stmt.where(Lead.score >= min_score)
    if has_email is not None:
        # emails is a JSON list; "[]" is the empty value on both SQLite and Postgres JSON.
        # TODO: use jsonb_array_length once the column is JSONB.
        emails_text = func.coalesce(cast(Organizer.emails, String), "[]")
        stmt = stmt.where((emails_text != "[]") if has_email else (emails_text == "[]"))

    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    column = {
        "score": Lead.score,
        "events": stats.c.event_count,
        "name": Organizer.name,
        "next_event": stats.c.next_event,
    }[sort]
    ordering = column.asc() if order == "asc" else column.desc()
    rows = session.execute(
        stmt.order_by(ordering.nulls_last(), Organizer.id).limit(limit).offset(offset)
    )
    items = [_organizer_out(*row) for row in rows]
    return OrganizerPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/{organizer_id}", response_model=OrganizerDetail)
def get_organizer(organizer_id: int, session: SessionDep) -> OrganizerDetail:
    org = session.scalar(
        select(Organizer)
        .where(Organizer.id == organizer_id)
        .options(selectinload(Organizer.events), selectinload(Organizer.lead))
    )
    if org is None:
        raise HTTPException(404, "organizer not found")
    events = sorted(org.events, key=lambda e: (e.start_date is None, e.start_date))
    upcoming = [e.start_date for e in events if e.start_date and e.start_date >= date.today()]
    base = _organizer_out(org, org.lead, len(events), upcoming[0] if upcoming else None)
    return OrganizerDetail(
        **base.model_dump(exclude={"lead"}),
        lead=base.lead,
        events=[
            EventOut.model_validate(e).model_copy(
                update={
                    "organizer_name": org.name,
                    "lead_status": org.lead.status if org.lead else None,
                    "lead_score": org.lead.score if org.lead else None,
                }
            )
            for e in events
        ],
    )
