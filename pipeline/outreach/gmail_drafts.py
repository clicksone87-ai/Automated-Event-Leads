"""Create Gmail drafts (never send) and label them by region / keyword / stage.

    event-leads/region/Europe
    event-leads/keyword/conference
    event-leads/stage/new

A human reviews each draft in Gmail and sends it manually, then moves the lead to
"contacted" in the dashboard. There is intentionally NO send code path in this module,
and tests/test_gmail_drafts.py fails if one appears.

Scopes: gmail.compose (drafts) + gmail.modify (labels on the draft message).

TODO: detect sent drafts / replies (history API) and update leads.status automatically.
TODO: skip organisers in countries where cold B2B email needs prior consent (e.g. DE, AT);
      see docs/sources-and-terms.md.
"""

from __future__ import annotations

import base64
import logging
from datetime import date
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from string import Template

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from pipeline.db.models import Lead, LeadStatus, Organizer
from pipeline.google_oauth import GoogleOAuth
from pipeline.settings import Settings

log = logging.getLogger(__name__)

GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
TEMPLATES_DIR = Path(__file__).parent / "templates"
LABEL_ROOT = "event-leads"

NEED_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "poster": "event posters",
        "carousel": "social media carousels",
        "landing_page": "a ticketing landing page",
        "website": "a website",
    },
    "es": {
        "poster": "carteles para el evento",
        "carousel": "carruseles para redes sociales",
        "landing_page": "una landing page para la venta de entradas",
        "website": "un sitio web",
    },
    "pt": {
        "poster": "cartazes para o evento",
        "carousel": "carrosséis para redes sociais",
        "landing_page": "uma landing page para venda de ingressos",
        "website": "um site",
    },
    "de": {  # dative, follows "bei"
        "poster": "Event-Plakaten",
        "carousel": "Social-Media-Karussells",
        "landing_page": "einer Landingpage für den Ticketverkauf",
        "website": "einer Website",
    },
    "fr": {
        "poster": "des affiches d'événement",
        "carousel": "des carrousels pour les réseaux sociaux",
        "landing_page": "une landing page de billetterie",
        "website": "un site web",
    },
    "it": {
        "poster": "locandine per l'evento",
        "carousel": "caroselli per i social",
        "landing_page": "una landing page per la vendita dei biglietti",
        "website": "un sito web",
    },
}
AND = {"en": "and", "es": "y", "pt": "e", "de": "und", "fr": "et", "it": "e"}
DATE_FORMAT = {"en": "%d %b %Y", "de": "%d.%m.%Y"}


def available_languages() -> list[str]:
    return sorted(p.stem for p in TEMPLATES_DIR.glob("*.txt"))


def _join(items: list[str], lang: str) -> str:
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} {AND.get(lang, 'and')} {items[-1]}"


def render_email(
    lang: str,
    *,
    organizer_name: str,
    event_title: str,
    city: str | None,
    start_date: date | None,
    needs: list[str],
    sender_name: str,
) -> tuple[str, str]:
    """Return (subject, body). Templates start with a `Subject: ...` line."""
    if lang not in available_languages():
        lang = "en"
    labels = NEED_LABELS[lang]
    need_texts = [labels[n] for n in needs if n in labels] or [labels["poster"]]
    date_text = start_date.strftime(DATE_FORMAT.get(lang, "%d/%m/%Y")) if start_date else None
    details = ", ".join(filter(None, [city, date_text]))
    text = (TEMPLATES_DIR / f"{lang}.txt").read_text(encoding="utf-8")
    rendered = Template(text).safe_substitute(
        organizer_name=organizer_name,
        event_title=event_title,
        event_ref=f"{event_title} ({details})" if details else event_title,
        needs=_join(need_texts, lang),
        sender_name=sender_name,
    )
    first, _, body = rendered.partition("\n")
    return first.removeprefix("Subject:").strip(), body.lstrip("\n")


