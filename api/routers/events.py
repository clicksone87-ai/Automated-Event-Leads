"""Events: GET /events?region&country&keyword&from&to&status, plus stats and facets.

`status` filters by the lead status of the event's organizer.

TODO: full-text search (Postgres tsvector) instead of ILIKE on title.
TODO: CSV export endpoint (GET /events.csv) with the same filters.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, distinct, func, select

from api.deps import SessionDep
from api.schemas import CityCount, EventOut, EventPage, Facets, Kpis, MonthCount, RegionCount, Stats
from pipeline.db.models import Event, Lead, LeadStatus, Organizer, Run

router = APIRouter(prefix="/events", tags=["events"])

SortKey = Literal["start_date", "title", "city", "country", "keyword", "score", "created_at"]
SORTABLE = {
    "start_date": Event.start_date,
    "title": Event.title,
    "city": Event.city,
    "country": Event.country,
    "keyword": Event.keyword,
    "score": Lead.score,
    "created_at": Event.created_at,
}


@dataclass
class EventFilters:
    region: str | None
    country: str | None
    keyword: str | None
    date_from: date | None
    date_to: date | None
    status: LeadStatus | None
    q: str | None


def event_filters(
    region: str | None = None,
    country: str | None = None,
    keyword: str | None = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    status: LeadStatus | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> EventFilters:
    return EventFilters(region, country, keyword, date_from, date_to, status, q)


FiltersDep = Annotated[EventFilters, Depends(event_filters)]


def _select(*columns) -> Select:
    return (
        select(*columns)
        .select_from(Event)
        .outerjoin(Organizer, Event.organizer_id == Organizer.id)
        .outerjoin(Lead, Lead.organizer_id == Organizer.id)
    )


def _filtered(stmt: Select, f: EventFilters) -> Select:
    if f.region:
        stmt = stmt.where(Event.region == f.region)
    if f.country:
        stmt = stmt.where(Event.country == f.country.upper())
    if f.keyword:
        stmt = stmt.where(Event.keyword == f.keyword)
    if f.date_from:
        stmt = stmt.where(Event.start_date >= f.date_from)
    if f.date_to:
        stmt = stmt.where(Event.start_date <= f.date_to)
    if f.status:
        stmt = stmt.where(Lead.status == f.status)
    if f.q:
        stmt = stmt.where(Event.title.ilike(f"%{f.q}%"))
    return stmt


def _event_out(event: Event, organizer_name, lead_status, lead_score) -> EventOut:
    return EventOut.model_validate(event).model_copy(
        update={
            "organizer_name": organizer_name,
            "lead_status": lead_status,
            "lead_score": lead_score,
        }
    )


@router.get("", response_model=EventPage)
def list_events(
    session: SessionDep,
    f: FiltersDep,
    moved_to_drafts: bool | None = None,
    upcoming_only: bool = False,
    sort: SortKey = "start_date",
    order: Literal["asc", "desc"] = "asc",
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> EventPage:
    base = _filtered(_select(Event, Organizer.name, Lead.status, Lead.score), f)
    if moved_to_drafts is False or upcoming_only:
        base = base.where(Event.start_date >= date.today())
    if moved_to_drafts is not None:
        base = base.where(Event.moved_to_drafts_on.is_not(None) == moved_to_drafts)
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    column = SORTABLE[sort]
    ordering = column.asc() if order == "asc" else column.desc()
    stmt = base.order_by(ordering.nulls_last(), Event.id).limit(limit).offset(offset)
    items = [_event_out(*row) for row in session.execute(stmt)]
    return EventPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/stats", response_model=Stats)
def event_stats(session: SessionDep, f: FiltersDep) -> Stats:
    """KPIs and chart series for the dashboard home page (same filters as /events)."""
    today = date.today()
    total = session.scalar(_filtered(_select(func.count(Event.id)), f)) or 0
    upcoming = (
        session.scalar(_filtered(_select(func.count(Event.id)), f).where(Event.start_date >= today))
        or 0
    )
    organizers = (
        session.scalar(_filtered(_select(func.count(distinct(Event.organizer_id))), f)) or 0
    )
    leads_by_status = {s.value: 0 for s in LeadStatus}
    for status, count in session.execute(
        select(Lead.status, func.count(Lead.id)).group_by(Lead.status)
    ):
        leads_by_status[status.value] = count
    avg_score = session.scalar(select(func.avg(Lead.score)))
    last_run = session.scalars(select(Run).order_by(Run.started_at.desc(), Run.id.desc())).first()

    # TODO: push month bucketing into SQL (date_trunc) when the table gets large.
    months = Counter(
        d.strftime("%Y-%m")
        for d in session.scalars(
            _filtered(_select(Event.start_date), f).where(Event.start_date.is_not(None))
        )
    )
    city_rows = session.execute(
        _filtered(_select(Event.city, Event.country, func.count(Event.id)), f)
        .where(Event.city.is_not(None))
        .group_by(Event.city, Event.country)
        .order_by(func.count(Event.id).desc(), Event.city)
        .limit(10)
    )
    region_rows = session.execute(
        _filtered(_select(Event.region, func.count(Event.id)), f)
        .group_by(Event.region)
        .order_by(func.count(Event.id).desc())
    )
    return Stats(
        kpis=Kpis(
            total_events=total,
            upcoming_events=upcoming,
            organizers=organizers,
            leads_by_status=leads_by_status,
            avg_lead_score=round(avg_score, 1) if avg_score is not None else None,
            last_run_at=last_run.started_at if last_run else None,
            last_run_status=last_run.status.value if last_run else None,
            last_run_new=last_run.stats.get("events_new") if last_run else None,
            last_run_updated=last_run.stats.get("events_updated") if last_run else None,
        ),
        events_by_month=[MonthCount(month=m, count=c) for m, c in sorted(months.items())],
        top_cities=[CityCount(city=c, country=k, count=n) for c, k, n in city_rows],
        by_region=[RegionCount(region=r, count=n) for r, n in region_rows],
    )


@router.get("/facets", response_model=Facets)
def event_facets(session: SessionDep) -> Facets:
    """Distinct values for filter dropdowns."""

    def distinct_values(column) -> list[str]:
        return [v for v in session.scalars(select(column).distinct().order_by(column)) if v]

    return Facets(
        regions=distinct_values(Event.region),
        countries=distinct_values(Event.country),
        keywords=distinct_values(Event.keyword),
        statuses=[s.value for s in LeadStatus],
    )


@router.get("/{event_id}", response_model=EventOut)
def get_event(event_id: int, session: SessionDep) -> EventOut:
    row = session.execute(
        _select(Event, Organizer.name, Lead.status, Lead.score).where(Event.id == event_id)
    ).first()
    if row is None:
        raise HTTPException(404, "event not found")
    return _event_out(*row)
