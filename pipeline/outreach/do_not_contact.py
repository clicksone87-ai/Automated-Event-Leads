"""Do-not-contact list: matching organisers get no drafts, contact lookups or website checks.

An entry is an email address, a website domain (covers its subdomains and addresses), or
"name:<COUNTRY>:<normalised name>". Nothing is deleted: this list only blocks contact.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from pipeline.db.models import DoNotContact, Organizer
from pipeline.textutils import classify_link, host_of


def normalize_entry(value: str) -> str:
    """Email or domain as stored. Raises ValueError for anything else."""
    value = value.strip().lower()
    if value.startswith(("http://", "https://")):
        value = host_of(value) or ""
    local, at, domain = value.rpartition("@")
    if (at and not local) or "." not in domain or any(c.isspace() or c in "/:" for c in value):
        raise ValueError("expected an email address or a domain, e.g. info@x.com or x.com")
    return value if at else domain.removeprefix("www.")


def entries_for(org: Organizer) -> list[str]:
    """Everything that identifies an organiser, so it stays blocked if it is found again."""
    entries = [f"name:{org.country}:{org.normalized_name}"]
    if classify_link(org.website) == "website" and (host := host_of(org.website)):
        entries.append(host)
    entries += [e.strip().lower() for e in org.emails or []]
    return list(dict.fromkeys(entries))


class Blocklist:
    def __init__(self, values: set[str]) -> None:
        self.values = values

    @classmethod
    def load(cls, session: Session) -> Blocklist:
        return cls(set(session.scalars(select(DoNotContact.value))))

    def blocks_domain(self, domain: str) -> bool:
        labels = domain.split(".")
        return any(".".join(labels[i:]) in self.values for i in range(len(labels) - 1))

    def blocks(self, org: Organizer) -> bool:
        if not self.values:
            return False
        name, *rest = entries_for(org)
        return name in self.values or any(
            e in self.values or self.blocks_domain(e.rpartition("@")[2]) for e in rest
        )


def block(session: Session, values: list[str], reason: str | None = None) -> None:
    for value in values:
        if session.get(DoNotContact, value) is None:
            session.add(DoNotContact(value=value, reason=reason))
    session.flush()


def unblock(session: Session, values: list[str]) -> int:
    rows = session.scalars(select(DoNotContact).where(DoNotContact.value.in_(values))).all()
    for row in rows:
        session.delete(row)
    session.flush()
    return len(rows)