def draft_labels(region: str, keyword: str, stage: str = "new") -> list[str]:
    return [
        f"{LABEL_ROOT}/region/{region}",
        f"{LABEL_ROOT}/keyword/{keyword}",
        f"{LABEL_ROOT}/stage/{stage}",
    ]


class GmailDrafter:
    """Thin Gmail REST client: labels + drafts. Deliberately has no send method."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self.client = client or httpx.Client(timeout=30)
        self.oauth = GoogleOAuth(
            settings.gmail_client_id,
            settings.gmail_client_secret,
            settings.gmail_refresh_token,
            self.client,
        )
        self._labels: dict[str, str] | None = None

    def __enter__(self) -> GmailDrafter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.client.close()

    def _call(self, method: str, path: str, **kwargs: object) -> dict:
        response = self.client.request(
            method, f"{GMAIL_API}{path}", headers=self.oauth.headers(), **kwargs
        )
        response.raise_for_status()
        return response.json() if response.content else {}

    def label_id(self, name: str) -> str:
        """Return the id of label `name`, creating it and its parents if needed."""
        if self._labels is None:
            data = self._call("GET", "/labels")
            self._labels = {lbl["name"]: lbl["id"] for lbl in data.get("labels", [])}
        parts = name.split("/")
        for i in range(1, len(parts) + 1):
            path = "/".join(parts[:i])
            if path not in self._labels:
                created = self._call(
                    "POST",
                    "/labels",
                    json={
                        "name": path,
                        "labelListVisibility": "labelShow",
                        "messageListVisibility": "show",
                    },
                )
                self._labels[path] = created["id"]
        return self._labels[name]

    def create_draft(self, *, to: str, subject: str, body: str, labels: list[str]) -> str:
        message = EmailMessage()
        message["To"] = to
        message["From"] = formataddr(
            (self.settings.gmail_sender_name or "", self.settings.gmail_sender)
        )
        message["Subject"] = subject
        message.set_content(body)
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()

        draft = self._call("POST", "/drafts", json={"message": {"raw": raw}})
        label_ids = [self.label_id(label) for label in labels]
        if label_ids:
            # TODO: confirm label visibility on drafts in the Gmail UI; fall back to thread labels.
            self._call(
                "POST",
                f"/messages/{draft['message']['id']}/modify",
                json={"addLabelIds": label_ids},
            )
        return draft["id"]


def create_drafts_for_leads(
    session: Session, drafter: GmailDrafter, settings: Settings, *, today: date
) -> int:
    """Draft one email per eligible lead: status=new, no draft yet, score >= threshold, email."""
    stmt = (
        select(Lead)
        .join(Lead.organizer)
        .where(
            Lead.status == LeadStatus.NEW,
            Lead.gmail_draft_id.is_(None),
            Lead.score >= settings.draft_min_score,
        )
        .order_by(Lead.score.desc())
    )
    created = 0
    for lead in session.scalars(stmt):
        organizer: Organizer = lead.organizer
        if not organizer.emails or not organizer.events:
            continue
        upcoming = sorted(
            (e for e in organizer.events if e.start_date and e.start_date >= today),
            key=lambda e: e.start_date,
        )
        event = upcoming[0] if upcoming else organizer.events[-1]
        subject, body = render_email(
            event.lang,
            organizer_name=organizer.name,
            event_title=event.title,
            city=event.city,
            start_date=event.start_date,
            needs=list(lead.needs or []),
            sender_name=settings.gmail_sender_name or settings.gmail_sender,
        )
        lead.gmail_draft_id = drafter.create_draft(
            to=organizer.emails[0],
            subject=subject,
            body=body,
            labels=draft_labels(event.region, event.keyword),
        )
        session.commit()  # persist each draft id immediately: no duplicate drafts on crash
        created += 1
        log.info("draft created for lead %s (%s)", lead.id, organizer.name)
        if created >= settings.max_drafts_per_run:
            break
    return created
