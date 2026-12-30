<p align="center">
  <img src="dashboard/public/clicksone-emblem.png" width="54" alt="ClicksOne">
</p>

<h1 align="center">Event Leads</h1>

<p align="center">
  Discover upcoming events, find the organizers behind them, and review outreach in Gmail.
</p>

<p align="center">
  <a href="https://github.com/clicksone87-ai/Automated-Event-Leads/actions/workflows/ci.yml"><img src="https://github.com/clicksone87-ai/Automated-Event-Leads/actions/workflows/ci.yml/badge.svg?branch=main" alt="Continuous integration on main"></a>
  <img src="https://img.shields.io/badge/Python-3.12-67509B?labelColor=242031" alt="Python 3.12">
  <img src="https://img.shields.io/badge/Next.js-15-67509B?labelColor=242031" alt="Next.js 15">
  <img src="https://img.shields.io/badge/PostgreSQL-16-67509B?labelColor=242031" alt="PostgreSQL 16">
</p>

![Event Leads overview with monthly event volume, top cities and lead counts](docs/images/overview.png)

<p align="center"><sub>Dashboard preview with fictional events and organizers</sub></p>

A festival may list ten events under one contact address. Event Leads keeps the listings together under the organizer, scores the opportunity, and prepares a draft for the next eligible event. **You review and send it in Gmail.**

## Quick start

Use Docker with Compose v2 in a fresh checkout. The demo works without provider credentials. Run these commands from the repository root.

```sh
docker compose up -d --build
docker compose run --rm api python -m api.create_user you@example.com
```

Replace `you@example.com` with your sign-in email. Choose a password of at least 10 characters. Running the same command for an existing user resets their password and ends their sessions.

**Load the demo once** in a clean database. This writes sample records, so skip it on a system that already holds real leads.

```sh
docker compose --profile mock run --rm --build pipeline
```

