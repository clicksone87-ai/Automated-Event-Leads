"""Run daily or in serialized batches while search credits are available."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from datetime import UTC, date, datetime, timedelta

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from pipeline.budget import WINDOW_DAYS, ApiBudget, Limit
from pipeline.db.models import ApiUsage, Run, RunStatus
from pipeline.settings import Settings

log = logging.getLogger("pipeline.scheduler")
GMAIL_POLL_SECONDS = 300


def next_run(now: datetime, hour: int) -> datetime:
    at = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    return at if at > now else at + timedelta(days=1)


def main() -> None:
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    # Account request URLs include the SerpAPI key.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    hour = int(os.getenv("RUN_HOUR_UTC") or 2)
    if os.getenv("CONTINUOUS_SEARCH", "").lower() == "true":
        from pipeline.db.session import make_sessionmaker
        from pipeline.settings import get_settings

        settings = get_settings()
        if _poll_imap(settings):
            threading.Thread(
                target=_draft_worker,
                args=(settings, make_sessionmaker(settings.database_url)),
                name="gmail-drafts",
                daemon=True,
            ).start()
        continuous()
        return
    while True:
        target = next_run(datetime.now(UTC), hour)
        log.info("next run at %s", target.isoformat())
        while (left := (target - datetime.now(UTC)).total_seconds()) > 0:
            time.sleep(min(left, 300))  # short naps survive laptop sleep
        code = subprocess.call([sys.executable, "-m", "pipeline.run", "--trigger", "cron"])
        log.info("run finished with exit code %d", code)


def _poll_imap(settings: Settings) -> bool:
    return (
        settings.gmail_enabled
        and settings.gmail_auth_mode == "imap"
        and not settings.draft_dry_run
        and settings.daily_draft_limit > 0
        and settings.max_drafts_per_run > 0
    )


def _draft_worker(settings: Settings, factory: sessionmaker[Session]) -> None:
    """Use a fresh connection per check, even while collectors are busy or out of credits."""
    from pipeline.outreach.gmail_drafts import ImapDrafter, create_drafts_for_leads

    while True:
        try:
            with factory() as session, ImapDrafter(settings) as mailbox:
                created = create_drafts_for_leads(session, mailbox, settings, today=date.today())
            log.info("Gmail queue checked, %d drafts created", created)
        except Exception as exc:
            log.warning("Gmail queue check failed (%s), will retry", type(exc).__name__)
        time.sleep(GMAIL_POLL_SECONDS)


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
        if account["plan_name"] == "Free Plan" and account["account_status"] == "Active":
            left = max(
                0,
                min(int(account["plan_searches_left"]), settings.serpapi_monthly_limit),
            )
        else:
            left = 0
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        # Exception text may contain the API key in the account URL.
        log.warning("could not verify SerpAPI free balance, pausing until the next check")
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
    city_feeds = os.getenv("CITY_EVENT_COLLECTORS", "").strip()
    sync_free = os.getenv("SERPAPI_SYNC_FREE_PLAN", "").lower() == "true" and "serpapi" in providers
    while True:
        try:
            now = datetime.now(UTC)
            midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
            with factory() as session:
                city_run = (
                    session.scalar(
                        select(Run)
                        .where(Run.trigger == "city-events", Run.started_at >= midnight)
                        .order_by(Run.started_at.desc())
                        .limit(1)
                    )
                    if city_feeds
                    else None
                )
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
            # Public feeds don't need a web-search balance. Retry a failed fetch or Gmail
            # check at most once per hour. Idempotent upserts and mailbox checks cover retries.
            if city_feeds and (
                city_run is None
                or (
                    (city_run.status != RunStatus.SUCCESS or city_run.error_count)
                    and city_run.started_at <= now - timedelta(hours=1)
                )
            ):
                code = subprocess.call(
                    [
                        sys.executable,
                        "-m",
                        "pipeline.run",
                        "--trigger",
                        "city-events",
                        "--collectors",
                        city_feeds,
                        "--countries",
                        "FR,FI",
                        "--skip-enrich",
                        "--skip-contacts",
                        "--skip-sheets",
                        "--no-alerts",
                    ]
                )
                log.info("city event collection finished with exit code %d", code)
                time.sleep(60)
                continue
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
            elif not _poll_imap(settings) and not batches and not queue_checked:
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
            code = subprocess.call([sys.executable, "-m", "pipeline.run", *args], env=env)
            log.info("collection batch finished with exit code %d", code)
        except Exception:
            log.exception("continuous scheduler will retry")
        time.sleep(60)


if __name__ == "__main__":
    main()
