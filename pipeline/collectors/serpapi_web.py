"""SerpAPI: ordinary Google results for event pages hosted on organisers' own sites.

Why not `serpapi_google`: since 2026 the google_events engine returns no event URL, and getting
one costs an extra credit per event. One credit here yields up to ~9 pages, and the organiser
enricher then reads name, website and dates from each page (robots.txt respected).

Social networks, ticketing platforms and known listing sites are dropped: their terms restrict
crawling, and they are not the organiser.

Queries are per city, because country-wide event queries return little. Each full rotation of
the query list moves on to the next of the country's largest cities.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, ClassVar

from pipeline.cleaner.normalize import cities_for_country
from pipeline.collectors.base import Collector, RawEvent
from pipeline.collectors.serpapi_google import google_organic
from pipeline.config import country_name
from pipeline.textutils import classify_link, fold, host_of

TOP_CITIES = 5
ROTATION_DAYS = 27  # 210 queries at 8 a day
LISTING_HOSTS = (
    "concerts50.com", "frontgatetickets.com", "internationalconferencealerts.com",
    "livenation.com", "musicfestivalwizard.com", "thetradeshowcalendar.com",
    "amsterdamtips.com", "conferenceineurope.net", "conferenceineurope.org",
    "conferencenext.com", "eventosecuador.com", "festivalsunited.com", "iamsterdam.com",
    "jds.fr", "routedesfestivals.com", "seetickets.com", "tiketti.fi", "waset.org",
    "wien-ticket.at", "wien.info",
    "agend.as", "cnnbrasil.com.br", "controlhorarioonline.es", "cooperativa.cl",
    "dev.events", "ecalendario.es", "elinformadorve.com", "eltiempo.com", "exhibitionvision.co.uk",
    "exposale.net", "festivalsrock.com", "gaesteliste030.de", "joinnus.com", "lavanguardia.com",
    "maketicket.online", "metalitalia.com", "montevideo.com.uy", "osloexplore.com",
    "plataforma10.com.py", "punkadeka.it", "salsavida.com", "sopitas.com", "technobeatscloud.com",
    "ticket360.com.br", "truecalendar.com", "turismoroma.it", "venga.app", "aqtecuador.com",
    "longliverocknroll.it", "thechanceryhotel.ie", "thegrafton.ie",
    "10times.com", "allconferencealert.com", "allconferencealert.net", "bandsintown.com",
    "conferencealerts.com", "conferenceindex.org", "eventseye.com", "fever.com", "feverup.com",
    "festicket.com", "jambase.com", "neventum.com", "nferias.com", "songkick.com",
    "timeout.com", "tradefairdates.com", "tradeshowintel.com", "tripadvisor.com",
    "wikipedia.org",
)  # fmt: skip


def is_listing(url: str) -> bool:
    host = host_of(url) or ""
    return any(host == h or host.endswith("." + h) for h in LISTING_HOSTS)


# "Festivals in Amsterdam 2027 - Full Calendar", "73 festivals en Juillet", "14 of the Best..."
_ROUNDUP = re.compile(
    r"^(?:the )?(?:top|best)\b|\b\d+ (?:of the )?best\b|"
    r"\b(?:full )?calendar\b|\bcalendario de\b|"
    r"^\d{2,} (?:\w+ ){0,2}(?:events?|festivals?|conferences?|eventos|congresos|konzerte)\b|"
    r"^(?:\w+ ){0,2}(?:events|festivals|conferences|meetups|trade shows|concerts|konzerte|"
    r"congresos|conciertos|eventos|festivales|fiestas) (?:in|en|em|a|near) |"
    r"\bagenda\b.*\b(?:billets|tickets)\b"
)


def is_roundup(title: str) -> bool:
    """A list of many events rather than one event's page."""
    return bool(_ROUNDUP.search(fold(title)))


def better_city(city: str | None, country: str, title: str, description: str | None) -> str | None:
    """The query's city, unless the title names exactly one other large city instead."""
    if not city or _mentions(f"{title} {description or ''}", city):
        return city
    named = [c.name for c in cities_for_country(country)[:30] if _mentions(title, c.name)]
    return named[0] if len(named) == 1 else city


def _mentions(text: str, name: str) -> bool:
    return bool(re.search(rf"\b{re.escape(fold(name))}\b", fold(text)))


class SerpApiWebCollector(Collector):
    name: ClassVar[str] = "serpapi_web"
    required_settings: ClassVar[tuple[str, ...]] = ("serpapi_key",)

    def fetch(self, country: str, keyword: str, lang: str) -> list[RawEvent]:
        today = date.today()
        cities = cities_for_country(country)[:TOP_CITIES]
        city = cities[today.toordinal() // ROTATION_DAYS % len(cities)].name if cities else None
        year = (today + timedelta(days=90)).year
        results = google_organic(
            self.http,
            self.settings.serpapi_key,
            f"{keyword} {city or country_name(country)} {year}",
            lang=lang,
            country=country,
        )
        return [
            self.parse(r, country, city, keyword, lang)
            for r in results
            if r.get("title")
            and classify_link(r.get("link")) == "website"
            and not is_listing(r["link"])
            and not r["link"].lower().split("?")[0].endswith(".pdf")
        ]

    @staticmethod
    def parse(
        item: dict[str, Any], country: str, city: str | None, keyword: str, lang: str
    ) -> RawEvent:
        # Start date stays empty here (TBA); the enricher fills it from the page's JSON-LD.
        return RawEvent(
            source="serpapi_web",
            url=item["link"],
            title=item["title"],
            country=country,
            keyword=keyword,
            lang=lang,
            city=better_city(city, country, item["title"], item.get("snippet")),
            description=item.get("snippet"),
            raw={"position": item.get("position")},
        )
