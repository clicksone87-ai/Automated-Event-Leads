"""Hard caps on free-tier API calls, persisted in the `api_usage` table.

`HttpFetcher` calls `consume_url()` before every attempt (retries included), so no code path
using it can skip the cap. Monthly caps use a rolling 31-day window because provider billing
cycles start on the signup date, not on the 1st.

Usage is tracked per database: runs against two databases with one key don't see each other.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from pipeline.db.models import ApiUsage
from pipeline.settings import Settings

WINDOW_DAYS = 31
METERED_HOSTS = {
    "serpapi.com": "serpapi",
    "api.hunter.io": "hunter",
    "google.serper.dev": "serper",
    "api.search.brave.com": "brave",
    "api.apify.com": "apify",
    "api.apollo.io": "apollo",
}


class BudgetExceeded(Exception):
    """The free allowance is used up. Not a failure: the run carries on without the provider."""


@dataclass(frozen=True)
class Limit:
    daily: int
    monthly: int
    total: int | None = None  # lifetime, for one-time allowances such as Serper's


class ApiBudget:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        limits: dict[str, Limit],
        *,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
    ) -> None:
        self.session_factory = session_factory
        self.limits = limits
        self._today = today

    @classmethod
    def from_settings(cls, settings: Settings, session_factory: sessionmaker[Session]) -> ApiBudget:
        return cls(
            session_factory,
            {
                "serpapi": Limit(settings.serpapi_daily_limit, settings.serpapi_monthly_limit),
                "hunter": Limit(settings.hunter_daily_limit, settings.hunter_monthly_limit),
                "serper": Limit(
                    settings.serper_daily_limit,
                    settings.serper_daily_limit * WINDOW_DAYS,
                    settings.serper_total_limit,
                ),
                "brave": Limit(settings.brave_daily_limit, settings.brave_monthly_limit),
                "apify": Limit(settings.apify_daily_limit, settings.apify_monthly_limit),
                "apollo": Limit(settings.apollo_daily_limit, settings.apollo_monthly_limit),
            },
        )

    def consume_url(self, url: str) -> None:
        provider = METERED_HOSTS.get(urlsplit(url).hostname or "")
        if provider:
            self.consume(provider)

    def defer(self, provider: str, seconds: float) -> None:
        with self.session_factory.begin() as session:
            row = session.get(ApiUsage, (provider, self._today()), with_for_update=True)
            if row is not None:
                row.retry_at = datetime.now(UTC) + timedelta(seconds=seconds)

    @staticmethod
    def _paused(session: Session, provider: str) -> bool:
        return (
            session.scalar(
                select(ApiUsage.day)
                .where(ApiUsage.provider == provider, ApiUsage.retry_at > datetime.now(UTC))
                .limit(1)
            )
            is not None
        )

    def remaining(self, provider: str) -> int:
        """Calls still allowed today."""
        limit = self.limits[provider]
        today = self._today()
        with self.session_factory() as session:
            if self._paused(session, provider):
                return 0

            def used(*where) -> int:
                total = func.coalesce(func.sum(ApiUsage.calls), 0)
                return session.scalar(select(total).where(ApiUsage.provider == provider, *where))

            left = [
                limit.daily - used(ApiUsage.day == today),
                limit.monthly - used(ApiUsage.day > today - timedelta(days=WINDOW_DAYS)),
            ]
            if limit.total is not None:
                left.append(limit.total - used())
        return max(0, min(left))

    def consume(self, provider: str) -> None:
        """Record one call, or raise BudgetExceeded without recording it."""
        limit = self.limits[provider]
        today = self._today()
        with self.session_factory() as session:
            if self._paused(session, provider):
                raise BudgetExceeded(f"{provider}: waiting for provider retry deadline")
            used_today = session.scalar(
                select(ApiUsage.calls).where(ApiUsage.provider == provider, ApiUsage.day == today)
            )
            used_month = session.scalar(
                select(func.coalesce(func.sum(ApiUsage.calls), 0)).where(
                    ApiUsage.provider == provider,
                    ApiUsage.day > today - timedelta(days=WINDOW_DAYS),
                )
            )
            if (used_today or 0) >= limit.daily:
                raise BudgetExceeded(f"{provider}: daily limit of {limit.daily} calls reached")
            if used_month >= limit.monthly:
                raise BudgetExceeded(
                    f"{provider}: limit of {limit.monthly} calls per {WINDOW_DAYS} days reached"
                )
            if limit.total is not None:
                used = session.scalar(
                    select(func.coalesce(func.sum(ApiUsage.calls), 0)).where(
                        ApiUsage.provider == provider
                    )
                )
                if used >= limit.total:
                    raise BudgetExceeded(f"{provider}: all {limit.total} free calls used")
            if used_today is None:
                session.add(ApiUsage(provider=provider, day=today, calls=1))
            else:
                session.execute(
                    update(ApiUsage)
                    .where(ApiUsage.provider == provider, ApiUsage.day == today)
                    .values(calls=ApiUsage.calls + 1)
                )
            session.commit()
