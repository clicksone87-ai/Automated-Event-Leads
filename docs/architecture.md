# Architecture

## Components

| Component     | Runs where (proposed)                                   | Talks to                                                    |
| ------------- | ------------------------------------------------------- | ----------------------------------------------------------- |
| `pipeline/`   | GitHub Actions cron (`daily-collect.yml`), 02:00 UTC    | Sources, Postgres, Gmail, Sheets, Slack/Resend              |
| Postgres      | Supabase in production, `postgres:16` in Docker locally | Read and written by the pipeline and the API                |
| `api/`        | Any container host (Fly.io, Render or Railway)          | Postgres                                                    |
| `dashboard/`  | Vercel, or a container next to the API                  | `api/`, called only from the Next.js server                 |

The pipeline is a batch job with no server, so it needs no hosting. The dashboard never reads
the database directly. Every read and every status change goes through the API, so validation
and authentication live in one place.

## Data flow

```mermaid
sequenceDiagram
  autonumber
  participant Cron as GitHub Actions (02:00 UTC)
  participant P as pipeline.run
  participant S as Sources (SerpAPI, Reddit, Eventbrite, ...)
  participant DB as Postgres
  participant G as Gmail
  participant H as Human

  Cron->>P: alembic upgrade head, then python -m pipeline.run
  P->>DB: insert runs row (status=running)
  loop each collector x (country, keyword, lang)
    P->>S: fetch (throttled, retried)
    S-->>P: RawEvent[]
  end
  P->>P: normalize (dates, geo, TBA) + dedupe (URL, fuzzy)
  P->>S: enrich organiser from event page (JSON-LD), robots.txt respected
  P->>DB: upsert organizers + events
  P->>S: contacts for new organisers (website, then Hunter)
  P->>DB: score + upsert leads (status untouched)
  P->>G: create drafts for new high-score leads (never sent)
  P->>DB: update runs row (stats, errors, status)
  P-->>Cron: exit 0 / 1, alerts on zero results or high error rate
  H->>G: review and send drafts manually
  H->>DB: (via dashboard and API) mark lead contacted / replied / closed
```

## Data model

```mermaid
erDiagram
  runs ||--o{ events : "first_seen_run_id"
  organizers ||--o{ events : "organizer_id"
  organizers ||--o| leads : "organizer_id (unique)"

  runs { int id PK  string status  json stats  json errors  datetime started_at }
  organizers { int id PK  string name  string normalized_name  string country  string website  json emails  json socials }
  events { int id PK  string url UK  string title  date start_date  date end_date  bool date_tba  string city  string country  string region  string keyword }
  leads { int id PK  int organizer_id UK  string status  float score  json needs  json score_breakdown  string gmail_draft_id }
```

**Identity rules**

- An event is identified by its canonical URL: HTTPS, lowercase host, no tracking parameters, no fragment.
- An organizer is identified by `(normalized_name, country)`. The normalized name has accents, case and legal suffixes removed (GmbH, S.L., Ltd and similar).
- Each organizer has exactly one lead. People own `leads.status`. The pipeline only updates `score`, `needs` and `score_breakdown`.

## Design decisions

- **Imports from the repo root, no installed packages.** Both `pipeline` and `api` are imported from the repo root (`PYTHONPATH=.`), so the API can reuse `pipeline.db.models` without a shared library package. Each project keeps its own `pyproject.toml` and `uv.lock`, so the API image doesn't ship the scraping dependencies.
- **Portable SQL.** Models use JSON and VARCHAR enums, and upserts are select-then-update, so the whole test suite runs on SQLite and production runs on Postgres. See the TODOs in `db/repository.py` for when to switch to `ON CONFLICT`.
- **Discovery through Google.** Eventbrite and Luma are found with SerpAPI `site:` queries rather than by crawling their listings. This is the main control for terms-of-service risk (see `sources-and-terms.md`).
- **Drafts, never sends.** This keeps a person in the loop for deliverability, local law (DE/AT consent rules) and tone.
- **Secrets stay out of logs.** Error strings drop query strings, and the httpx logger is set to WARNING.

## Extending

- **New source:** subclass `Collector` in `pipeline/collectors/`, register it in `collectors/__init__.py`, add a parser test, and add a row to `sources-and-terms.md` before enabling it.
- **New market:** add the country to `config/countries.yaml`, its cities to `cleaner/data/cities.csv` (or rebuild from GeoNames), and keywords and a template if it uses a new language.
- **New lead state:** add it to `LeadStatus`. It's stored as VARCHAR, so no enum migration is needed. Then update the dashboard's `LEAD_STATUSES`.
