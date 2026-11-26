"""Company facts from Apollo's organization enrichment, for leads that already score well.

Off by default: it runs only when `apollo_companies` is named in the collectors AND both
APOLLO_DAILY_LIMIT and APOLLO_MONTHLY_LIMIT are above 0. One lookup costs 1 credit
(https://docs.apollo.io/reference/organization-enrichment). Each website is looked up once and
failed calls are never retried, because they may already have been charged.

Only the facts in `parse` are kept: no people, phone numbers, emails, addresses or revenue.
UAE companies and do-not-contact organisers are never sent to Apollo.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pipeline.collectors.base import CollectorError, HttpFetcher
from pipeline.db.models import Lead, Organizer
from pipeline.outreach.do_not_contact import Blocklist
from pipeline.privacy import GENERIC_EMAIL_ONLY
from pipeline.settings import Settings
from pipeline.textutils import classify_link, clean_text, host_of, social_platform

log = logging.getLogger(__name__)

URL = "https://api.apollo.io/api/v1/organizations/enrich"
MIN_SCORE = 60.0
NO_MATCH = (404, 422)
EMPLOYEE_RANGES = ((10, "1-10"), (50, "11-50"), (200, "51-200"), (1000, "201-1000"))
SOCIALS = {"linkedin": "linkedin_url", "facebook": "facebook_url", "x": "twitter_url"}
# Unambiguous event products only: "Grip", "Splash" or "DICE" could be something else.
TOOLS = {
    "ticketing": re.compile(
        r"\b(eventbrite|ticketmaster|eventim|cvent|experient|bizzabo|swoogo|rainfocus|aventri|"
        r"etouches|stova|ticket ?tailor|eventzilla|pretix|weezevent|billetto|sympla)\b",
        re.IGNORECASE,
    ),
    "app": re.compile(r"\b(whova|eventmobi|guidebook|swapcard|brella)\b", re.IGNORECASE),
}


def is_enabled(settings: Settings) -> bool:
    return bool(
        settings.apollo_key and settings.apollo_daily_limit and settings.apollo_monthly_limit
    )


def make_http(settings: Settings, **overrides: Any) -> HttpFetcher:
    return HttpFetcher.from_settings(settings, max_retries=0, **overrides)


def _employee_range(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return next((label for top, label in EMPLOYEE_RANGES if value <= top), "1000+")


def parse(org: dict[str, Any]) -> dict[str, Any]:
    names = [n for n in org.get("technology_names") or [] if isinstance(n, str)]
    return {
        "source": "apollo",
        "industry": clean_text(org.get("industry"), 100),
        "employees": _employee_range(org.get("estimated_num_employees")),
        "country": clean_text(org.get("country"), 100),
        "tools": {
            need: sorted({n for n in names if pattern.search(n)}) for need, pattern in TOOLS.items()
        },
    }


def _socials(org: dict[str, Any]) -> dict[str, str]:
    found = {name: org.get(key) for name, key in SOCIALS.items()}
    return {
        name: url
        for name, url in found.items()
        if isinstance(url, str) and social_platform(url) == name
    }


def lookup(http: HttpFetcher, key: str, domain: str) -> dict[str, Any] | None:
    """Apollo's organization for `domain`, or None when it has no match."""
    try:
        data = http.get_json(
            URL,
            params={"domain": domain},
            headers={"x-api-key": key, "Accept": "application/json"},
            follow_redirects=False,  # a redirect would carry the key to another host
        )
    except CollectorError as exc:
        if exc.status_code in NO_MATCH:
            return None
        raise
    org = data.get("organization") if isinstance(data, dict) else None
    if not isinstance(org, dict):
        return None
    found = (host_of(f"https://{org.get('primary_domain') or ''}") or "").lower()
    return org if found == domain else None  # a different company: do not mix them up


def pending(session: Session, limit: int) -> list[Organizer]:
    """Best leads first: scored MIN_SCORE or more, own website, never looked up."""
    stmt = (
        select(Organizer)
        .join(Lead, Lead.organizer_id == Organizer.id)
        .where(
            Lead.score >= MIN_SCORE,
            Organizer.website.is_not(None),
            Organizer.company_checked_at.is_(None),
            Organizer.country.not_in(GENERIC_EMAIL_ONLY),
        )
        .order_by(Lead.score.desc(), Organizer.id)
    )
    blocklist = Blocklist.load(session)
    out: list[Organizer] = []
    for org in session.scalars(stmt):
        host = host_of(org.website) or ""
        own_site = classify_link(org.website) == "website" and not host.endswith(".ae")
        if own_site and not blocklist.blocks(org):
            out.append(org)
    return out[:limit]


def enrich_companies(
    session: Session, http: HttpFetcher, key: str, *, limit: int
) -> tuple[int, set[int]]:
    """Returns (companies tried, organizer ids matched). Raises when Apollo refuses or fails."""
    matched: set[int] = set()
    tried = 0
    results: dict[str, dict[str, Any] | None] = {}
    for org in pending(session, limit):
        domain = host_of(org.website) or ""
        session.commit()  # the usage ledger writes from its own session
        if domain not in results:
            tried += 1
            results[domain] = lookup(http, key, domain)
        found = results[domain]
        if found:
            org.company = parse(found)
            org.socials = {**_socials(found), **(org.socials or {})}
            matched.add(org.id)
        org.company_checked_at = datetime.now(UTC)
        session.commit()  # each lookup costs a credit: never lose or repeat one
    log.info("apollo: %d companies looked up, %d leads matched", tried, len(matched))
    return tried, matched
