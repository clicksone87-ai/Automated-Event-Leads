# event-leads

Finds event organisers in **Europe, North America and South America** who are likely to need
design work (posters, social carousels, landing pages, websites). It scores them as leads and
prepares **Gmail drafts** for a human to review. It never sends email on its own.

```
collect -> clean -> enrich -> score -> upsert -> drafts -> alerts      (daily, 02:00 UTC)
```

| Folder        | What it is                                                            | Stack                                        |
| ------------- | --------------------------------------------------------------------- | -------------------------------------------- |
| `pipeline/`   | Collectors, cleaning, enrichment, scoring, outreach drafts, exports   | Python 3.12, uv, httpx, SQLAlchemy 2, alembic |
| `api/`        | Read API for the dashboard, plus lead status updates                  | FastAPI                                      |
| `dashboard/`  | KPIs, charts, a filterable events table, organisers and lead status   | Next.js 15, Tailwind 4, Recharts             |
| `docs/`       | Architecture, terms of service per source, runbook                    | Markdown                                     |

## Architecture

```mermaid
flowchart LR
  subgraph sources["Sources"]
    MK["Mock collector<br/>(local dev)"]
    SP["SerpAPI<br/>Google Events"]
    RD["Reddit Data API"]
    EB["Eventbrite API<br/>(found via SerpAPI)"]
    LU["Luma event pages<br/>(off by default)"]
  end

  subgraph pipeline["pipeline/ (GitHub Actions cron, 02:00 UTC)"]
    C["collectors"] --> N["cleaner.normalize<br/>dates, geo, TBA"]
    N --> D["cleaner.dedupe<br/>URL + fuzzy match"]
    D --> E["enricher.organizer<br/>event page / JSON-LD"]
    E --> U1["upsert events and organizers"]
    U1 --> CT["enricher.contacts<br/>site contact page, Hunter"]
    CT --> S["scoring<br/>needs tags + lead score"]
    S --> U2["upsert leads"]
    U2 --> G["outreach.gmail_drafts"]
    U2 --> X["exports.sheets_sync"]
    U2 --> A["alerts"]
  end

  sources --> C
  U1 & U2 --> PG[("Postgres<br/>(Docker)")]
  PG --> API["api/ FastAPI"]
  API --> DASH["dashboard/ Next.js"]
  G --> GM["Gmail drafts<br/>(human reviews and sends)"]
  X --> GS["Google Sheets"]
  A --> AL["Slack / Resend email"]
```

More detail is in [docs/architecture.md](docs/architecture.md).

## Quick start (Docker, no API keys needed)

```bash
cp .env.example .env        # optional for Docker; the mock run needs no secrets
docker compose up --build
```

This starts four services:

1. `db` runs Postgres 16.
2. `pipeline` is a one-shot job. It runs `alembic upgrade head`, then `python -m pipeline.run --mock`. The mock collector generates about 1,000 realistic events, including some duplicates, TBA dates and dates that should be rejected.
3. `api` runs FastAPI at <http://localhost:8000>. Interactive docs are at <http://localhost:8000/docs>.
4. `dashboard` runs Next.js at <http://localhost:3000>.

If ports 5432, 8000 or 3000 are already in use, choose others:
`POSTGRES_PORT=55432 API_PORT=18000 DASHBOARD_PORT=13000 docker compose up --build`.

Run `docker compose up pipeline` to run the pipeline again. Runs are idempotent: events are
upserted by URL, and a lead's status is never overwritten.

## Local development (without Docker)

Prerequisites: [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 for you), Node 22 and
a Postgres you can reach. `docker compose up db` is enough.

```bash
# Pipeline
uv sync --project pipeline
uv run --project pipeline alembic -c pipeline/alembic.ini upgrade head
uv run --project pipeline python -m pipeline.run --mock --countries DE,ES,BR
(cd pipeline && uv run pytest)

# API (run from the repo root so `pipeline` and `api` are importable)
uv sync --project api
uv run --project api uvicorn api.main:app --reload
(cd api && uv run pytest)

# Dashboard
cd dashboard && npm install && npm run dev   # API_URL defaults to http://localhost:8000
```

Lint everything with `uvx ruff check . && uvx ruff format --check .` and
`(cd dashboard && npm run lint)`.

## Configuration

All configuration comes from environment variables. See [.env.example](.env.example). Each
integration is optional: when its credentials are missing, the integration is skipped and a
warning is logged.

| Concern       | Variables                                                     |
| ------------- | ------------------------------------------------------------- |
| Database      | `DATABASE_URL` (Postgres in Docker) |
| Collectors    | `COLLECTORS`, `REDDIT_*`, `SERPAPI_KEY`, `EVENTBRITE_TOKEN`    |
| Enrichment    | `HUNTER_KEY`, `APOLLO_KEY`                                    |
| Outreach      | `GMAIL_*`, `DRAFT_MIN_SCORE`, `MAX_DRAFTS_PER_RUN`             |
| Export        | `SHEETS_*`                                                    |
| Alerts        | `RESEND_API_KEY`, `ALERT_EMAIL_*`, `SLACK_WEBHOOK_URL`         |

Markets and search terms are set in `pipeline/config/countries.yaml` and
`pipeline/config/keywords.yaml`.

## Guard rails

- **No automatic sending.** `pipeline/outreach/gmail_drafts.py` has no send code path, and a test enforces this.
- **Source terms.** Every source is classified in [docs/sources-and-terms.md](docs/sources-and-terms.md). Sources marked not approved stay out of `COLLECTORS`.
- **Polite crawling.** Requests are throttled and retried with backoff. Page fetches respect `robots.txt`. Playwright is used only as an opt-in fallback.
- **API keys never reach logs or the `runs` table.** Query strings are removed from error messages.

## Project status and TODOs

This is a starter scaffold. Each file has `TODO` comments marking the next steps. The main ones:

- [ ] Real collectors: validate Eventbrite and Luma parsing against live responses, and record fixtures for tests
- [x] Load the full GeoNames `cities15000` file (`pipeline/scripts/build_geonames.py`)
- [x] Re-check contacts after 90 days
- [ ] Apollo enrichment (skipped: free tier only)
- [x] Detect replies from Gmail to move leads to `replied` automatically
- [x] Dashboard login (users stored in Postgres)
- [x] Events from Facebook and Instagram (search, and Apify when a token is set)
- [x] IT service requests
- [x] Serper, Brave (opt-in) and Apify
- [ ] Deployment targets for `api/` and `dashboard/` (Fly.io, Render or Vercel)
