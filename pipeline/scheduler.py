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
    while True:
        target = next_run(datetime.now(UTC), hour)
        log.info("next run at %s", target.isoformat())
        while (left := (target - datetime.now(UTC)).total_seconds()) > 0:
            time.sleep(min(left, 300))  # short naps survive laptop sleep
        code = subprocess.call([sys.executable, "-m", "pipeline.run", "--trigger", "cron"])
        log.info("run finished with exit code %d", code)


if __name__ == "__main__":
    main()
