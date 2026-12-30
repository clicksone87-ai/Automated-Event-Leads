"""Read upcoming city listings with a published organization and business inbox."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from html import unescape
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pipeline.collectors.base import Collector, CollectorError, RawEvent
from pipeline.privacy import EMAIL
from pipeline.textutils import fold, host_of

PARIS_DATA = (
    "https://opendata.paris.fr/api/explore/v2.1/catalog/datasets/que-faire-a-paris-/exports/json"
)
HELSINKI_DATA = "https://api.hel.fi/linkedevents/v1/event/"
ROLE = frozenset(
    [
        "info",
        "infos",
        "contact",
        "contacts",
        "event",
        "events",
        "hello",
        "accueil",
        "communication",
        "communications",
        "public",
        "publics",
        "association",
        "production",
        "presse",
        "programmation",
        "bonjour",
        "administration",
        "service",
        "festival",
        "office",
        "marketing",
        "direction",
        "admin",
        "promotion",
        "diffusion",
        "theatre",
        "secretariat",
        "questions",
        "equipe",
        "com",
        "culture",
        "art",
        "partenariat",
        "partenariats",
        "contactpro",
        "relations",
        "rp",
        "coordination",
        "communication.culture",
        "tapahtumat",
        "yhteys",
        "viestinta",
        "tuotanto",
    ]
)


def _text(value: Any) -> str:
    return " ".join(unescape(value).split()) if isinstance(value, str) else ""


def _localized(value: Any) -> str:
    if isinstance(value, dict):
        return _text(value.get("en") or value.get("fi") or value.get("sv"))
    return _text(value)


def _link(value: Any) -> str | None:
    url = _text(value)
    if not url.startswith(("https://", "http://")) or len(url) > 1000:
        return None
    try:
        parsed = urlsplit(url)
        return url if parsed.hostname and not parsed.username else None
    except ValueError:
        return None


def _day(value: str | None, zone: str) -> str | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo:
        dt = dt.astimezone(ZoneInfo(zone))
    return dt.date().isoformat()


def _business_address(value: Any, organization: str) -> str | None:
    """Use the published contact for an organization, including hosted Gmail inboxes."""
    address = _text(value).lower()
    local, _, domain = address.partition("@")
    if not address.isascii() or not EMAIL.fullmatch(address):
        return None
    if domain in {"example.com", "example.org", "example.net"}:
        return None
    prefix = re.split(r"[._+-]", local)[0]
    if local in ROLE or prefix in ROLE:
        return address
    # A festival or association often publishes its own name as its mailbox.
    org = re.sub(r"[^a-z0-9]", "", fold(organization))
    alias = re.sub(r"[^a-z0-9]", "", local)
    if len(org) >= 5 and org == alias:
        return address
    return None


def _paris_phone(value: Any) -> str | None:
    """Single published French landline only. Skip mobile, premium and ambiguous numbers."""
    number = re.sub(r"[\s.-]", "", _text(value))
    number = re.sub(r"^(?:\+33|0033)(?:\(0\))?", "0", number)
    if re.fullmatch(r"0[1-59]\d{8}", number) and len(set(number[1:])) > 1:
        return "+33" + number[1:]
    return None


class CityEvents(Collector):
    """The city API answers the whole market in one request, independent of search credits."""

    country: str

    def fetch(self, country: str, keyword: str, lang: str) -> list[RawEvent]:
        return self.for_day(date.today()) if country == self.country else []

    def for_day(self, today: date) -> list[RawEvent]:
        raise NotImplementedError


class ParisEvents(CityEvents):
    name = "paris_events"
    country = "FR"

    def for_day(self, today: date) -> list[RawEvent]:
        after = today + timedelta(days=14)
        rows = self.http.get_json(
            PARIS_DATA,
            params={
                "where": f"date_start >= date'{after}' and contact_organisation_name is not null "
                "and contact_mail is not null",
                "select": "id, url, title, date_start, date_end, address_city, "
                "contact_organisation_name, contact_mail, contact_phone, contact_url, qfap_tags",
                "order_by": "date_start, id",
            },
        )
        if not isinstance(rows, list):
            raise CollectorError("Unexpected Paris Data response")
        events: list[RawEvent] = []
        for row in rows:
            url = _link(row.get("url"))
            name = _text(row.get("contact_organisation_name"))
            email = _business_address(row.get("contact_mail"), name)
            title = _text(row.get("title"))
            start = _day(row.get("date_start"), "Europe/Paris")
            if not (email and name and title and start and start >= after.isoformat()):
                continue
            if (
                not url
                or host_of(url) != "paris.fr"
                or re.search(r"\b(annulee?|reportee?)\b", fold(title))
            ):
                continue
            tags = _text(row.get("qfap_tags"))
            events.append(
                RawEvent(
                    source=self.name,
                    source_id=str(row["id"]),
                    url=url,
                    title=title,
                    country="FR",
                    city=_text(row.get("address_city")) or "Paris",
                    lang="fr",
                    keyword=tags.split(";")[0][:100] or "événement",
                    start=start,
                    end=_day(row.get("date_end"), "Europe/Paris"),
                    organizer_name=name,
                    organizer_email=email,
                    organizer_phone=_paris_phone(row.get("contact_phone")),
                    organizer_url=_link(row.get("contact_url")),
                    raw={
                        "publisher": "Ville de Paris",
                        "license": "ODbL 1.0",
                        "dataset": "https://opendata.paris.fr/explore/assets/que-faire-a-paris-/",
                    },
                )
            )
        return events


class HelsinkiEvents(CityEvents):
    name = "helsinki_events"
    country = "FI"

    def for_day(self, today: date) -> list[RawEvent]:
        after = today + timedelta(days=14)
        data = self.http.get_json(
            HELSINKI_DATA,
            params={
                "start": after.isoformat(),
                "end": (after + timedelta(days=60)).isoformat(),
                "sort": "-start_time",
                "page_size": 100,
            },
        )
        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise CollectorError("Unexpected Helsinki Linked Events response")
        events: list[RawEvent] = []
        for row in data["data"]:
            if row.get("event_status") != "EventScheduled" or row.get("deleted"):
                continue
            info = row.get("provider_contact_info") or {}
            name = _localized(row.get("provider"))
            email = _business_address(info.get("email") if isinstance(info, dict) else info, name)
            start = _day(row.get("start_time"), "Europe/Helsinki")
            if not email or not start or start < after.isoformat():
                continue
            title = _localized(row.get("name"))
            url = _link(_localized(row.get("info_url")))
            if name and title and url:
                events.append(
                    RawEvent(
                        source=self.name,
                        source_id=str(row["id"]),
                        url=url,
                        title=title,
                        country="FI",
                        lang="en",
                        keyword="event",
                        start=start,
                        end=_day(row.get("end_time"), "Europe/Helsinki"),
                        organizer_name=name,
                        organizer_email=email,
                        raw={
                            "publisher": "City of Helsinki",
                            "license": "CC BY 4.0",
                            "dataset": "https://api.hel.fi/linkedevents/v1/",
                        },
                    )
                )
        return events