Open the [dashboard](http://localhost:3000), sign in, and choose **Events**. Select an organizer to inspect its contact record.

<details>
<summary><strong>Create a local environment file</strong></summary>

For a new installation, copy [.env.example](.env.example) to `.env` before startup. Keep any existing `.env`. The live and scheduler profiles read this file.

| Shell | Create the file when missing |
| --- | --- |
| PowerShell | `if (-not (Test-Path .env)) { Copy-Item .env.example .env }` |
| Bash | `cp -n .env.example .env` |

</details>

<details>
<summary><strong>Service addresses and port overrides</strong></summary>

These are the host ports in [docker-compose.yml](docker-compose.yml). Run `docker compose ps` to see your active mappings.

| Service | Default | Override |
| --- | --- | --- |
| Dashboard | [localhost:3000](http://localhost:3000) | `DASHBOARD_PORT` |
| FastAPI | [localhost:8000/docs](http://localhost:8000/docs) | `API_PORT` |
| PostgreSQL | `localhost:5432` | `POSTGRES_PORT` changes the host port. Containers use `db:5432`. |

</details>

## Using the dashboard

Start in **Overview** to see how many events the last run added or updated. The totals cover the full database.

<details>
<summary><strong>Event views and draft history</strong></summary>

| View | What you can find |
| --- | --- |
| **Events** · `/events` | Upcoming events that have yet to be used in a draft. |
| **Latest events** · `/events?view=latest` | All saved listings ordered by import time, including past events. |
| **All upcoming** · `/events?view=upcoming` | Upcoming listings across both the inbox and draft history. |
| **Draft events** · `/drafts/events` | Events that supplied the context for a draft. |
| **Drafts created** · `/drafts` | Lead records with a draft reference. Several leads can share an inbox, and a recorded message may have been sent. |

</details>

<details>
<summary><strong>Preview the events inbox</strong></summary>

Filter by date, country or keyword. Event titles open the source listing. Organizer names open the matching record in the CRM.

![Sample events with a date filter, source titles and organizer links](docs/images/events.png)

</details>

<details>
<summary><strong>Lead and contact views</strong></summary>

| View | When to use it |
| --- | --- |
| **All leads** · `/leads` | Find older leads, including those with no upcoming event or public contact details. |
| **Organizers** · `/organizers` | Review new organizers with an upcoming event, an email address and no recorded draft. |
| **All organizers** · `/organizers?view=all` | Find a specific organization even when the email queue is empty. |
| **Leads with email** · `/leads?has_email=true` | Review records with stored email addresses, including draft history. |
| **Leads with phone** · `/leads?has_phone=true` | See the full list of leads with stored phone numbers. |
| **Phone leads** · `/phone-leads` | Review a prepared message for an upcoming event. Verify the number before opening WhatsApp. |

</details>

<details>
<summary><strong>Preview lead scoring and contact controls</strong></summary>

![Sample organizer records with scores, suggested services, contacts and status controls](docs/images/leads.png)

</details>

<details>
<summary><strong>How to record outreach</strong></summary>

Choose a status and press **Save**. The dashboard lets you correct a status later.

| Control | Effect |
| --- | --- |
| `new` | The lead can qualify for a draft. Creating a draft leaves the lead in this state. |
| `contacted` | Use after sending. The first transition records the contact time. |
| `replied` | Record an answer manually with IMAP. The OAuth integration can also detect replies on linked threads. |
| `closed` | Keep the record in history and exclude it from new drafting. |
| **Mark do not contact** | Suppress matching names, domains and email addresses. Review shared domains before applying this action. |
| **Allow contact** | Remove the matching suppression entries. The ordinary eligibility checks still apply. |

</details>

<details>
<summary><strong>How the 100-point lead score works</strong></summary>

The [scoring function](pipeline/scoring/lead_score.py) stores the contribution of each signal. A high score helps prioritize review.

| Signal | Points | Rule |
| --- | --- | --- |
| Time to next event | 35 | Full weight at 15–90 days. The factor is 0.5 for days 0–14, 0.7 for days 91–180 and 0.4 beyond that. No upcoming date scores zero. |
| Event volume | 30 | Six points per stored event, up to five events. |
| Service needs | 20 | Five points per distinct recognized need, capped at four. |
| Website | 15 | Awarded for an independent website. A social profile alone earns zero. |

An explicit [service request](pipeline/it_requests.py) can lift the final score above this calculation. The stored `request` value shows the extra points.

</details>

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

### City events and Gmail drafts

The continuous scheduler accepts `CITY_EVENT_COLLECTORS=paris_events,helsinki_events`.
It reads the public feeds once per UTC day even when search credits are exhausted. The
city job stores upcoming events and published business contacts in Postgres and runs the
Gmail draft queue directly. It skips Sheets, alerts and website crawling. Paris Data
provides the [Paris listings](https://opendata.paris.fr/explore/assets/que-faire-a-paris-/)
under ODbL. [Helsinki Linked Events](https://api.hel.fi/linkedevents/v1/) provides the
Helsinki listings under CC BY 4.0. The collectors do not download images.
Paris listings can supply a published French office line alongside an organization
and its email. The importer skips mobile, premium and ambiguous numbers. A shared
inbox alone cannot add another host's number to an existing organizer.

For the IMAP workflow, set `GMAIL_AUTH_MODE=imap`, `GMAIL_SENDER`, `GMAIL_APP_PASSWORD`
and `GMAIL_SENDER_NAME`. Set `DRAFT_MIN_SCORE=0` to include all scores and
`DRAFT_WITHOUT_EVENT=true` to prepare a general introduction for leads without linked
events. The latter option does not reopen past events. The IMAP queue checks the
recipient against Drafts and Sent before appending any new message. It skips blocked
contacts, consent-restricted markets, non-new leads and duplicate inboxes.
Use `DRAFT_DRY_RUN=true` on the scheduler service to pause Gmail access. Check the
effective Compose override when changing settings. Drafts are reviewed and sent manually.

With `CONTINUOUS_SEARCH=true` and IMAP enabled, the scheduler checks for eligible
leads at startup and five minutes after each check. The worker runs independently
of collection and search credits. If Gmail times out, the next check reads both
Drafts and Sent before retrying an interrupted write. It reuses the same day's
reservation and respects the daily cap, which resets at midnight in Karachi.
Postgres coordinates concurrent checks. To see results, run
`docker compose --profile auto logs --tail 50 scheduler`. The computer must be
awake with Docker, Postgres and network access available.

## Guard rails

- **No automatic sending.** `pipeline/outreach/gmail_drafts.py` has no send code path, and a test enforces this.
- **Source terms.** Every source is classified in [docs/sources-and-terms.md](docs/sources-and-terms.md). Sources marked not approved stay out of `COLLECTORS`.
- **Polite crawling.** Requests are throttled and retried with backoff. Page fetches respect `robots.txt`. Playwright is used only as an opt-in fallback.
- **API keys never reach logs or the `runs` table.** Query strings are removed from error messages.
