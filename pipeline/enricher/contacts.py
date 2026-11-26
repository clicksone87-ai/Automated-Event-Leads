"""Find contact emails for an organiser website.

Order (cheapest first):
  1. organiser homepage + its contact/impressum page: `mailto:` links and visible emails
  2. Hunter domain search (HUNTER_KEY), only if step 1 found nothing

Only business contact details published for enquiries are collected. Role addresses
(info@, hello@, events@ ...) are ranked first, which is also the safer choice under
GDPR / ePrivacy for EU recipients (see docs/sources-and-terms.md).

Apollo is not a contact source: it returns company facts only (pipeline/enricher/apollo.py).
TODO: verify deliverability (MX lookup) before storing.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup

from pipeline.budget import BudgetExceeded
from pipeline.collectors.base import CollectorError, HttpFetcher
from pipeline.textutils import host_of

log = logging.getLogger(__name__)

HUNTER_URL = "https://api.hunter.io/v2/domain-search"
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}")
IGNORED_DOMAINS = ("example.com", "sentry.io", "wixpress.com", "domain.com", "email.com")
IGNORED_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")
ROLE_PREFIXES = (
    "info", "hello", "hola", "ola", "contact", "contacto", "contato", "kontakt", "events",
    "booking", "press", "team", "office", "bonjour", "ciao",
)  # fmt: skip
CONTACT_LINK_RE = re.compile(
    r"contact|kontakt|contacto|contato|contatti|impressum|imprint|nous-contacter|chi-siamo",
    re.IGNORECASE,
)
PHONE_LABEL_RE = re.compile(
    r"(?:tel(?:efon[eo]?|efone)?|tél|tlf|phone|mobile|cell|whatsapp|wa|call|هاتف|جوال|واتساب)"
    r"[\s:./#-]*(\+?\d[\d\s().-]{6,20}\d)",
    re.IGNORECASE,
)
INTL_PHONE_RE = re.compile(r"(?<!\w)(\+\d{1,3}[\s.-]?\(?\d{1,4}\)?(?:[\s.-]?\d{2,5}){2,4})(?!\w)")
DATE_LIKE_RE = re.compile(r"^\d{4}[-/]\d{2}[-/]\d{2}$")


def normalize_phone(raw: str | None) -> str | None:
    if not raw:
        return None
    text = raw.strip().split("?")[0].split(";")[0]
    if DATE_LIKE_RE.match(text):
        return None
    has_plus = text.startswith("+") or text.startswith("00")
    digits = re.sub(r"\D", "", text)
    if text.startswith("00") and len(digits) > 9:
        digits = digits[2:]
    if not (7 <= len(digits) <= 15) or len(set(digits)) == 1:
        return None
    if len(digits) == 8 and digits.startswith(("19", "20")):  # YYYYMMDD date
        return None
    return f"+{digits}" if has_plus else digits


def _clean_emails(candidates: list[str]) -> list[str]:
    out: list[str] = []
    for email in (e.strip().lower() for e in candidates):
        domain = email.rsplit("@", 1)[-1]
        if (
            EMAIL_RE.fullmatch(email)
            and not email.endswith(IGNORED_SUFFIXES)
            and not any(domain == d or domain.endswith("." + d) for d in IGNORED_DOMAINS)
            and email not in out
        ):
            out.append(email)
    return out


def emails_from_text(text: str) -> list[str]:
    return _clean_emails(EMAIL_RE.findall(text or ""))


def emails_from_html(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    found: list[str] = []
    for a in soup.select('a[href^="mailto:" i]'):
        found.append(str(a["href"])[7:].split("?")[0])
    found.extend(EMAIL_RE.findall(soup.get_text(" ")))
    return _clean_emails(found)


def phones_from_text(text: str) -> list[str]:
    if not text:
        return []
    candidates = [m.group(1) for m in PHONE_LABEL_RE.finditer(text)]
    candidates.extend(m.group(1) for m in INTL_PHONE_RE.finditer(text))
    out: list[str] = []
    for cand in candidates:
        if (phone := normalize_phone(cand)) and phone not in out:
            out.append(phone)
    return out


def phones_from_html(html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    candidates: list[str] = []
    for a in soup.select('a[href^="tel:" i]'):
        candidates.append(str(a["href"])[4:])
    for a in soup.select("a[href]"):
        href = str(a["href"])
        parts = urlsplit(href)
        host = (parts.hostname or "").lower()
        if host in ("wa.me", "www.wa.me") and parts.path.strip("/"):
            candidates.append("+" + parts.path.strip("/").split("/")[0])
        elif host.endswith("whatsapp.com") and (
            phone := parse_qs(parts.query).get("phone", [None])[0]
        ):
            candidates.append("+" + phone.lstrip("+"))
    text = soup.get_text(" ")
    candidates.extend(m.group(1) for m in PHONE_LABEL_RE.finditer(text))
    candidates.extend(m.group(1) for m in INTL_PHONE_RE.finditer(text))
    out: list[str] = []
    for cand in candidates:
        if (phone := normalize_phone(cand)) and phone not in out:
            out.append(phone)
    return out


def rank_emails(emails: list[str], domain: str | None) -> list[str]:
    def key(email: str) -> tuple[int, int]:
        local, _, email_domain = email.partition("@")
        same_domain = bool(domain) and (
            email_domain == domain or email_domain.endswith(f".{domain}")
        )
        return (0 if same_domain else 1, 0 if local.startswith(ROLE_PREFIXES) else 1)

    return sorted(dict.fromkeys(emails), key=key)


@dataclass
class ContactResult:
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    contact_page: str | None = None
    sources: list[str] = field(default_factory=list)
    deferred: bool = False  # Hunter allowance used up; try again on a later run


class ContactFinder:
    def __init__(self, http: HttpFetcher, hunter_key: str = "", apollo_key: str = "") -> None:
        self.http = http
        self.hunter_key = hunter_key
        self.apollo_key = apollo_key

    def find(self, website: str) -> ContactResult:
        result = ContactResult()
        domain = host_of(website)
        try:
            html = self.http.get_html(website)
            result.emails += emails_from_html(html)
            result.phones += phones_from_html(html)
            soup = BeautifulSoup(html, "html.parser")
            for a in soup.select("a[href]"):
                href = urljoin(website, str(a["href"]))
                text = f"{href} {a.get_text(' ', strip=True)}"
                if host_of(href) == domain and CONTACT_LINK_RE.search(text):
                    result.contact_page = href
                    contact_html = self.http.get_html(href)
                    result.emails += emails_from_html(contact_html)
                    result.phones += phones_from_html(contact_html)
                    break
            if result.emails or result.phones:
                result.sources.append("website")
        except CollectorError as exc:
            log.info("contacts: %s", exc)

        if not result.emails and self.hunter_key and domain:
            try:
                result.emails += self.hunter(domain)
                if result.emails:
                    result.sources.append("hunter")
            except CollectorError as exc:
                log.warning("hunter: %s", exc)
            except BudgetExceeded as exc:
                log.info("hunter deferred: %s", exc)
                result.deferred = True

        result.emails = rank_emails(result.emails, domain)[:5]
        result.phones = list(dict.fromkeys(result.phones))[:5]
        return result

    def hunter(self, domain: str, min_confidence: int = 70) -> list[str]:
        data = self.http.get_json(
            HUNTER_URL,
            params={"domain": domain, "limit": 10},
            headers={"X-API-KEY": self.hunter_key},
        )
        return [
            e["value"].lower()
            for e in (data.get("data") or {}).get("emails") or []
            if e.get("value") and (e.get("confidence") or 0) >= min_confidence
        ]
