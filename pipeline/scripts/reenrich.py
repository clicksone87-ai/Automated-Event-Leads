"""Re-read stored serpapi_web events and re-score. Uses no search credits (Hunter stays capped).

python -m pipeline.scripts.reenrich
"""

from __future__ import annotations

import logging
from datetime import date

from sqlalchemy import select

from pipeline.budget import ApiBudget
from pipeline.cleaner.normalize import CleanEvent
from pipeline.collectors.base import HttpFetcher
from pipeline.collectors.serpapi_web import better_city, is_listing
from pipeline.db.models import Event
from pipeline.db.session import make_sessionmaker
from pipeline.enricher.contacts import ContactFinder
from pipeline.enricher.organizer import OrganizerEnricher
from pipeline.run import RunStats, find_contacts, persist, score_organizers
from pipeline.settings import get_settings

FIELDS = (
    "source", "url", "title", "country", "region", "keyword", "lang", "start_date", "end_date",
    "date_tba", "city", "venue", "description", "source_id", "raw",
)  # fmt: skip


def main() -> None:
    logging.basicConfig(level="INFO")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = get_settings()
    factory = make_sessionmaker(settings.database_url)
    today = date.today()
    stats = RunStats()
    with factory() as session:
        rows = session.scalars(select(Event).where(Event.source == "serpapi_web")).all()
        events = [
            CleanEvent(**{f: getattr(r, f) for f in FIELDS}) for r in rows if not is_listing(r.url)
        ]
        for event in events:
            event.city = better_city(event.city, event.country, event.title, event.description)
        with HttpFetcher.from_settings(
            settings, budget=ApiBudget.from_settings(settings, factory)
        ) as http:
            OrganizerEnricher(http).enrich(events, today=today)
            ids = persist(session, events, None, stats)  # type: ignore[arg-type]
            session.commit()
            finder = ContactFinder(http, settings.hunter_key, settings.apollo_key)
            find_contacts(session, finder, ids, stats, 100)
        session.commit()
        score_organizers(session, ids, today, stats)
        session.commit()
    dated = sum(e.start_date is not None for e in events)
    print(f"{len(events)} events, {dated} dated, {stats.organizers} organisers")


if __name__ == "__main__":
    main()
