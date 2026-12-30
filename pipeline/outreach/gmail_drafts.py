"""Create Gmail drafts (never send) and label them by region / keyword / stage.

    event-leads/region/Europe
    event-leads/keyword/conference
    event-leads/stage/new

A human reviews each draft in Gmail and sends it manually, then moves the lead to
"contacted" in the dashboard. There is intentionally NO send code path in this module,
and tests/test_gmail_drafts.py fails if one appears.

Scopes: gmail.compose (drafts) + gmail.modify (labels on the draft message).

Replies are detected by reading each draft's thread, and move the lead to "replied".
No drafts are made where cold B2B email needs prior consent (docs/sources-and-terms.md).
"""

from __future__ import annotations

import base64
import imaplib
import logging
import re
import ssl
from collections import Counter
from datetime import date
from email.message import EmailMessage
from email.parser import BytesHeaderParser
from email.policy import SMTP, default
from email.utils import formataddr, getaddresses, make_msgid, parseaddr
from pathlib import Path
from string import Template
from typing import NamedTuple

import httpx
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from pipeline.db.models import DraftReservation, Lead, LeadStatus, Organizer
from pipeline.google_oauth import GoogleOAuth
from pipeline.outreach.do_not_contact import Blocklist
from pipeline.outreach.draft_limit import reserve_draft, used_today
from pipeline.outreach.eligibility import needs_consent, outreach_event
from pipeline.privacy import EMAIL
from pipeline.settings import Settings

log = logging.getLogger(__name__)

GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
TEMPLATES_DIR = Path(__file__).parent / "templates"
LABEL_ROOT = "event-leads"


class Draft(NamedTuple):
    id: str
    thread_id: str | None


