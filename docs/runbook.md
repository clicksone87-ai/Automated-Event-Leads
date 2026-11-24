# Runbook

## Daily run

- **When:** 02:00 UTC, from `.github/workflows/daily-collect.yml`.
- **Where to look:** the GitHub Actions job log, the `runs` table, and the Slack or email alerts.

```sql
-- Last 7 runs
select id, started_at, status, events_collected, events_upserted, error_count,
       stats->>'duplicates' as dupes, stats->'rejected' as rejected
from runs order by started_at desc limit 7;
```

**Healthy run:** `status = success`, `events_collected > 0`, error rate below `ALERT_ERROR_RATE` (30%).

## Alerts and what to do

| Alert | Likely cause | Action |
| --- | --- | --- |
| **Zero events collected** | All collectors were skipped (missing secrets), the provider is down, or the quota ran out | Look for `skipping collector` warnings in the job log. Check SerpAPI usage at serpapi.com/dashboard. Check the `COLLECTORS` repository variable. |
| **High error rate** | Rate limiting (429), an expired token, or a changed response format | `select errors from runs order by id desc limit 1;` A consistent 401 or 403 means rotating the secret. A parse error means updating the collector and its test. |
| **Run FAILED** | A database error, a bad migration, or an unhandled exception | Read the traceback in the job log. Re-run with **Run workflow** after fixing. Runs are idempotent. |
| **Gmail errors** (in `runs.errors`) | Refresh token revoked or expired (tokens for apps in testing mode expire after 7 days) | Generate a new refresh token and update `GMAIL_REFRESH_TOKEN`. Publish the OAuth app to stop it expiring. |

## Common tasks

**Re-run manually, or for a subset:** Actions → *Daily collect* → **Run workflow**. Set collectors to
`serpapi_google`, countries to `DE,ES`, and max queries to `20`.

**Run locally against production data (read carefully):**

```bash
DATABASE_URL=<supabase url> uv run --project pipeline python -m pipeline.run \
  --countries PT --max-queries 5 --skip-drafts --skip-sheets
```

**Add a market:** see "Extending" in `architecture.md`.

**Rotate a secret:** update the GitHub secret (and `.env` locally). Nothing is cached between runs.

**Apply migrations to production:** they run automatically before every daily run. To run them
by hand:

```bash
DATABASE_URL=<supabase url> uv run --project pipeline alembic -c pipeline/alembic.ini upgrade head
```

**Remove an organizer (erasure request):**

```sql
delete from organizers where id = <id>;   -- cascades to the lead; events keep organizer_id = null
```

**TODO:** add the organizer to the suppression list once it exists. See `sources-and-terms.md`.

**Reset a lead that was marked contacted by mistake:** in the dashboard, set its status back on
the Organizers page, or `PATCH /leads/{id} {"status": "new"}`.

## Local stack problems

| Symptom | Fix |
| --- | --- |
| `port is already allocated` | Another project is using 5432, 8000 or 3000. Run `POSTGRES_PORT=55432 API_PORT=18000 DASHBOARD_PORT=13000 docker compose up`. |
| `api` never starts | It waits for `pipeline` to finish. Run `docker compose logs pipeline`. |
| Dashboard shows "Couldn't load data" | The API is down, or `API_URL` is wrong. Check `docker compose ps` and `curl localhost:8000/health`. |
| Start over with empty data | `docker compose down -v && docker compose up --build`. |

## Cost guard rails

- **SerpAPI:** roughly 1 to 2 credits per query, multiplied by the number of countries, languages and keywords (about 200 queries for the full config). Cap the number with `--max-queries`, or trim `keywords.yaml`.
- **Hunter:** looked up at most once per organizer (`contacts_checked_at`), and capped by `--max-contacts`, which defaults to 100.
- **TODO:** a monthly budget check that pauses paid collectors near the plan limit.
