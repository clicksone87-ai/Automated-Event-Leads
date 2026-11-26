"""Mirror the leads table into a Google Sheet (full overwrite of one worksheet).

The DB is the source of truth. The sheet is a read-only view for people who live in
spreadsheets. Edits made in the sheet are overwritten on the next run.

TODO: two-way sync of `status`/`notes` (read sheet first, apply newer edits to DB).
TODO: batch into chunks if the sheet grows past ~50k rows.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import quote

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from pipeline.db.models import Lead, Organizer
from pipeline.google_oauth import GoogleOAuth
from pipeline.outreach.do_not_contact import Blocklist
from pipeline.settings import Settings

SHEETS_API = "https://sheets.googleapis.com/v4/spreadsheets"
HEADER = [
    "lead_id",
    "organizer",
    "country",
    "status",
    "score",
    "needs",
    "website",
    "emails",
    "phones",
    "events",
    "next_event",
    "next_event_date",
    "gmail_draft",
    "updated_at",
]


def lead_rows(session: Session, today: date) -> list[list[str | float | int]]:
    stmt = (
        select(Lead)
        .options(selectinload(Lead.organizer).selectinload(Organizer.events))
        .order_by(Lead.score.desc())
    )
    blocklist = Blocklist.load(session)
    rows: list[list[str | float | int]] = []
    for lead in session.scalars(stmt):
        org = lead.organizer
        if not (org.emails or org.phones):
            continue
        blocked = blocklist.blocks(org)
        upcoming = sorted(
            (e for e in org.events if e.start_date and e.start_date >= today),
            key=lambda e: e.start_date,
        )
        nxt = upcoming[0] if upcoming else None
        rows.append(
            [
                lead.id,
                org.name,
                org.country,
                "do not contact" if blocked else lead.status.value,
                lead.score,
                ", ".join(lead.needs or []),
                org.website or "",
                "" if blocked else ", ".join(org.emails or []),
                "" if blocked else ", ".join(org.phones or []),
                len(org.events),
                nxt.title if nxt else "",
                nxt.start_date.isoformat() if nxt and nxt.start_date else "",
                "yes" if lead.gmail_draft_id else "",
                lead.updated_at.isoformat() if lead.updated_at else "",
            ]
        )
    return rows


class SheetsSync:
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self.client = client or httpx.Client(timeout=60)
        self.oauth = GoogleOAuth(
            settings.sheets_client_id,
            settings.sheets_client_secret,
            settings.sheets_refresh_token,
            self.client,
        )

    def push(self, rows: list[list[str | float | int]]) -> int:
        sheet = self.settings.sheets_worksheet
        base = f"{SHEETS_API}/{self.settings.sheets_spreadsheet_id}/values"
        headers = self.oauth.headers()
        self.client.post(
            f"{base}/{quote(sheet, safe='')}:clear", headers=headers
        ).raise_for_status()
        self.client.put(
            f"{base}/{quote(f'{sheet}!A1', safe='')}",
            params={"valueInputOption": "RAW"},
            headers=headers,
            json={"majorDimension": "ROWS", "values": [HEADER, *rows]},
        ).raise_for_status()
        return len(rows)

    def close(self) -> None:
        self.client.close()
