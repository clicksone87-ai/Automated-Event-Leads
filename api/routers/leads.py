"""Leads: list, get, PATCH status/notes.

Status is owned by humans: new -> contacted -> replied -> closed. Any transition is
allowed (to fix mistakes); `contacted_at` is stamped the first time a lead is contacted.

TODO: audit log table (who changed what, when) once auth identifies users.
TODO: when moving to "closed", require a reason (won/lost/not a fit) for scoring feedback.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select

from api.deps import SessionDep
from api.schemas import LeadOut, LeadPage, LeadUpdate
from pipeline.db.models import Lead, LeadStatus
from pipeline.outreach.draft_limit import used_today
from pipeline.settings import get_settings

router = APIRouter(prefix="/leads", tags=["leads"])


@router.get("", response_model=LeadPage)
def list_leads(
    session: SessionDep,
    status: LeadStatus | None = None,
    min_score: float | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> LeadPage:
    stmt = select(Lead)
    if status:
        stmt = stmt.where(Lead.status == status)
    if min_score is not None:
        stmt = stmt.where(Lead.score >= min_score)
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = session.scalars(stmt.order_by(Lead.score.desc(), Lead.id).limit(limit).offset(offset))
    return LeadPage(
        items=[LeadOut.model_validate(x) for x in items], total=total, limit=limit, offset=offset
    )


@router.get("/draft-allowance")
def draft_allowance(session: SessionDep) -> dict[str, int]:
    _, used = used_today(session)
    return {"limit": get_settings().daily_draft_limit, "used": used}


@router.get("/{lead_id}", response_model=LeadOut)
def get_lead(lead_id: int, session: SessionDep) -> Lead:
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(404, "lead not found")
    return lead


@router.patch("/{lead_id}", response_model=LeadOut)
def update_lead(lead_id: int, body: LeadUpdate, session: SessionDep) -> Lead:
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(404, "lead not found")
    if body.status is not None and body.status != lead.status:
        lead.status = body.status
        if body.status == LeadStatus.CONTACTED and lead.contacted_at is None:
            lead.contacted_at = datetime.now(UTC)
    if body.notes is not None:
        lead.notes = body.notes
    session.commit()
    session.refresh(lead)
    return lead
