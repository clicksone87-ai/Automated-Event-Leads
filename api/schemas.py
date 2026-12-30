"""Pydantic response/request models.

TODO: generate TypeScript types for dashboard/lib/api.ts from the OpenAPI schema
      (openapi-typescript) instead of keeping them in sync by hand.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, model_validator

from pipeline.db.models import LeadStatus


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class EventOut(ORMModel):
    id: int
    source: str
    url: str
    title: str
    start_date: date | None
    end_date: date | None
    date_tba: bool
    city: str | None
    country: str
    region: str
    venue: str | None
    keyword: str
    lang: str
    organizer_id: int | None
    organizer_name: str | None = None
    lead_status: LeadStatus | None = None
    lead_score: float | None = None
    created_at: datetime


class EventPage(BaseModel):
    items: list[EventOut]
    total: int
    limit: int
    offset: int


class LeadOut(ORMModel):
    id: int
    organizer_id: int
    status: LeadStatus
    score: float
    needs: list[str]
    score_breakdown: dict[str, float]
    gmail_draft_id: str | None
    contacted_at: datetime | None
    notes: str | None
    updated_at: datetime


class LeadPage(BaseModel):
    items: list[LeadOut]
    total: int
    limit: int
    offset: int


class LeadUpdate(BaseModel):
    status: LeadStatus | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _not_empty(self) -> LeadUpdate:
        if self.status is None and self.notes is None:
            raise ValueError("provide at least one of: status, notes")
        return self


class OrganizerOut(ORMModel):
    id: int
    name: str
    country: str
    website: str | None
    domain: str | None
    profile_url: str | None
    socials: dict[str, str]
    emails: list[str]
    phones: list[str] = []
    event_count: int = 0
    next_event_date: date | None = None
    request_url: str | None = None  # where they asked for IT services
    site_issues: list[str] = []
    do_not_contact: bool = False
    whatsapp_message: str | None = None
    lead: LeadOut | None = None


class OrganizerUpdate(BaseModel):
    do_not_contact: bool


class OrganizerPage(BaseModel):
    items: list[OrganizerOut]
    total: int
    limit: int
    offset: int


class OrganizerDetail(OrganizerOut):
    events: list[EventOut] = []


class MonthCount(BaseModel):
    month: str  # YYYY-MM
    count: int


class CityCount(BaseModel):
    city: str
    country: str
    count: int


class RegionCount(BaseModel):
    region: str
    count: int


class Kpis(BaseModel):
    total_events: int
    upcoming_events: int
    organizers: int
    leads_by_status: dict[str, int]
    avg_lead_score: float | None
    last_run_at: datetime | None
    last_run_status: str | None
    last_run_new: int | None
    last_run_updated: int | None


class Stats(BaseModel):
    kpis: Kpis
    events_by_month: list[MonthCount]
    top_cities: list[CityCount]
    by_region: list[RegionCount]


class Facets(BaseModel):
    regions: list[str]
    countries: list[str]
    keywords: list[str]
    statuses: list[str]
