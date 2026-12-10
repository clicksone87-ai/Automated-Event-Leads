from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from pipeline.db.models import DraftReservation


def used_today(session: Session) -> tuple[date, int]:
    day = datetime.now(ZoneInfo("Asia/Karachi")).date()
    used = session.scalar(
        select(func.max(DraftReservation.slot)).where(DraftReservation.day == day)
    )
    return day, used or 0


def reserve_draft(session: Session, lead_id: int, limit: int) -> bool:
    # Reserve before contacting Gmail: an interrupted request may already have created its draft.
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("LOCK TABLE draft_reservations IN SHARE ROW EXCLUSIVE MODE"))
    day, used = used_today(session)
    available = used < limit and session.get(DraftReservation, lead_id) is None
    if available:
        session.add(DraftReservation(lead_id=lead_id, day=day, slot=used + 1))
    session.commit()
    return available
