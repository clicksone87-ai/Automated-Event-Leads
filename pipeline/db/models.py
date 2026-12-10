"""SQLAlchemy 2 models: events, organizers, leads and runs.

Types are kept portable (JSON, non-native enums) so tests can run on SQLite while production
runs on Postgres. After changing a model:

    uv run --project pipeline alembic -c pipeline/alembic.ini revision --autogenerate -m "..."

TODO: switch JSON -> JSONB (postgresql.JSONB with_variant) if we start querying inside it.
TODO: soft-delete / GDPR erasure for organizers (requested removals must never be re-added).
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
    inspect,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from pipeline.privacy import allowed_emails, redact


class Base(DeclarativeBase):
    pass


class DraftReservation(Base):
    __tablename__ = "draft_reservations"
    __table_args__ = (UniqueConstraint("day", "slot"),)

    lead_id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date)
    slot: Mapped[int] = mapped_column(Integer)


class LeadStatus(StrEnum):
    NEW = "new"
    CONTACTED = "contacted"
    REPLIED = "replied"
    CLOSED = "closed"


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"


def _str_enum(enum_cls: type[StrEnum], name: str) -> Enum:
    # Stored as VARCHAR + values (not names) so new states don't need a Postgres enum migration.
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        length=20,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Run(Base):
    """One pipeline execution, with per-stage counters for monitoring."""

    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[RunStatus] = mapped_column(
        _str_enum(RunStatus, "run_status"), default=RunStatus.RUNNING
    )
    trigger: Mapped[str] = mapped_column(String(30), default="manual")
    collectors: Mapped[list[str]] = mapped_column(JSON, default=list)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    errors: Mapped[list[str]] = mapped_column(JSON, default=list)
    error_count: Mapped[int] = mapped_column(Integer, default=0)
    events_collected: Mapped[int] = mapped_column(Integer, default=0)
    events_upserted: Mapped[int] = mapped_column(Integer, default=0)


class ApiUsage(Base):
    """Calls per metered provider per UTC day (see pipeline/budget.py)."""

    __tablename__ = "api_usage"

    provider: Mapped[str] = mapped_column(String(50), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    calls: Mapped[int] = mapped_column(Integer, default=0)
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ServiceRequest(TimestampMixin, Base):
    """Someone asking for IT services for an event (pipeline/it_requests.py)."""

    __tablename__ = "service_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(String(1000), unique=True)
    title: Mapped[str] = mapped_column(String(500))
    snippet: Mapped[str | None] = mapped_column(Text)
    platform: Mapped[str] = mapped_column(String(30), index=True)
    country: Mapped[str] = mapped_column(String(2), index=True)
    lang: Mapped[str] = mapped_column(String(5))
    services: Mapped[list[str]] = mapped_column(JSON, default=list)
    score: Mapped[float] = mapped_column(Float, default=0.0, index=True)
    organizer_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizers.id", ondelete="SET NULL", name="fk_service_requests_organizer"),
        index=True,
    )
    contact_email: Mapped[str | None] = mapped_column(String(320))
    contact_phone: Mapped[str | None] = mapped_column(String(60))
    posted: Mapped[str | None] = mapped_column(String(100))
    query: Mapped[str] = mapped_column(String(300))
    first_seen_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL")
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    organizer: Mapped[Organizer | None] = relationship(back_populates="requests")


class User(Base):
    """Dashboard login."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuthSession(Base):
    """A signed-in browser. Only the token's SHA-256 is stored."""

    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DoNotContact(Base):
    """Email, domain or organiser we must not contact (pipeline/outreach/do_not_contact.py)."""

    __tablename__ = "do_not_contact"

    value: Mapped[str] = mapped_column(String(400), primary_key=True)
    reason: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Organizer(TimestampMixin, Base):
    __tablename__ = "organizers"
    __table_args__ = (
        UniqueConstraint("normalized_name", "country", name="uq_organizers_name_country"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    normalized_name: Mapped[str] = mapped_column(String(300), index=True)
    country: Mapped[str] = mapped_column(String(2), default="")
    website: Mapped[str | None] = mapped_column(String(500))
    domain: Mapped[str | None] = mapped_column(String(255), index=True)
    profile_url: Mapped[str | None] = mapped_column(String(1000))
    socials: Mapped[dict] = mapped_column(JSON, default=dict)
    emails: Mapped[list[str]] = mapped_column(JSON, default=list)
    phones: Mapped[list[str]] = mapped_column(JSON, default=list)
    contact_page: Mapped[str | None] = mapped_column(String(1000))
    contacts_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    site_check: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    site_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    company: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    company_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    events: Mapped[list[Event]] = relationship(back_populates="organizer")
    lead: Mapped[Lead | None] = relationship(back_populates="organizer", uselist=False)
    requests: Mapped[list[ServiceRequest]] = relationship(back_populates="organizer")

    @property
    def has_contact(self) -> bool:
        return bool(self.emails or self.phones)


class Event(TimestampMixin, Base):
    __tablename__ = "events"
    moved_to_drafts_on: Mapped[date | None] = mapped_column(Date)

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(50), index=True)
    source_id: Mapped[str | None] = mapped_column(String(255))
    url: Mapped[str] = mapped_column(String(1000), unique=True)
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    start_date: Mapped[date | None] = mapped_column(Date, index=True)
    end_date: Mapped[date | None] = mapped_column(Date)
    date_tba: Mapped[bool] = mapped_column(Boolean, default=False)
    city: Mapped[str | None] = mapped_column(String(200), index=True)
    country: Mapped[str] = mapped_column(String(2), index=True)
    region: Mapped[str] = mapped_column(String(50), index=True)
    venue: Mapped[str | None] = mapped_column(String(300))
    keyword: Mapped[str] = mapped_column(String(100), index=True)
    lang: Mapped[str] = mapped_column(String(5))
    organizer_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizers.id", ondelete="SET NULL"), index=True
    )
    first_seen_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL")
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    raw: Mapped[dict] = mapped_column(JSON, default=dict)

    organizer: Mapped[Organizer | None] = relationship(back_populates="events")


