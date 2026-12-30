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


def reserve_draft(
    session: Session, lead_id: int, limit: int, *, verified_absent: bool = False
) -> bool:
    # Reserve before contacting Gmail: an interrupted request may already have created its draft.
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("LOCK TABLE draft_reservations IN SHARE ROW EXCLUSIVE MODE"))
    day, used = used_today(session)
    previous = session.get(DraftReservation, lead_id)
    available = False
    if previous is None and used < limit:
        session.add(DraftReservation(lead_id=lead_id, day=day, slot=used + 1))
        available = True
    elif verified_absent and previous is not None:
        # Only retry under the IMAP queue lock after checking both Drafts and Sent.
        # A failed attempt already holds its slot. On a later day, use today's budget.
        if previous.day == day:
            available = previous.slot <= limit
        elif previous.day < day and used < limit:
            previous.day, previous.slot = day, used + 1
            available = True
    session.commit()
    return available
