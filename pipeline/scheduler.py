"""Run daily or in serialized batches while search credits are available."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import func, or_, select

from pipeline.budget import WINDOW_DAYS, ApiBudget, Limit
from pipeline.db.models import ApiUsage, Run, RunStatus
from pipeline.settings import Settings

log = logging.getLogger("pipeline.scheduler")


def next_run(now: datetime, hour: int) -> datetime:
    at = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    return at if at > now else at + timedelta(days=1)


def main() -> None:
    logging.basicConfig(
        level="INFO", format="%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    )
    # Account request URLs include the SerpAPI key.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    hour = int(os.getenv("RUN_HOUR_UTC") or 2)
    if os.getenv("CONTINUOUS_SEARCH", "").lower() == "true":
        continuous()
        return
    while True:
        target = next_run(datetime.now(UTC), hour)
        log.info("next run at %s", target.isoformat())
        while (left := (target - datetime.now(UTC)).total_seconds()) > 0:
            time.sleep(min(left, 300))  # short naps survive laptop sleep
        code = subprocess.call(
            [sys.executable, "-m", "pipeline.run", "--trigger", "cron"]
        )
        log.info("run finished with exit code %d", code)


def sync_free_searches(settings: Settings, budget: ApiBudget) -> int:
    """Translate SerpAPI's current free balance into a ceiling for the local usage ledger."""
    try:
        response = httpx.get(
            "https://serpapi.com/account.json",
            params={"api_key": settings.serpapi_key},
            timeout=10,
        )
        response.raise_for_status()
        account = response.json()
        if (
            account["plan_name"] == "Free Plan"
            and account["account_status"] == "Active"
        ):
            left = max(
                0,
                min(int(account["plan_searches_left"]), settings.serpapi_monthly_limit),
            )
        else:
            left = 0
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        # Exception text may contain the API key in the account URL.
        log.warning(
            "could not verify SerpAPI free balance, pausing until the next check"
        )
        ceiling = 0
    else:
        cutoff = datetime.now(UTC).date() - timedelta(days=WINDOW_DAYS)
        with budget.session_factory() as session:
            used = (
                session.scalar(
                    select(func.sum(ApiUsage.calls)).where(
                        ApiUsage.provider == "serpapi", ApiUsage.day > cutoff
                    )
                )
                or 0
            )
        ceiling = used + left
        log.info("SerpAPI free searches available: %d", left)
    budget.limits["serpapi"] = Limit(settings.serpapi_daily_limit, ceiling)
    return ceiling


def continuous() -> None:
    from pipeline.db.session import make_sessionmaker
    from pipeline.run import RunOptions, build_queries
    from pipeline.search import configured
    from pipeline.settings import get_settings

    settings = get_settings()
    factory = make_sessionmaker(settings.database_url)
    budget = ApiBudget.from_settings(settings, factory)
    batch = 8
    catalog_size = len(build_queries(RunOptions()))
    providers = configured(settings)
    sync_free = (
        os.getenv("SERPAPI_SYNC_FREE_PLAN", "").lower() == "true"
        and "serpapi" in providers
    )
    while True:
        try:
            midnight = datetime.now(UTC).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            with factory() as session:
                batches = (
                    session.scalar(
                        select(func.count(Run.id)).where(
                            Run.trigger == "continuous",
                            Run.started_at >= midnight,
                            Run.status == RunStatus.SUCCESS,
                            # Earlier workers recorded all-error batches as successful.
                            or_(
                                Run.events_collected > 0,
                                Run.error_count == 0,
                                Run.stats["attempts"].as_integer() > Run.error_count,
                            ),
                        )
                    )
                    or 0
                )
                queue_checked = session.scalar(
                    select(Run.id)
                    .where(
                        Run.trigger == "outreach",
                        Run.started_at >= midnight,
                    )
                    .limit(1)
                )
            offset = batches * batch
            if offset >= catalog_size:
                time.sleep(300)
                continue
            env = os.environ.copy()
            if sync_free:
                env["SERPAPI_MONTHLY_LIMIT"] = str(sync_free_searches(settings, budget))
            remaining = sum(budget.remaining(p) for p in providers)
            if remaining:
                args = [
                    "--trigger",
                    "continuous",
                    "--max-queries",
                    str(batch),
                    "--query-offset",
                    str(offset),
                    "--skip-sheets",
                    "--no-alerts",
                ]
            elif not batches and not queue_checked:
                # Process the existing outreach queue after the daily draft allowance renews.
                args = [
                    "--trigger",
                    "outreach",
                    "--max-queries",
                    "1",
                    "--skip-sheets",
                    "--no-alerts",
                ]
            else:
                time.sleep(300)
                continue
            code = subprocess.call(
                [sys.executable, "-m", "pipeline.run", *args], env=env
            )
            log.info("collection batch finished with exit code %d", code)
        except Exception:
            log.exception("continuous scheduler will retry")
        time.sleep(60)


if __name__ == "__main__":
    main()