class Lead(TimestampMixin, Base):
    """One lead per organizer. `status` is owned by humans (dashboard); the pipeline only
    updates score/needs, and moves status forward to `replied` when Gmail shows a reply."""

    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(primary_key=True)
    organizer_id: Mapped[int] = mapped_column(
        ForeignKey("organizers.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[LeadStatus] = mapped_column(
        _str_enum(LeadStatus, "lead_status"), default=LeadStatus.NEW, index=True
    )
    score: Mapped[float] = mapped_column(Float, default=0.0, index=True)
    needs: Mapped[list[str]] = mapped_column(JSON, default=list)
    score_breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    gmail_draft_id: Mapped[str | None] = mapped_column(String(100))
    gmail_thread_id: Mapped[str | None] = mapped_column(String(100))
    contacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)

    organizer: Mapped[Organizer] = relationship(back_populates="lead")


# -- email minimisation (pipeline/privacy.py) ---------------------------------------------


def _changed(target: Base, name: str) -> bool:
    return bool(inspect(target).attrs[name].history.added)


def _minimise_organizer(mapper, connection, target: Organizer) -> None:
    if not target.emails or not _changed(target, "emails"):
        return
    before = [e for old in inspect(target).attrs.emails.history.deleted for e in old or []]
    allowed = set(allowed_emails(target.country, target.emails))
    kept = [e for e in target.emails if e in before or e in allowed]
    if kept != target.emails:
        target.emails = kept


def _minimise_request(mapper, connection, target: ServiceRequest) -> None:
    email = target.contact_email
    if email and _changed(target, "contact_email") and not allowed_emails(target.country, [email]):
        target.contact_email = None
    _redact_fields(target, "title", "snippet")


def _minimise_event(mapper, connection, target: Event) -> None:
    _redact_fields(target, "title", "description", "raw")


def _redact_fields(target: Event | ServiceRequest, *names: str) -> None:
    for name in names:
        value = getattr(target, name)
        if value and _changed(target, name):
            clean = redact(target.country, value)
            if clean != value:
                setattr(target, name, clean)


for _model, _hook in (
    (Organizer, _minimise_organizer),
    (ServiceRequest, _minimise_request),
    (Event, _minimise_event),
):
    event.listen(_model, "before_insert", _hook)
    event.listen(_model, "before_update", _hook)
