# pipeline

The batch job behind event-leads. It runs on Python 3.12 and uses uv, httpx, SQLAlchemy 2 and alembic.

```
collect -> normalize -> dedupe -> enrich organizer -> upsert -> contacts -> score -> leads
        -> gmail drafts -> sheets -> alerts
```

## Commands

Run these from the repo root:

```bash
uv sync --project pipeline                                   # add --extra browser for Playwright
uv run --project pipeline alembic -c pipeline/alembic.ini upgrade head
uv run --project pipeline python -m pipeline.run --mock      # no network, no secrets
uv run --project pipeline python -m pipeline.run --help
(cd pipeline && uv run pytest)
```

## Layout

| Path | Purpose |
| --- | --- |
| `collectors/` | Sources. Each one implements `Collector.fetch(country, keyword, lang) -> list[RawEvent]` ([collectors/README.md](collectors/README.md)) |
| `cleaner/normalize.py` | Date parsing and validation, city and country resolution (GeoNames list), the TBA flag, canonical URLs |
| `cleaner/dedupe.py` | Exact-URL and fuzzy (title, date, city) de-duplication |
| `enricher/organizer.py` | Organizer name, website, profile and socials from the event page (JSON-LD first) |
| `enricher/contacts.py` | Emails from the organizer's site and contact page, then Hunter |
| `scoring/needs_tagger.py` | Tags: poster, carousel, landing page, website |
| `scoring/lead_score.py` | Score from 0 to 100, with a stored breakdown |
| `outreach/gmail_drafts.py` | Gmail drafts and labels. **Never sends.** |
| `outreach/templates/` | One email template per language (en, es, pt, de, fr, it) |
| `exports/sheets_sync.py` | Copies the leads table to a Google Sheet |
| `config/*.yaml` | Markets by region, and keywords by language |
| `db/` | Models, session, upserts, alembic migrations |
| `run.py` | Orchestrator and CLI |
| `alerts.py` | Slack or Resend alerts on zero results, a high error rate, or a failed run |

## Conventions

- Every external call goes through `HttpFetcher`, which handles throttling, retries, robots.txt and the optional Playwright fallback.
- Missing credentials mean the step is skipped with a warning. They never crash the run.
- Tests never use the network. HTTP is mocked with `httpx.MockTransport`, and the database is SQLite.

## TODO

- [ ] Recorded API fixtures for each real collector (`tests/fixtures/`)
- [ ] Suppression list for erasure requests, checked in `db/repository.py`
- [ ] Block Gmail drafts for DE and AT (consent rules)
- [ ] Re-check organizer contacts after 90 days