NEED_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "poster": "event posters",
        "carousel": "social media carousels",
        "graphic_design": "graphic design",
        "branding": "branding and visual identity",
        "ui_ux": "UI/UX design",
        "presentation_design": "presentation design",
        "social_media_design": "social media design",
        "motion_animation": "motion graphics and animation",
        "video_multimedia": "video and multimedia design",
        "illustration_art": "illustration and digital art",
        "advertising_marketing": "advertising and marketing design",
        "ecommerce_design": "e-commerce design",
        "print_publication": "print and publication design",
        "fashion_apparel": "fashion and apparel merch design",
        "email_newsletter": "email and newsletter design",
        "landing_page": "a ticketing landing page",
        "website": "a website",
        "app": "an event app",
        "ticketing": "online ticketing",
        "registration": "online registration",
        "streaming": "live streaming",
        "software": "event software",
    },
    "es": {
        "poster": "carteles para el evento",
        "carousel": "carruseles para redes sociales",
        "graphic_design": "diseño gráfico",
        "branding": "branding e identidad visual",
        "ui_ux": "diseño UI/UX",
        "presentation_design": "diseño de presentaciones",
        "social_media_design": "diseño para redes sociales",
        "motion_animation": "motion graphics y animación",
        "video_multimedia": "diseño de vídeo y multimedia",
        "illustration_art": "ilustración y arte digital",
        "advertising_marketing": "diseño publicitario y de marketing",
        "ecommerce_design": "diseño e-commerce",
        "print_publication": "diseño editorial e impreso",
        "fashion_apparel": "diseño de merchandising y ropa",
        "email_newsletter": "diseño de email y newsletters",
        "landing_page": "una landing page para la venta de entradas",
        "website": "un sitio web",
        "app": "una app para el evento",
        "ticketing": "la venta de entradas en línea",
        "registration": "el registro en línea",
        "streaming": "la retransmisión en directo",
        "software": "software para eventos",
    },
    "pt": {
        "poster": "cartazes para o evento",
        "carousel": "carrosséis para redes sociais",
        "graphic_design": "design gráfico",
        "branding": "branding e identidade visual",
        "ui_ux": "design UI/UX",
        "presentation_design": "design de apresentações",
        "social_media_design": "design para redes sociais",
        "motion_animation": "motion graphics e animação",
        "video_multimedia": "design de vídeo e multimídia",
        "illustration_art": "ilustração e arte digital",
        "advertising_marketing": "design publicitário e de marketing",
        "ecommerce_design": "design de e-commerce",
        "print_publication": "design gráfico e editorial",
        "fashion_apparel": "design de vestuário e brindes",
        "email_newsletter": "design de e-mail e newsletter",
        "landing_page": "uma landing page para venda de ingressos",
        "website": "um site",
        "app": "um aplicativo para o evento",
        "ticketing": "venda de ingressos online",
        "registration": "inscrições online",
        "streaming": "transmissão ao vivo",
        "software": "software para eventos",
    },
    "de": {  # dative, follows "bei"
        "poster": "Event-Plakaten",
        "carousel": "Social-Media-Karussells",
        "graphic_design": "Grafikdesign",
        "branding": "Branding und visueller Identität",
        "ui_ux": "UI/UX-Design",
        "presentation_design": "Präsentationsdesign",
        "social_media_design": "Social-Media-Design",
        "motion_animation": "Motion Graphics und Animation",
        "video_multimedia": "Video- und Multimediadesign",
        "illustration_art": "Illustration und digitaler Kunst",
        "advertising_marketing": "Werbe- und Marketingdesign",
        "ecommerce_design": "E-Commerce-Design",
        "print_publication": "Print- und Publikationsdesign",
        "fashion_apparel": "Mode- und Merch-Design",
        "email_newsletter": "E-Mail- und Newsletter-Design",
        "landing_page": "einer Landingpage für den Ticketverkauf",
        "website": "einer Website",
        "app": "einer Event-App",
        "ticketing": "Online-Ticketing",
        "registration": "der Online-Anmeldung",
        "streaming": "Livestreaming",
        "software": "Event-Software",
    },
    "fr": {
        "poster": "des affiches d'événement",
        "carousel": "des carrousels pour les réseaux sociaux",
        "graphic_design": "du design graphique",
        "branding": "du branding et de l'identité visuelle",
        "ui_ux": "du design UI/UX",
        "presentation_design": "du design de présentations",
        "social_media_design": "du design pour les réseaux sociaux",
        "motion_animation": "du motion design et de l'animation",
        "video_multimedia": "de la vidéo et du multimédia",
        "illustration_art": "de l'illustration et de l'art numérique",
        "advertising_marketing": "du design publicitaire et marketing",
        "ecommerce_design": "du design e-commerce",
        "print_publication": "du design print et éditorial",
        "fashion_apparel": "du design textile et merchandising",
        "email_newsletter": "du design d'emails et newsletters",
        "landing_page": "une landing page de billetterie",
        "website": "un site web",
        "app": "une application pour l'événement",
        "ticketing": "une billetterie en ligne",
        "registration": "les inscriptions en ligne",
        "streaming": "la diffusion en direct",
        "software": "un logiciel événementiel",
    },
    "it": {
        "poster": "locandine per l'evento",
        "carousel": "caroselli per i social",
        "graphic_design": "graphic design",
        "branding": "branding e identità visiva",
        "ui_ux": "design UI/UX",
        "presentation_design": "design di presentazioni",
        "social_media_design": "design per i social media",
        "motion_animation": "motion graphics e animazione",
        "video_multimedia": "design video e multimediale",
        "illustration_art": "illustrazione e arte digitale",
        "advertising_marketing": "design pubblicitario e marketing",
        "ecommerce_design": "design e-commerce",
        "print_publication": "design editoriale e stampa",
        "fashion_apparel": "design di abbigliamento e merchandising",
        "email_newsletter": "design per email e newsletter",
        "landing_page": "una landing page per la vendita dei biglietti",
        "website": "un sito web",
        "app": "un'app per l'evento",
        "ticketing": "biglietteria online",
        "registration": "le iscrizioni online",
        "streaming": "la diretta streaming",
        "software": "un software per eventi",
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


def _draft_message(settings: Settings, to: str, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    message["To"] = to
    message["From"] = formataddr((settings.gmail_sender_name or "", settings.gmail_sender))
    message["Subject"] = subject
    message.set_content(body)
    return message


class ImapDrafter:
    """Append an unsent message to Gmail's advertised Drafts mailbox."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def __enter__(self) -> ImapDrafter:
        self.client = imaplib.IMAP4_SSL(
            "imap.gmail.com", ssl_context=ssl.create_default_context(), timeout=20
        )
        try:
            self.client.login(self.settings.gmail_sender, self.settings.gmail_app_password)
            status, rows = self.client.list()
            self.sent_folder = None
            self.folder = None
            if status == "OK":
                for row in rows:
                    if not isinstance(row, bytes):
                        continue
                    match = re.fullmatch(rb'\(([^)]*)\) (?:NIL|"[^"]*") (.+)', row)
                    if match and b"\\drafts" in match[1].lower().split():
                        self.folder = match[2]
                    if match and b"\\sent" in match[1].lower().split():
                        self.sent_folder = match[2]
            if self.folder:
                return self
            raise RuntimeError("Gmail did not advertise a Drafts folder")
        except Exception:
            self.client.logout()
            raise

    def __exit__(self, *exc: object) -> None:
        self.client.logout()

    def recipient_history(self, addresses: set[str]) -> tuple[dict[str, str], set[str]]:
        """Check only candidate recipients, including mail missing from an older DB backup."""
        drafts: dict[str, str] = {}
        sent: set[str] = set()
        if not addresses:
            return drafts, sent
        if not self.sent_folder:
            raise RuntimeError("Cannot check Gmail Sent folder for duplicates")
        targets = sorted(addresses)
        if any(not a.isascii() or not EMAIL.fullmatch(a) for a in targets):
            raise ValueError("Invalid address in Gmail lookup")
        for folder in (self.folder, self.sent_folder):
            if self.client.select(folder, readonly=True)[0] != "OK":
                raise RuntimeError("Cannot open Gmail folder for duplicate check")
            for i in range(0, len(targets), 12):
                group = targets[i : i + 12]
                query = "OR " * (len(group) - 1) + " ".join(f'TO "{a}"' for a in group)
                status, data = self.client.uid("SEARCH", None, query)
                if status != "OK" or not data or data[0] is None:
                    raise RuntimeError("Gmail recipient search failed")
                uids = data[0].split()
                for offset in range(0, len(uids), 100):
                    batch = uids[offset : offset + 100]
                    status, headers = self.client.uid(
                        "FETCH", b",".join(batch), "(BODY.PEEK[HEADER.FIELDS (TO MESSAGE-ID)])"
                    )
                    records = [entry for entry in headers if isinstance(entry, tuple)]
                    if status != "OK" or len(records) != len(batch):
                        raise RuntimeError("Incomplete Gmail recipient check")
                    for _, raw in records:
                        message = BytesHeaderParser(policy=default).parsebytes(raw)
                        for _, address in getaddresses(message.get_all("To", [])):
                            addr = address.strip().lower()
                            if addr not in addresses:
                                continue
                            if folder == self.sent_folder:
                                sent.add(addr)
                            else:
                                drafts[addr] = str(message.get("Message-ID", "")).strip()
        return drafts, sent

    def create_draft(self, *, to: str, subject: str, body: str, labels: list[str]) -> Draft:
        message = _draft_message(self.settings, to, subject, body)
        message_id = make_msgid(domain="event-leads.local")
        message["Message-ID"] = message_id
        status, _ = self.client.append(
            self.folder, r"(\Draft)", None, message.as_bytes(policy=SMTP)
        )
        if status != "OK":
            raise RuntimeError("Gmail did not accept the draft")
        return Draft(message_id, None)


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

    def create_draft(self, *, to: str, subject: str, body: str, labels: list[str]) -> Draft:
        message = _draft_message(self.settings, to, subject, body)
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
        return Draft(draft["id"], draft["message"].get("threadId"))

    def has_reply(self, thread_id: str) -> bool:
        try:
            thread = self._call(
                "GET",
                f"/threads/{thread_id}",
                params={"format": "metadata", "metadataHeaders": "From"},
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:  # draft or thread deleted
                return False
            raise
        for message in thread.get("messages", []):
            if {"SENT", "DRAFT"} & set(message.get("labelIds", [])):
                continue
            headers = message.get("payload", {}).get("headers", [])
            value = next((h["value"] for h in headers if h["name"].lower() == "from"), "")
            address = parseaddr(value)[1].lower()
            local = address.partition("@")[0]
            own = address == self.settings.gmail_sender.lower()
            if address and not own and local not in ("mailer-daemon", "postmaster"):
                return True
        return False


def mark_replies(session: Session, drafter: GmailDrafter) -> int:
    """Move new/contacted leads whose thread has an incoming message to `replied`."""
    stmt = select(Lead).where(
        Lead.gmail_thread_id.is_not(None),
        Lead.status.in_((LeadStatus.NEW, LeadStatus.CONTACTED)),
    )
    found = 0
    for lead in session.scalars(stmt).all():
        if drafter.has_reply(lead.gmail_thread_id or ""):
            lead.status = LeadStatus.REPLIED
            session.commit()
            found += 1
    return found


def primary_recipient(org: Organizer, sender: str) -> str | None:
    """One valid, non-automated contact per organizer. Never pass a list to To."""
    for value in org.emails or []:
        address = value.strip().lower()
        if (
            not address.isascii()
            or not EMAIL.fullmatch(address)
            or address == sender.strip().lower()
        ):
            continue
        local, domain = address.split("@")
        if local.startswith(".") or local.endswith(".") or ".." in address:
            continue
        if any(
            not label or label.startswith("-") or label.endswith("-") for label in domain.split(".")
        ):
            continue
        if re.fullmatch(
            r"(?:no[._-]?reply|do[._-]?not[._-]?reply|mailer-daemon|postmaster)", local
        ):
            continue
        return address
    return None


def render_introduction(name: str, sender: str, country: str = "") -> tuple[str, str]:
    """Avoid referring to an unverified event, date or location."""
    name = " ".join(name.split()).strip(" -")
    if country in {"ES", "CL", "CO", "PY", "BO", "MX", "EC", "AR", "PE", "UY", "VE"}:
        return (
            f"Diseño para los eventos de {name}" if name else "Diseño para próximos eventos",
            (f"Hola, equipo de {name}:\n\n" if name else "Hola:\n\n")
            + "¿Están preparando algún evento para el que necesiten un cartel, piezas para redes "
            "sociales o una página de registro? Podemos adaptar la misma identidad visual a "
            "todos esos formatos.\n\n"
            "Si les interesa, puedo compartir dos ideas para su próximo evento.\n\n"
            f"Un saludo,\n{sender}\n\n"
            "Si prefieren que no les escribamos más, respondan con la palabra «baja».",
        )
    if country == "IT":
        return (
            f"Grafica per gli eventi di {name}" if name else "Grafica per i prossimi eventi",
            (f"Buongiorno al team di {name},\n\n" if name else "Buongiorno,\n\n")
            + "State preparando un evento per cui servono una locandina, grafiche social o una "
            "pagina di registrazione? Possiamo curare la stessa identità visiva "
            "su tutti i canali.\n\n"
            "Se vi interessa, posso proporvi due idee per il prossimo evento.\n\n"
            f"Un saluto,\n{sender}\n\n"
            "Se preferite non ricevere altri messaggi, rispondete con «cancellami».",
        )
    return (
        f"Event design support for {name}" if name else "Design support for upcoming events",
        (f"Hi {name} team,\n\n" if name else "Hi team,\n\n")
        + "Do you have an upcoming event that needs a poster, social graphics "
        "or a registration page? "
        "We help event teams keep the same look across print, social media and the web.\n\n"
        "If you have a brief in mind, I can share two design ideas for your team to review.\n\n"
        f"Best,\n{sender}\n\n"
        "If you prefer no further messages, please reply with “unsubscribe”.",
    )


def create_drafts_for_leads(
    session: Session, drafter: GmailDrafter | ImapDrafter, settings: Settings, *, today: date
) -> int:
    """Draft one email per eligible lead: status=new, no draft yet, score >= threshold, email."""
    if settings.max_drafts_per_run <= 0 or settings.daily_draft_limit <= 0:
        return 0
    bind = session.get_bind()
    if isinstance(drafter, ImapDrafter) and bind.dialect.name == "postgresql":
        # Keep the lock across the per-lead commits using a separate transaction.
        # PostgreSQL releases it automatically on exit or a worker crash.
        with Session(bind) as guard:
            if not guard.scalar(text("SELECT pg_try_advisory_xact_lock(173502, 1)")):
                log.info("Another worker is checking Gmail")
                return 0
            return _process_queue(session, drafter, settings, today)
    return _process_queue(session, drafter, settings, today)


def _process_queue(
    session: Session, drafter: GmailDrafter | ImapDrafter, settings: Settings, today: date
) -> int:
    stmt = (
        select(Lead)
        .join(Lead.organizer)
        .where(
            Lead.status == LeadStatus.NEW,
            Lead.gmail_draft_id.is_(None),
            Lead.score >= settings.draft_min_score,
        )
        .options(selectinload(Lead.organizer).selectinload(Organizer.events))
        .order_by(Lead.score.desc(), Lead.id)
    )
    blocklist = Blocklist.load(session)
    created = 0
    pending = []
    for lead in session.scalars(stmt):
        organizer: Organizer = lead.organizer
        if not organizer.emails or needs_consent(organizer):
            continue
        if blocklist.blocks(organizer):
            continue
        event = outreach_event(organizer.events, today)
        if event is None and (organizer.events or not settings.draft_without_event):
            continue
        if address := primary_recipient(organizer, settings.gmail_sender):
            pending.append((lead, event, address))

    existing: dict[str, str] = {}
    sent: set[str] = set()
    if isinstance(drafter, ImapDrafter):
        day, used = used_today(session)
        if used >= settings.daily_draft_limit:
            # Even when all slots are taken, an interrupted last write needs reconciliation.
            reserved = set(
                session.scalars(select(DraftReservation.lead_id).where(DraftReservation.day == day))
            )
            pending = [row for row in pending if row[0].id in reserved]
        existing, sent = drafter.recipient_history({address for _, _, address in pending})
        log.info(
            "Checked %d leads against Gmail: %d draft and %d sent recipients",
            len(pending),
            len(existing),
            len(sent),
        )
    recipient_counts = Counter(address for _, _, address in pending)
    seen = set(sent)
    for lead, event, address in pending:
        if address in seen:
            continue
        seen.add(address)
        organizer = lead.organizer
        if address in existing:
            mid = existing[address]
            if mid.endswith("@event-leads.local>") and len(mid) <= 100:
                lead.gmail_draft_id = mid
                if event is not None and session.get(DraftReservation, lead.id) is not None:
                    event.moved_to_drafts_on = event.moved_to_drafts_on or today
                session.commit()
            continue
        if created >= settings.max_drafts_per_run:
            break
        sender = settings.gmail_sender_name or settings.gmail_sender
        if event is None:
            name = organizer.name if recipient_counts[address] == 1 else ""
            subject, body = render_introduction(name, sender, organizer.country)
            labels = [f"{LABEL_ROOT}/stage/new"]
        else:
            subject, body = render_email(
                event.lang,
                organizer_name=organizer.name,
                event_title=event.title,
                city=event.city,
                start_date=event.start_date,
                needs=list(lead.needs or [])[:2],
                sender_name=sender,
            )
            labels = draft_labels(event.region, event.keyword)
        if not reserve_draft(
            session,
            lead.id,
            settings.daily_draft_limit,
            verified_absent=isinstance(drafter, ImapDrafter),
        ):
            if not isinstance(drafter, ImapDrafter) and (
                used_today(session)[1] >= settings.daily_draft_limit
            ):
                break
            continue
        draft = drafter.create_draft(
            to=address,
            subject=" ".join(subject.splitlines()),
            body=body,
            labels=labels,
        )
        lead.gmail_draft_id, lead.gmail_thread_id = draft
        if event is not None:
            event.moved_to_drafts_on = today
        session.commit()  # persist each draft id immediately: no duplicate drafts on crash
        created += 1
        log.info("draft created for lead %s (%s)", lead.id, organizer.name)
        if created >= settings.max_drafts_per_run:
            break
    return created
