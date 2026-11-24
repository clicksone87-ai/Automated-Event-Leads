"""Small text and URL helpers shared by the cleaner, enricher and scoring steps.

TODO: extend PLATFORM_* as new ticketing sites show up in organiser links.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_WS = re.compile(r"\s+")
_TRACKING_PARAM = re.compile(
    r"^(utm_.*|fbclid|gclid|dclid|mc_cid|mc_eid|_gl|igshid|ref|ref_src|aff)$"
)

SOCIAL_HOSTS: dict[str, str] = {
    "facebook.com": "facebook",
    "fb.com": "facebook",
    "instagram.com": "instagram",
    "x.com": "x",
    "twitter.com": "x",
    "linkedin.com": "linkedin",
    "tiktok.com": "tiktok",
    "youtube.com": "youtube",
    "youtu.be": "youtube",
}
# Ticketing/listing platforms: links there are organiser *profiles*, not their own website.
PLATFORM_LABELS = frozenset({"eventbrite", "ticketmaster", "eventim"})
PLATFORM_HOSTS = (
    "lu.ma",
    "luma.com",
    "meetup.com",
    "dice.fm",
    "ra.co",
    "allevents.in",
    "sympla.com.br",
    "passline.com",
    "linktr.ee",
    "reddit.com",
    "redd.it",
    "google.com",
)

LinkKind = Literal["social", "platform", "website"]


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def fold(text: str) -> str:
    """Case- and accent-insensitive comparison key: ' Zürich ' -> 'zurich'."""
    return _WS.sub(" ", strip_accents(text).casefold()).strip()


def clean_text(value: object, max_len: int | None = None) -> str | None:
    """Collapse whitespace; return None for empty values."""
    if value is None:
        return None
    text = _WS.sub(" ", str(value)).strip()
    if not text:
        return None
    return text[:max_len] if max_len else text


def host_of(url: str | None) -> str | None:
    if not url:
        return None
    netloc = urlsplit(url.strip()).netloc.lower().split("@")[-1].split(":")[0]
    return netloc.removeprefix("www.") or None


def _host_matches(host: str, suffix: str) -> bool:
    return host == suffix or host.endswith("." + suffix)


def social_platform(url: str) -> str | None:
    host = host_of(url) or ""
    return next((name for h, name in SOCIAL_HOSTS.items() if _host_matches(host, h)), None)


def is_platform(url: str) -> bool:
    host = host_of(url) or ""
    if PLATFORM_LABELS.intersection(host.split(".")):
        return True
    return any(_host_matches(host, h) for h in PLATFORM_HOSTS)


def classify_link(url: str | None) -> LinkKind | None:
    if not url or not url.lower().startswith(("http://", "https://")):
        return None
    if social_platform(url):
        return "social"
    if is_platform(url):
        return "platform"
    return "website"


def canonical_url(url: str) -> str:
    """Stable URL for storage/dedupe: https, lowercase host, no fragment/tracking params."""
    parts = urlsplit(url.strip())
    scheme = "https" if parts.scheme in ("", "http", "https") else parts.scheme
    netloc = parts.netloc.lower()
    path = re.sub(r"/{2,}", "/", parts.path)
    if len(path) > 1:
        path = path.rstrip("/")
    query = urlencode(
        sorted(
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if not _TRACKING_PARAM.match(k.lower())
        )
    )
    return urlunsplit((scheme, netloc, path, query, ""))


def strip_query(url: object) -> str:
    """URL without query string, safe to log (query strings may carry API keys)."""
    return str(url).split("?", 1)[0]
