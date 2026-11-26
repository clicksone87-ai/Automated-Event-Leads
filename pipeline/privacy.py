"""Email data minimisation for markets in GENERIC_EMAIL_ONLY (docs/sources-and-terms.md).

Only generic business addresses (info@, sales@ ...) may be stored for these countries. Enforced by
the save hooks at the end of pipeline/db/models.py, so it covers every source. Values that were
already stored are never removed by the hooks.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

GENERIC_EMAIL_ONLY = frozenset({"AE"})

# Every word of the part before the @ must be in one of these lists, and at least one in GENERIC.
GENERIC = frozenset(
    [
        "info",
        "information",
        "contact",
        "contactus",
        "hello",
        "hi",
        "sales",
        "enquiry",
        "enquiries",
        "inquiry",
        "inquiries",
        "event",
        "events",
        "eventinfo",
        "office",
        "admin",
        "support",
        "help",
        "helpdesk",
        "booking",
        "bookings",
        "reservation",
        "reservations",
        "ticket",
        "tickets",
        "ticketing",
        "registration",
        "register",
        "press",
        "media",
        "pr",
        "marketing",
        "partners",
        "partnership",
        "partnerships",
        "sponsor",
        "sponsors",
        "sponsorship",
        "exhibitor",
        "exhibitors",
        "exhibit",
        "exhibition",
        "exhibitions",
        "speakers",
        "delegates",
        "visitor",
        "visitors",
        "reception",
        "team",
        "customercare",
        "customerservice",
        "care",
        "service",
        "services",
        "business",
        "commercial",
        "mail",
        "general",
        "conference",
        "expo",
        "festival",
    ]
)
QUALIFIERS = frozenset(
    [
        "uae",
        "dubai",
        "abudhabi",
        "abu",
        "dhabi",
        "sharjah",
        "ajman",
        "fujairah",
        "rak",
        "ras",
        "al",
        "khaimah",
        "ain",
        "uaq",
        "me",
        "mena",
        "gcc",
        "middleeast",
        "intl",
        "international",
        "global",
        "us",
        "the",
        "our",
        "and",
        "customer",
        "web",
        "online",
        "main",
    ]
)
EMAIL = re.compile(r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)+")
REDACTED = "[email removed]"


def is_generic_email(email: str) -> bool:
    email = email.strip().lower()
    if not EMAIL.fullmatch(email):
        return False
    words = [w for w in re.split(r"[^a-z]+", email.partition("@")[0]) if w]
    # letters outside a-z (accents, Arabic) would vanish in the split, so they are not generic
    if not email.partition("@")[0].isascii():
        return False
    return any(w in GENERIC for w in words) and all(w in GENERIC | QUALIFIERS for w in words)


def allowed_emails(country: str | None, emails: Iterable[str]) -> list[str]:
    """`emails` unchanged for ordinary countries; generic ones only for restricted countries."""
    if (country or "").upper() not in GENERIC_EMAIL_ONLY:
        return list(emails)
    return [e for e in emails if is_generic_email(e)]


def redact(country: str | None, value: Any) -> Any:
    """Replace non-generic addresses inside text, lists and dicts of restricted countries."""
    if (country or "").upper() not in GENERIC_EMAIL_ONLY:
        return value
    if isinstance(value, str):
        return EMAIL.sub(lambda m: m[0] if is_generic_email(m[0].rstrip(".")) else REDACTED, value)
    if isinstance(value, list):
        return [redact(country, v) for v in value]
    if isinstance(value, dict):
        return {k: redact(country, v) for k, v in value.items()}
    return value
