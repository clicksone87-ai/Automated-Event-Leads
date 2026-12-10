"""Run the pipeline every day at RUN_HOUR_UTC (default 02:00). The `scheduler` compose service."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta

log = logging.getLogger("pipeline.scheduler")


def next_run(now: datetime, hour: int) -> datetime:
    at = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    return at if at > now else at + timedelta(days=1)


def main() -> None:
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    hour = int(os.getenv("RUN_HOUR_UTC") or 2)
    if os.getenv("CONTINUOUS_SEARCH", "").lower() == "true":
        continuous()
        return
    while True:
        target = next_run(datetime.now(UTC), hour)
        log.info("next run at %s", target.isoformat())
        while (left := (target - datetime.now(UTC)).total_seconds()) > 0:
            time.sleep(min(left, 300))  # short naps survive laptop sleep
        code = subprocess.call([sys.executable, "-m", "pipeline.run", "--trigger", "cron"])
        log.info("run finished with exit code %d", code)


def continuous() -> None:
    from sqlalchemy import func, select

    from pipeline.budget import ApiBudget
    from pipeline.db.models import Run, RunStatus
    from pipeline.db.session import make_sessionmaker
    from pipeline.run import RunOptions, build_queries
    from pipeline.search import configured
    from pipeline.settings import get_settings

    settings = get_settings()
    factory = make_sessionmaker(settings.database_url)
    budget = ApiBudget.from_settings(settings, factory)
    batch = 8
    catalog_size = len(build_queries(RunOptions()))
    while True:
        try:
            midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
            with factory() as session:
                batches = session.scalar(select(func.count(Run.id)).where(
                    Run.trigger == "continuous", Run.started_at >= midnight,
                    Run.status == RunStatus.SUCCESS,
                )) or 0
            remaining = sum(budget.remaining(p) for p in configured(settings))
            offset = batches * batch
            if remaining and offset < catalog_size:
                args = ["--trigger", "continuous", "--max-queries", str(batch),
                        "--query-offset", str(offset), "--skip-sheets", "--no-alerts"]
            elif not batches:
                # Process the existing outreach queue after the daily draft allowance renews.
                args = ["--trigger", "continuous", "--max-queries", "1",
                        "--skip-sheets", "--no-alerts"]
            else:
                time.sleep(300)
                continue
            code = subprocess.call([sys.executable, "-m", "pipeline.run", *args])
            log.info("collection batch finished with exit code %d", code)
        except Exception:
            log.exception("continuous scheduler will retry")
        time.sleep(60)


if __name__ == "__main__":
    main()
