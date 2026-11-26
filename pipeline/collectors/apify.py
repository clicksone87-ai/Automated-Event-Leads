"""Facebook events and Instagram posts through Apify actors. Off unless APIFY_TOKEN is set.

Cost is capped twice: calls per day (pipeline/budget.py) and APIFY_MAX_CHARGE_USD per run, which
Apify enforces. A failed run is never retried, because it may already have been charged.

Meta's terms restrict automated collection, so the business has to accept that before this is
enabled (docs/sources-and-terms.md). Only event facts and the organising account are kept:
no comments, likes, guests or images.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, ClassVar

from pipeline.collectors.base import Collector, CollectorError, HttpFetcher, RawEvent
from pipeline.collectors.web_search import query_place
from pipeline.enricher.contacts import emails_from_text, phones_from_text
from pipeline.enricher.date_text import date_from_snippet
from pipeline.settings import Settings
from pipeline.textutils import fold

API = "https://api.apify.com/v2/actors/{actor}/run-sync-get-dataset-items"


class _ApifyCollector(Collector):
    required_settings: ClassVar[tuple[str, ...]] = ("apify_token",)
    actor: ClassVar[str]

    def __init__(self, settings: Settings, http: HttpFetcher | None = None) -> None:
        http = http or HttpFetcher.from_settings(settings, max_retries=0, timeout=310.0)
        super().__init__(settings, http)

    def run_actor(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        try:
            response = self.http.request(
                "POST",
                API.format(actor=self.actor),
                params={"maxTotalChargeUsd": self.settings.apify_max_charge_usd, "timeout": 240},
                json=payload,
                headers={"Authorization": f"Bearer {self.settings.apify_token}"},
            )
        except CollectorError as exc:
            if exc.status_code in (401, 402, 403):
                raise CollectorError(
                    f"apify refused the run (HTTP {exc.status_code}): "
                    "wrong token, or the free credit is used up",
                    exc.status_code,
                ) from exc
            raise
        data = response.json()
        if not isinstance(data, list):
            raise CollectorError("apify: unexpected response")
        items = [d for d in data if isinstance(d, dict) and not d.get("error")]
        if data and not items:
            reason = data[0].get("errorDescription") if isinstance(data[0], dict) else None
            raise CollectorError(f"apify returned no results: {reason or 'unknown reason'}")
        return items


class ApifyFacebookCollector(_ApifyCollector):
    name: ClassVar[str] = "apify_facebook"
    actor: ClassVar[str] = "apify~facebook-events-scraper"
    max_events: ClassVar[int] = 5  # about $0.013 each on the free plan

    def fetch(self, country: str, keyword: str, lang: str) -> list[RawEvent]:
        query = f"{keyword} {query_place(country, date.today())}"
        items = self.run_actor(
            {"searchQueries": [query], "startUrls": [], "maxEvents": self.max_events}
        )
        return [
            self.parse(i, country, keyword, lang)
            for i in items
            if i.get("url") and i.get("name") and not i.get("isPast") and not i.get("isCanceled")
        ]

    @staticmethod
    def parse(item: dict[str, Any], country: str, keyword: str, lang: str) -> RawEvent:
        location = item.get("location") or {}
        hosts = [h for h in item.get("organizators") or [] if isinstance(h, dict)]
        name = next((h["name"] for h in hosts if h.get("name")), None) or re.sub(
            r"^event by\s+", "", item.get("organizedBy") or "", flags=re.IGNORECASE
        )
        profile = next((h["url"] for h in hosts if h.get("url")), None)
        desc = item.get("description") or ""
        emails = emails_from_text(desc)
        phones = phones_from_text(desc)
        return RawEvent(
            source="apify_facebook",
            source_id=str(item.get("id") or "") or None,
            url=item["url"],
            title=item["name"],
            country=location.get("countryCode") or country,
            keyword=keyword,
            lang=lang,
            start=item.get("utcStartDate"),
            city=location.get("city"),
            address=item.get("address"),
            venue=location.get("name"),
            description=desc[:2000] or None,
            organizer_name=name or None,
            organizer_socials={"facebook": profile} if profile else {},
            organizer_email=emails[0] if emails else None,
            organizer_phone=phones[0] if phones else None,
            raw={"id": item.get("id")},
        )


class ApifyInstagramCollector(_ApifyCollector):
    name: ClassVar[str] = "apify_instagram"
    actor: ClassVar[str] = "apify~instagram-hashtag-scraper"
    max_posts: ClassVar[int] = 20  # about $0.0026 each on the free plan

    def fetch(self, country: str, keyword: str, lang: str) -> list[RawEvent]:
        today = date.today()
        city = query_place(country, today)
        hashtag = re.sub(r"\W", "", fold(f"{keyword}{city}"))
        items = self.run_actor(
            {"hashtags": [hashtag], "resultsType": "posts", "resultsLimit": self.max_posts}
        )
        parsed = (self.parse(i, country, city, keyword, lang, today) for i in items)
        return [e for e in parsed if e]

    @staticmethod
    def parse(
        item: dict[str, Any], country: str, city: str, keyword: str, lang: str, today: date
    ) -> RawEvent | None:
        caption = item.get("caption") or ""
        found = date_from_snippet(caption, today=today)
        owner = item.get("ownerUsername")
        if not found or not owner or not item.get("url"):
            return None
        emails = emails_from_text(caption)
        phones = phones_from_text(caption)
        return RawEvent(
            source="apify_instagram",
            source_id=item.get("shortCode"),
            url=item["url"],
            title=caption.strip().splitlines()[0][:150],
            country=country,
            keyword=keyword,
            lang=lang,
            start=found[0].isoformat(),
            end=found[1].isoformat() if found[1] else None,
            city=city,
            venue=item.get("locationName"),
            description=caption[:500],
            organizer_name=item.get("ownerFullName") or owner,
            organizer_socials={"instagram": f"https://www.instagram.com/{owner}/"},
            organizer_email=emails[0] if emails else None,
            organizer_phone=phones[0] if phones else None,
            raw={"id": item.get("id")},
        )
