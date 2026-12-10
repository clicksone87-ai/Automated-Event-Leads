from datetime import date

from pipeline.db.models import Event, Organizer

CONSENT_COUNTRIES = frozenset({"DE", "AT", "AE"})
CONSENT_TLDS = (".de", ".at", ".ae")


def needs_consent(organizer: Organizer) -> bool:
    return organizer.country in CONSENT_COUNTRIES or any(
        email.lower().endswith(CONSENT_TLDS) for email in organizer.emails or []
    )


def outreach_event(events: list[Event], today: date) -> Event | None:
    available = [e for e in events if e.start_date is not None and e.start_date >= today]
    return min(available, key=lambda e: (e.start_date or date.max, e.id), default=None)
