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
| GET | `/events` | Filter by `region`, `country`, `keyword`, `from`, `to`, `status` or `q`. Use `sort=created_at&order=desc` for newest imports, `upcoming_only=true` for all future dates, or `moved_to_drafts=false` for the upcoming inbox. |
| GET | `/events/stats` | Event counts, months, cities and regions. The latest run's added and updated counts are global. |
| GET | `/events/facets` | Distinct regions, countries and keywords, for dropdowns |
| GET | `/events/{id}` | One event |
| GET | `/organizers` | Filter by `organizer_id`, `q`, `country`, `status`, `min_score`, `has_lead`, `has_email`, `has_phone`, `has_contact` or `need`. Use `phone_ready=true` for the phone queue, `drafted=false` for new email candidates or `drafted=true` for draft history. |
| GET | `/organizers/{id}` | One organizer, with its events and lead |
| GET | `/leads` | Filters: `status`, `min_score` |
| PATCH | `/leads/{id}` | `{"status": "contacted", "notes": "..."}`. Sets `contacted_at` the first time a lead is contacted. |

## Auth

With `AUTH_REQUIRED=true` (the Docker default), every endpoint except `/health` and `/auth` needs a
login session or `API_TOKEN` as `Authorization: Bearer <token>`. Users are stored in Postgres; create
one with `python -m api.create_user`.

## Layout

- `main.py`: the app, CORS settings and router wiring
- `deps.py`: the database session and the token check
- `schemas.py`: Pydantic models
- `routers/`: `events.py`, `organizers.py` and `leads.py`
- `tests/`: SQLite in memory, with seeded data

The API imports `pipeline.db.models`, so both images include `pipeline/`. The API's own dependency
set doesn't include any scraping libraries.
