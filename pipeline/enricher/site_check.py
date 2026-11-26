"""Look at an organiser's own website for signs of IT needs. No API and no credits.

Opens the homepage and, if the next event is on the same site, that event's page. robots.txt is
respected and social networks are never opened, even through a redirect. Only yes/no findings
are stored. None means "could not tell" and never creates a need.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from pipeline.collectors.base import CollectorError, HttpFetcher, looks_js_rendered
from pipeline.db.models import Organizer
from pipeline.outreach.do_not_contact import Blocklist
from pipeline.settings import Settings
from pipeline.textutils import classify_link, fold, host_of, is_platform, social_platform

log = logging.getLogger(__name__)

RECHECK_OK = timedelta(days=90)
RECHECK_FAILED = timedelta(days=1)  # a site counts as broken only after two failures
FAILED = ("down", "missing")
APP_HOSTS = ("apps.apple.com", "itunes.apple.com", "play.google.com")
_TICKETS = re.compile(
    r"\b(tickets?|register|registr\w+|book (?:now|your)|bookings?|rsvp|sign up|"
    r"entradas?|boletos?|inscri\w+|ingressos?|bilhetes?|anmeld\w+|karten|billets?|billetterie|"
    r"bigliett\w+|iscri\w+|biljett\w*|bilety|rejestracja|vstupenky)\b|تذاكر|تسجيل|سجل|احجز"
)
_PARKED = re.compile(
    r"domain (?:name )?(?:is|may be) for sale|buy this domain|parked (?:free|domain)|"
    r"this domain is parked|account (?:has been )?suspended"
)


class _SocialRedirect(httpx.TransportError):
    pass


def _refuse_social(request: httpx.Request) -> None:
    if social_platform(str(request.url)):
        raise _SocialRedirect("redirects to a social network", request=request)


def make_fetcher(settings: Settings, **overrides: Any) -> HttpFetcher:
    client = httpx.Client(
        timeout=settings.request_timeout,
        follow_redirects=True,
        headers={"User-Agent": settings.user_agent},
        event_hooks={"request": [_refuse_social]},
        **overrides,
    )
    return HttpFetcher(
        client=client, delay=settings.request_delay, max_retries=1, user_agent=settings.user_agent
    )


def _finding(status: str, **values: Any) -> dict[str, Any]:
    return {"status": status, **values}


def _page(http: HttpFetcher, url: str) -> tuple[str, str, dict[str, Any] | None]:
    """(html, final url, failure)."""
    if not http.allowed(url):
        return "", url, _finding("unknown", note="robots.txt disallows it")
    try:
        response = http.request("GET", url, headers={"Accept": "text/html,*/*;q=0.8"})
    except httpx.HTTPError:  # not a network failure, e.g. too many redirects
        return "", url, _finding("unknown", note="could not be read")
    except CollectorError as exc:
        if isinstance(exc.__cause__, _SocialRedirect):
            return "", url, _finding("social")
        if exc.status_code in (404, 410):
            return "", url, _finding("missing", note=f"HTTP {exc.status_code}")
        if exc.status_code is None:
            return "", url, _finding("down", note="no answer")
        if exc.status_code >= 500:
            return "", url, _finding("down", note=f"HTTP {exc.status_code}")
        return "", url, _finding("unknown", note=f"HTTP {exc.status_code}")
    final = str(response.url)
    if "html" not in response.headers.get("content-type", "text/html"):
        return "", final, _finding("unknown", note="not a web page")
    return response.text, final, None


def _has_https(http: HttpFetcher, url: str) -> bool | None:
    if url.startswith("https://"):
        return True
    _, final, failure = _page(http, "https://" + url.split("://", 1)[1])
    if failure is None:
        return final.startswith("https://")
    return False if failure["status"] == "down" else None


def _tickets(soup: BeautifulSoup, base: str) -> bool:
    for tag in soup.select("a[href], button, form, iframe[src]"):
        target = urljoin(base, str(tag.get("href") or tag.get("src") or tag.get("action") or ""))
        host = host_of(target) or ""
        if is_platform(target) and host != "linktr.ee" and "google." not in host:
            return True
        path = re.sub(r"[\W_]+", " ", urlsplit(target).path)
        if _TICKETS.search(fold(f"{tag.get_text(' ', strip=True)} {path}")):
            return True
    return False


def check_site(http: HttpFetcher, url: str, event_url: str | None = None) -> dict[str, Any]:
    html, final, failure = _page(http, url)
    if failure:
        return failure
    if is_platform(final):
        return _finding("social")
    soup = BeautifulSoup(html, "html.parser")
    text = fold(soup.get_text(" ", strip=True))
    if len(text) < 1500 and _PARKED.search(text):
        return _finding("parked")
    refresh = soup.find("meta", attrs={"http-equiv": re.compile("^refresh$", re.I)})
    if refresh or soup.find("frameset") or not soup.find(True):
        return _finding("unknown", note="page forwards elsewhere or is empty")

    viewport = soup.find("meta", attrs={"name": re.compile("^viewport$", re.I)})
    shell = looks_js_rendered(html)
    result = _finding(
        "ok",
        https=_has_https(http, final),
        mobile=True if viewport else None if shell else False,
        tickets=None,
        app=None,
    )
    pages = [(soup, final)]
    own_event = bool(event_url) and host_of(event_url) == host_of(final)
    readable = not shell
    if event_url and own_event and event_url.rstrip("/") != final.rstrip("/"):
        page, where, problem = _page(http, event_url)
        if problem or looks_js_rendered(page):
            readable = False
        else:
            pages.append((BeautifulSoup(page, "html.parser"), where))
    if any(host_of(str(a["href"])) in APP_HOSTS for s, _ in pages for a in s.select("a[href]")):
        result["app"] = True
    if any(_tickets(s, base) for s, base in pages):
        result["tickets"] = True
    elif readable and own_event:
        result["tickets"] = False  # only when the event's own page was read too
    return result


def due(session: Session, *, now: datetime, limit: int, countries: list[str]) -> list[Organizer]:
    stmt = (
        select(Organizer)
        .where(Organizer.website.is_not(None))
        .options(selectinload(Organizer.events))
        .order_by(Organizer.site_checked_at.asc().nulls_first(), Organizer.id)
    )
    if countries:
        stmt = stmt.where(Organizer.country.in_(countries))
    blocklist = Blocklist.load(session)
    out = []
    for org in session.scalars(stmt):
        if classify_link(org.website) != "website" or blocklist.blocks(org):
            continue
        if checked := org.site_checked_at:
            checked = checked if checked.tzinfo else checked.replace(tzinfo=UTC)
            last = org.site_check or {}
            unconfirmed = last.get("status") in FAILED and last.get("failures", 0) < 2
            if now - checked < (RECHECK_FAILED if unconfirmed else RECHECK_OK):
                continue
        out.append(org)
    return out[:limit]


def next_event_url(org: Organizer, today: date) -> str | None:
    upcoming = [e for e in org.events if e.start_date and e.start_date >= today]
    return min(upcoming, key=lambda e: e.start_date).url if upcoming else None


def check_organizers(
    session: Session, http: HttpFetcher, orgs: list[Organizer], *, today: date, now: datetime
) -> set[int]:
    """Check and store. Returns the ids to re-score."""
    results: list[tuple[Organizer, dict[str, Any]]] = []
    for org in orgs:
        try:
            result = check_site(http, org.website or "", next_event_url(org, today))
        except Exception as exc:  # one odd site must not stop the rest
            log.warning("site check failed for organizer %s: %s", org.id, type(exc).__name__)
            result = _finding("unknown", note="could not be read")
        results.append((org, result))
    if results and all(r.get("note") == "no answer" for _, r in results) and not _online(http):
        log.error("no website answered: this looks like our connection, nothing was saved")
        return set()
    for org, result in results:
        if result["status"] in FAILED:
            before = org.site_check or {}
            again = before.get("status") in FAILED
            result["failures"] = (before.get("failures", 1) if again else 0) + 1
        org.site_check = result
        org.site_checked_at = now
    session.commit()
    return {org.id for org, _ in results}


def _online(http: HttpFetcher) -> bool:
    try:
        http.client.get("https://example.com/")
    except httpx.HTTPError:
        return False
    return True
