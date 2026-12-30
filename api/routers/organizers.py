"""Organizers with their lead, event count and next event date.

TODO: merge endpoint (POST /organizers/{id}/merge) for duplicates the dedupe missed.
TODO: GDPR erase endpoint that also blocklists the organizer for future runs.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import String, case, cast, func, or_, select
from sqlalchemy.orm import selectinload

from api.deps import SessionDep
from api.schemas import (
    EventOut,
    LeadOut,
    OrganizerDetail,
    OrganizerOut,
    OrganizerPage,
    OrganizerUpdate,
)
from pipeline.db.models import Event, Lead, LeadStatus, Organizer
from pipeline.outreach.do_not_contact import Blocklist, block, entries_for, unblock
from pipeline.outreach.eligibility import needs_consent
from pipeline.scoring.needs_tagger import (
    ALL_NEEDS,
    DESIGN_NEEDS,
    IT_NEEDS,
    SITE_ISSUES,
    site_issues,
)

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


def _request_url(org: Organizer) -> str | None:
    best = max(org.requests, key=lambda r: r.score, default=None)
    return best.url if best else None


def _organizer_out(
    org: Organizer,
    lead: Lead | None,
    count,
    next_event,
    blocklist: Blocklist,
    event: Event | None = None,
) -> OrganizerOut:
    blocked = blocklist.blocks(org)
    message = None
    if (
        event
        and (lead is None or lead.status == LeadStatus.NEW)
        and org.phones
        and not blocked
        and not needs_consent(org)
    ):
        needs = lead.needs if lead else []
        services = " and ".join(n.replace("_", " ") for n in (needs or [])[:2])
        when = f" on {event.start_date:%d %b %Y}" if event.start_date else ""
        place = f" in {event.city}" if event.city else ""
        message = (
            f"Hi {org.name} team, I saw {event.title}{when}{place}. "
            f"We can help with {services or 'event design and promotion'}. "
            "Would you like me to share a couple of ideas for the event?"
        )
    return OrganizerOut.model_validate(org).model_copy(
        update={
            "event_count": count or 0,
            "next_event_date": next_event,
            "request_url": _request_url(org),
            "site_issues": [SITE_ISSUES[i] for i in site_issues(org)],
            "do_not_contact": blocked,
            "whatsapp_message": message,
            **({"emails": [], "phones": []} if blocked else {}),
            "lead": LeadOut.model_validate(lead) if lead else None,
        }
    )


@router.get("", response_model=OrganizerPage)
def list_organizers(
    session: SessionDep,
    organizer_id: Annotated[int | None, Query(gt=0)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    country: str | None = None,
    status: LeadStatus | None = None,
    min_score: float | None = None,
    has_email: bool | None = None,
    has_phone: bool | None = None,
    has_contact: bool | None = None,
    has_lead: bool | None = None,
    drafted: bool | None = None,
    phone_ready: bool = False,
    need: Annotated[str | None, Query(max_length=30)] = None,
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
        .options(selectinload(Organizer.requests))
    )
    with_event = drafted is not None or phone_ready
    if with_event:
        eligible = Event.start_date >= date.today()
        selected_event = (
            select(Event.id)
            .where(Event.organizer_id == Organizer.id, eligible)
            .order_by(Event.start_date.asc().nulls_last(), Event.id)
            .limit(1)
            .correlate(Organizer)
            .scalar_subquery()
        )
        stmt = stmt.add_columns(Event).join(
            Event, Event.id == selected_event, isouter=drafted is True and not phone_ready
        )
        if drafted is not None:
            stmt = stmt.where(Lead.id.is_not(None), Lead.gmail_draft_id.is_not(None) == drafted)
        if phone_ready:
            stmt = stmt.where(
                or_(Lead.id.is_(None), Lead.status == LeadStatus.NEW),
                cast(Organizer.phones, String) != "[]",
            )
        elif drafted is False:
            stmt = stmt.where(Lead.status == LeadStatus.NEW, cast(Organizer.emails, String) != "[]")
    if organizer_id is not None:
        stmt = stmt.where(Organizer.id == organizer_id)
    if q:
        stmt = stmt.where(Organizer.name.ilike(f"%{q}%"))
    if country:
        stmt = stmt.where(Organizer.country == country.upper())
    if status:
        stmt = stmt.where(Lead.status == status)
    if has_lead is not None:
        stmt = stmt.where(Lead.id.is_not(None) if has_lead else Lead.id.is_(None))
    if min_score is not None:
        stmt = stmt.where(Lead.score >= min_score)
    if has_email is not None:
        # emails is a JSON list; "[]" is the empty value on both SQLite and Postgres JSON.
        # TODO: use jsonb_array_length once the column is JSONB.
        emails_text = func.coalesce(cast(Organizer.emails, String), "[]")
        stmt = stmt.where((emails_text != "[]") if has_email else (emails_text == "[]"))
    if has_phone is not None:
        phones_text = func.coalesce(cast(Organizer.phones, String), "[]")
        stmt = stmt.where((phones_text != "[]") if has_phone else (phones_text == "[]"))
    if has_contact is not None:
        emails_text = func.coalesce(cast(Organizer.emails, String), "[]")
        phones_text = func.coalesce(cast(Organizer.phones, String), "[]")
        if has_contact:
            stmt = stmt.where(or_(emails_text != "[]", phones_text != "[]"))
        else:
            stmt = stmt.where(emails_text == "[]", phones_text == "[]")

    if need:
        groups = {"design": DESIGN_NEEDS, "it": IT_NEEDS}
        wanted = groups.get(need) or ((need,) if need in ALL_NEEDS else ())
        if need == "asked":
            stmt = stmt.where(Organizer.requests.any())
        elif not wanted:
            raise HTTPException(422, "unknown need")
        else:
            needs_text = cast(Lead.needs, String)
            stmt = stmt.where(or_(*(needs_text.contains(f'"{n}"') for n in wanted)))

    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    column = {
        "score": Lead.score,
        "events": stats.c.event_count,
        "name": Organizer.name,
        "next_event": stats.c.next_event,
    }[sort]
    ordering = column.asc() if order == "asc" else column.desc()
    stmt = stmt.order_by(ordering.nulls_last(), Organizer.id)
    email_queue = drafted is False and not phone_ready
    filter_contacts = phone_ready or email_queue
    rows = session.execute(stmt if filter_contacts else stmt.limit(limit).offset(offset))
    blocklist = Blocklist.load(session)
    items = [
        _organizer_out(*row[:4], blocklist, row[4] if with_event else None)
        for row in rows
        if not email_queue or (not blocklist.blocks(row[0]) and not needs_consent(row[0]))
    ]
    if filter_contacts:
        if phone_ready:
            items = [item for item in items if item.whatsapp_message]
        total = len(items)
        items = items[offset : offset + limit]
    return OrganizerPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/countries")
def organizer_countries(session: SessionDep, has_lead: bool = False) -> list[str]:
    """Include countries from historical organizers with no associated event."""
    stmt = select(Organizer.country).where(Organizer.country != "")
    if has_lead:
        stmt = stmt.join(Lead, Lead.organizer_id == Organizer.id)
    return list(session.scalars(stmt.distinct().order_by(Organizer.country)))


@router.patch("/{organizer_id}", response_model=OrganizerDetail)
def update_organizer(
    organizer_id: int, body: OrganizerUpdate, session: SessionDep
) -> OrganizerDetail:
    org = session.get(Organizer, organizer_id)
    if org is None:
        raise HTTPException(404, "organizer not found")
    if body.do_not_contact:
        block(session, entries_for(org), "dashboard")
    else:
        unblock(session, entries_for(org))
    session.commit()
    return get_organizer(organizer_id, session)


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
    base = _organizer_out(
        org, org.lead, len(events), upcoming[0] if upcoming else None, Blocklist.load(session)
    )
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
