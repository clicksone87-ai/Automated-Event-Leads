# api

A FastAPI service over the pipeline's Postgres database. The interactive docs are at `/docs`.

```bash
# from the repo root
uv sync --project api
uv run --project api uvicorn api.main:app --reload    # DATABASE_URL from env or .env
(cd api && uv run pytest)
```

## Endpoints

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/health` | Database ping. Always open, for health probes. |
| GET | `/events` | Filters: `region`, `country`, `keyword`, `from`, `to` (start date), `status` (the organizer's lead status), `q` (title search). Plus `sort`, `order`, `limit` and `offset`. |
| GET | `/events/stats` | KPIs, events by month, top cities and counts by region. Takes the same filters as `/events`. |
| GET | `/events/facets` | Distinct regions, countries and keywords, for dropdowns |
| GET | `/events/{id}` | One event |
| GET | `/organizers` | Filters: `q`, `country`, `status`, `min_score`, `has_email`. Sort by `score`, `events`, `name` or `next_event`. |
| GET | `/organizers/{id}` | One organizer, with its events and lead |
| GET | `/leads` | Filters: `status`, `min_score` |
| PATCH | `/leads/{id}` | `{"status": "contacted", "notes": "..."}`. Sets `contacted_at` the first time a lead is contacted. |

## Auth

If `API_TOKEN` is set, every endpoint except `/health` requires `Authorization: Bearer <API_TOKEN>`.
The dashboard sends the token from the server side. **TODO:** replace this with Supabase Auth JWTs
for per-user access and an audit trail.

## Layout

- `main.py`: the app, CORS settings and router wiring
- `deps.py`: the database session and the token check
- `schemas.py`: Pydantic models
- `routers/`: `events.py`, `organizers.py` and `leads.py`
- `tests/`: SQLite in memory, with seeded data

The API imports `pipeline.db.models`, so both images include `pipeline/`. The API's own dependency
set doesn't include any scraping libraries.
