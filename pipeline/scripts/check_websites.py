"""Check stored organiser websites for IT needs, then re-score those leads. No API, no credits.

python -m pipeline.scripts.check_websites               # only lists what would be visited
python -m pipeline.scripts.check_websites --visit       # visits up to --limit websites
"""

from __future__ import annotations

import argparse
import logging
from datetime import UTC, date, datetime

from pipeline.db.models import Organizer
from pipeline.db.session import make_sessionmaker
from pipeline.enricher.site_check import check_organizers, due, make_fetcher
from pipeline.run import RunStats, score_organizers
from pipeline.scoring.needs_tagger import SITE_ISSUES, site_issues
from pipeline.settings import get_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--visit", action="store_true", help="really open the websites")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--countries", default="", help="e.g. GB,CA (default: all except AE)")
    args = parser.parse_args(argv)
    logging.basicConfig(level="INFO", format="%(levelname)-7s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = get_settings()
    countries = [c.strip().upper() for c in args.countries.split(",") if c.strip()]
    with make_sessionmaker(settings.database_url)() as session:
        now = datetime.now(UTC)
        orgs = due(session, now=now, limit=10_000, countries=countries)
        if not countries:  # UAE waits for the legal answer (docs/sources-and-terms.md)
            orgs = [o for o in orgs if o.country != "AE"]
        total = len(orgs)
        orgs = orgs[: max(0, args.limit)]
        if not args.visit:
            for org in orgs:
                print(f"would visit: {org.name} | {org.website}")
            print(f"{len(orgs)} of {total} due websites. Nothing was opened. Add --visit to check.")
            return 0
        http = make_fetcher(settings)
        try:
            ids = check_organizers(session, http, orgs, today=date.today(), now=now)
        finally:
            http.client.close()
        score_organizers(session, ids, date.today(), RunStats())
        session.commit()
        for org_id in sorted(ids):
            if org := session.get(Organizer, org_id):
                status = (org.site_check or {}).get("status")
                issues = "; ".join(SITE_ISSUES[i] for i in site_issues(org))
                print(f"{org.name} | {status} | {issues or 'no confirmed issue'}")
        print(f"{len(ids)} websites checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
