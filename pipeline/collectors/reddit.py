"""Reddit Data API (OAuth, application-only) search for event announcements.

Setup: create a "script" app at https://www.reddit.com/prefs/apps and fill REDDIT_* in .env.
A descriptive User-Agent is mandatory. Free tier is ~100 requests/minute per client.

Posts rarely carry structured dates, so most events arrive as TBA; the organiser enricher
fills dates from the linked page's JSON-LD when one exists.

ToS: conditional, because commercial use needs Reddit's approval. See docs/sources-and-terms.md.
TODO: restrict to city/event subreddits (r/berlinsocialclub, r/madrid, ...) for precision.
TODO: drop posts whose external link is a known listing site already covered by other sources.
"""

from __future__ import annotations

import time
from typing import Any, ClassVar

from pipeline.collectors.base import Collector, RawEvent
from pipeline.config import country_name

TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
API_URL = "https://oauth.reddit.com"


class RedditCollector(Collector):
    name: ClassVar[str] = "reddit"
    required_settings: ClassVar[tuple[str, ...]] = (
        "reddit_client_id",
        "reddit_client_secret",
        "reddit_user_agent",
    )

    _token: str | None = None
    _token_expires: float = 0.0

    def _headers(self) -> dict[str, str]:
        if not self._token or time.monotonic() > self._token_expires:
            response = self.http.request(
                "POST",
                TOKEN_URL,
                data={"grant_type": "client_credentials"},
                auth=(self.settings.reddit_client_id, self.settings.reddit_client_secret),
                headers={"User-Agent": self.settings.reddit_user_agent},
            )
            payload = response.json()
            self._token = payload["access_token"]
            self._token_expires = time.monotonic() + int(payload.get("expires_in", 3600)) - 60
        return {
            "Authorization": f"Bearer {self._token}",
            "User-Agent": self.settings.reddit_user_agent,
        }

    def fetch(self, country: str, keyword: str, lang: str) -> list[RawEvent]:
        data = self.http.get_json(
            f"{API_URL}/search",
            params={
                "q": f'"{keyword}" {country_name(country)}',
                "sort": "new",
                "t": "month",
                "limit": 50,
                "type": "link",
                "raw_json": 1,
            },
            headers=self._headers(),
        )
        posts = [child["data"] for child in data.get("data", {}).get("children", [])]
        return [self.parse(p, country, keyword, lang) for p in posts if not p.get("over_18")]

    @staticmethod
    def parse(post: dict[str, Any], country: str, keyword: str, lang: str) -> RawEvent:
        external = post.get("url_overridden_by_dest") or ""
        is_external = external.startswith("http") and not any(
            host in external for host in ("reddit.com", "redd.it")
        )
        permalink = f"https://www.reddit.com{post.get('permalink', '')}"
        return RawEvent(
            source="reddit",
            source_id=post.get("name"),
            url=external if is_external else permalink,
            title=post.get("title") or "",
            country=country,
            keyword=keyword,
            lang=lang,
            description=(post.get("selftext") or "")[:2000] or None,
            raw={
                "subreddit": post.get("subreddit"),
                "permalink": permalink,
                "created_utc": post.get("created_utc"),
            },
        )
