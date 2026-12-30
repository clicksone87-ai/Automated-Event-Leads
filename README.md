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

<p align="center">
  <a href="#quick-start">Quick start</a> &nbsp; · &nbsp;
  <a href="#using-the-dashboard">Dashboard</a> &nbsp; · &nbsp;
  <a href="#live-collection">Collection</a> &nbsp; · &nbsp;
  <a href="#gmail-drafts">Gmail</a> &nbsp; · &nbsp;
  <a href="#api-reference">API</a> &nbsp; · &nbsp;
  <a href="#configuration">Configuration</a> &nbsp; · &nbsp;
  <a href="#development">Development</a>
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

## Live collection

Use a database without demo records for live outreach. Check the [source policies](docs/sources-and-terms.md) before enabling a provider. The Paris and Helsinki collectors read public listings directly and can run when the search balance is zero.

For a first import, create `.env` from the example and run this command in Bash. In PowerShell, join the lines and remove the trailing backslashes. This job writes to PostgreSQL and skips website enrichment, Gmail, Sheets and alerts. Pause any separate scheduler first.

```sh
docker compose --profile live run --rm --build pipeline-live \
  python -m pipeline.run --collectors paris_events,helsinki_events \
  --countries FR,FI --skip-enrich --skip-contacts \
  --skip-drafts --skip-sheets --no-alerts
```

Open **Latest events** to check the import. Review a sample of the organizers and confirm that the published inboxes belong to them before enabling drafts.

<details>
<summary><strong>What the two city feeds include</strong></summary>

Both sources require a start date at least 14 days away, a named organization and a qualifying public email.

| Source | Selection | Attribution |
| --- | --- | --- |
| [Paris Data](https://opendata.paris.fr/explore/assets/que-faire-a-paris-/) | Uses the event listing, local start date and published organization. Filters canceled or postponed titles. | Ville de Paris · ODbL 1.0 |
| [Linked Events](https://api.hel.fi/linkedevents/v1/) | Checks up to 100 listings in a 60-day window. Retains scheduled events with provider details and a link. | City of Helsinki · CC BY 4.0 |

</details>

<details>
<summary><strong>How listings and business contacts are matched</strong></summary>

| Stage | Rule |
| --- | --- |
| Time zones | The importer converts timestamps to the event city’s calendar date before testing the lead time. |
| Published email | Accepts a recognized role address or an alias that matches the normalized organization name. A Gmail address can qualify. |
| Office line | Paris can supply a single landline. Mobile, premium and ambiguous numbers are skipped. |
| Shared inbox | City feeds reuse an exact inbox within the same country. A co-host with a different name cannot add a phone number through that match. |
| URL match | The [cleaner](pipeline/cleaner/dedupe.py) compares canonical URLs after removing tracking noise. |
| Title match | Within a run, the same city and start date allow a fuzzy title comparison with a default threshold of 90. |
| Repeat import | The [repository](pipeline/db/repository.py) updates an existing event by URL. New URLs can create new records. |
| Lead creation | An organizer with only a phone number can appear in the phone queue before a lead exists. |
| Search coverage | [Markets](pipeline/config/countries.yaml) select countries and languages. [Keywords](pipeline/config/keywords.yaml) supply the phrases for each language. |

</details>

<details>
<summary><strong>Run the scheduler in Docker</strong></summary>

Add these settings to the private `.env` file. Leave provider keys blank to try the public feeds alone.

```dotenv
CONTINUOUS_SEARCH=true
CITY_EVENT_COLLECTORS=paris_events,helsinki_events
DRAFT_DRY_RUN=true
```

```sh
docker compose --profile auto up -d --build scheduler
docker compose --profile auto logs --tail 50 scheduler
```

</details>

<details>
<summary><strong>Scheduling, retries and restarts</strong></summary>

| Job | Behavior |
| --- | --- |
| Daily collection | The Compose scheduler defaults to 02:00 UTC. [Daily collect](.github/workflows/daily-collect.yml) on GitHub runs manually. |
| Continuous search | Enabling continuous mode replaces the daily timer. The scheduler rotates through batches of eight queries within the available budget. |
| City feeds | In continuous mode, a successful import runs once per UTC day. Failed or incomplete attempts can retry after an hour. |
| IMAP queue | In continuous mode, the worker checks on startup and waits five minutes after each check. It can run independently of collection. |
| Configuration changes | After editing `.env`, run `docker compose --profile auto up -d --force-recreate scheduler`. Check local overrides if the behavior differs. |
| Availability | The host must be awake, with Docker, the database and network access available. A GitHub push alone cannot keep the worker running. |

</details>

## Gmail drafts

The [draft worker](pipeline/outreach/gmail_drafts.py) prepares one message per eligible inbox for review. It has no send operation. Check Gmail for the current mailbox count. The CRM keeps the history of drafts it created.

<details>
<summary><strong>Connect a mailbox with IMAP</strong></summary>

Use a dedicated mailbox and keep its app password in the local environment. Start with Gmail paused.

```dotenv
GMAIL_AUTH_MODE=imap
GMAIL_SENDER=
GMAIL_SENDER_NAME=
GMAIL_APP_PASSWORD=
DRAFT_MIN_SCORE=60
MAX_DRAFTS_PER_RUN=1
DAILY_DRAFT_LIMIT=1
DRAFT_DRY_RUN=true
```

Fill in the sender, display name and app password. After reviewing the queue, set `DRAFT_DRY_RUN=false` and recreate the scheduler. Check the first draft in Gmail before raising the limits. [Event templates](pipeline/outreach/templates/) cover English, French, German, Italian, Portuguese and Spanish.

</details>

<details>
<summary><strong>Which leads qualify for a draft?</strong></summary>

| Check | Behavior |
| --- | --- |
| Lead | Requires `new` status, no existing draft reference and a score at or above the threshold. |
| Event | Uses the earliest start date today or later. Past events alone cannot qualify. |
| No event | `DRAFT_WITHOUT_EVENT=true` allows an introduction when the organizer has no linked events. It leaves out event details. |
| Recipient | Selects the first valid email. Skips the sender, automated inboxes and malformed addresses. |
| Consent | The [eligibility rules](pipeline/outreach/eligibility.py) exclude DE, AT and AE and the corresponding email suffixes. |
| Suppression | The [blocklist](pipeline/outreach/do_not_contact.py) takes priority over score and event timing. |
| Mailbox history | The IMAP worker checks recipients in both Drafts and Sent before appending a message. An incomplete lookup stops that attempt. |
| Interrupted write | A retry reconciles the mailbox first. It can recover a stored message ID or reuse the reserved slot when the message is absent. |
| Concurrent workers | A PostgreSQL advisory lock prevents simultaneous IMAP checks against the same database. |
| Daily allowance | The [reservation ledger](pipeline/outreach/draft_limit.py) resets at midnight in Karachi. A reserved slot can still be awaiting confirmation. |

</details>

<details>
<summary><strong>Mailbox settings and limits</strong></summary>

See [the example environment](.env.example) for the complete list. Keep credentials out of version control.

| Setting | Meaning |
| --- | --- |
| `GMAIL_AUTH_MODE` | Use `imap` for mailbox checks. The default `oauth` uses the Gmail API. |
| `GMAIL_SENDER` | Mailbox address used for the draft and to exclude self-addressed outreach. |
| `GMAIL_SENDER_NAME` | Display name in the message. The template uses the mailbox address if the name is blank. |
| `GMAIL_APP_PASSWORD` | Private app password for the IMAP mailbox. |
| `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN` | OAuth credentials for API drafts, labels and thread checks. |
| `DRAFT_DRY_RUN` | Set to `true` to skip Gmail access while continuing collection. |
| `DRAFT_MIN_SCORE` | Defaults to 60. Zero includes all scores that pass the other checks. |
| `MAX_DRAFTS_PER_RUN` | Defaults to 25 newly created messages per pass. |
| `DAILY_DRAFT_LIMIT` | Shared across runs in this database. Accepts 0–500 and defaults to 500. |

</details>

## API reference

Use the [interactive docs](http://localhost:8000/docs) to try a request or inspect [OpenAPI](http://localhost:8000/openapi.json) for the full schema. Examples below use the default API port.

<details>
<summary><strong>Check the database connection</strong></summary>

Run this against the API to verify that it can reach PostgreSQL.

```sh
curl -fsS http://localhost:8000/health
```

```json
{"status":"ok"}
```

</details>

<details>
<summary><strong>Authentication and pagination</strong></summary>

The local Compose stack requires sign-in by default. The [dashboard](dashboard/lib/api.ts) forwards its session from the server.

| Operation | Contract |
| --- | --- |
| `POST /auth/login` | Supply `email` and `password` in a JSON body. On success the response contains a session `token`. |
| `Authorization` | Send `Bearer <token>` with event, organizer and lead requests. Keep it out of URLs. |
| `POST /auth/logout` | Send the session bearer token to end that session. A successful response has status 204. |
| List responses | `items` holds the current page. `total` counts all matches. `limit` and `offset` describe the slice. |
| `limit=100` | Page size defaults to 50. The API accepts values from 1 to 500. |
| `offset=100` | Skip the first 100 matches. Keep filters and sort order unchanged between pages. |

</details>

<details>
<summary><strong>Events, filters and statistics</strong></summary>

These examples use `GET`. Combine query parameters with `&`. The [event router](api/routers/events.py) defines the supported filters.

| Request | Result |
| --- | --- |
| `/events` | All saved listings, with the earliest dated events first. |
| `/events/42` | One event with organizer and lead information when linked. Replace 42 with a saved ID. |
| `/events?sort=created_at&order=desc` | Most recently added events first. |
| `/events?upcoming_only=true` | Events starting today or later, including draft history. |
| `/events?moved_to_drafts=false` | Upcoming events still in the inbox. |
| `/events?moved_to_drafts=true` | Events that have been used for a recorded draft. |
| `/events?q=festival` | Case-insensitive title search, up to 200 characters. |
| `/events?region=Europe` | Listings in a specific region. |
| `/events?country=FR` | Events in France. |
| `/events?keyword=conference` | Matches the stored discovery keyword. |
| `/events?from=2027-01-01&to=2027-01-31` | Listings with a start date in January 2027, including both endpoints. |
| `/events?status=replied` | Events whose organizer has a lead marked as replied. |
| `/events?sort=score&order=desc` | Highest lead scores first. Also supports `title`, `city`, `country`, `keyword`, `start_date` and `created_at`. |
| `/events/facets` | Available countries, regions, keywords and lead statuses. |
| `/events/stats?country=FR` | Filtered event totals, month counts and cities. Lead status counts, average lead score and last-run figures remain global. |

</details>

<details>
<summary><strong>Organizers and contacts</strong></summary>

Use `GET` with the [organizer router](api/routers/organizers.py). The API masks blocked email addresses and phone numbers.

| Request | Result |
| --- | --- |
| `/organizers` | All organizers, including records that have no lead. |
| `/organizers/42` | A single organizer, its lead if present and its events. |
| `/organizers?organizer_id=42` | An exact match in the standard list response. |
| `/organizers?q=studio` | Names containing “studio”, ignoring case. |
| `/organizers?country=ES&status=new` | Spanish organizers whose leads are still new. |
| `/organizers?has_lead=true` | Organizer records linked to leads, even without an upcoming event. |
| `/organizers?has_contact=true` | Records with a stored email address or phone number. |
| `/organizers?has_lead=true&has_contact=false` | Leads that need contact research. |
| `/organizers?has_email=true` | Organizers with at least one stored email. |
| `/organizers?has_phone=true&has_email=false` | Phone contacts without an email address. |
| `/organizers?phone_ready=true` | Records eligible for a prepared phone message. |
| `/organizers?drafted=false` | Candidates for upcoming events before Gmail checks and the configured score threshold. |
| `/organizers?drafted=true` | Records linked to a stored draft ID. |
| `/organizers?min_score=75` | Only leads scoring at least 75. |
| `/organizers?need=design` | Any design need. Use `it` for technology services. |
| `/organizers?need=landing_page` | A specific [service tag](pipeline/scoring/needs_tagger.py). |
| `/organizers?need=asked` | Organizations with a linked request for services. |
| `/organizers?sort=next_event&order=asc` | Soonest upcoming date first. Other sort fields are `score`, `events` and `name`. |
| `/organizers/countries?has_lead=true` | Country codes for lead filters, including organizers without event records. |

</details>

<details>
<summary><strong>Lead history and updates</strong></summary>

Use a test record for writes. The [lead router](api/routers/leads.py) and [schemas](api/schemas.py) specify the accepted fields.

| Request | Behavior |
| --- | --- |
| `GET /leads` | Returns lead records in descending score order. |
| `GET /leads?status=new&min_score=60` | New leads that meet an example score threshold. |
| `GET /leads/42` | Returns needs, score breakdown, notes and the draft reference for a lead ID. |
| `GET /leads/draft-allowance` | `used` counts reserved slots for the day. `limit` is the configured daily allowance. |
| `PATCH /leads/42` | Send `{"status":"contacted"}` to record outreach. |
| `PATCH /leads/42` | Send `{"notes":"Call after the program is published."}` to change notes independently of status. |
| `PATCH /organizers/42` | Send `{"do_not_contact":true}` with the organizer ID, which can differ from the lead ID. |

</details>

<details>
<summary><strong>Common API responses</strong></summary>

| Status | What to check |
| --- | --- |
| `401` | Check the session or API token. On the login route, verify the email and password. |
| `404` | Check the resource type and ID against a fresh list response. |
| `422` | Inspect `detail` for a bad date, sort key, status or empty update body. |
| `429` | The API temporarily blocks an email after five recent failed logins. Wait for the 15-minute window to clear. |

</details>

## Configuration

Use [.env.example](.env.example) as a starting point. Values set on the running process take precedence over the local file. Docker Compose can also supply service-specific overrides. Keep the real `.env`, contact exports and database backups private.

<details>
<summary><strong>Pipeline command reference</strong></summary>

Run `uv run --project pipeline python -m pipeline.run --help` at the repository root. Each flag below applies to one invocation.

| Flag | Effect |
| --- | --- |
| `--mock` | Generate sample events and bypass enrichment, Gmail and Sheets. Add `--no-alerts` if alerts are configured. |
| `--collectors paris_events,helsinki_events` | Choose collectors explicitly for this run. |
| `--countries FR,FI` | Limit markets using two-letter country codes. |
| `--langs fr,en` | Restrict the languages used to build queries. |
| `--max-queries 8` | Limit query combinations. One combination may require several provider calls. |
| `--query-offset 8` | Rotate the interleaved search list before selecting the next batch. |
| `--skip-enrich` | Skip the organizer lookup on event pages. |
| `--skip-contacts` | Skip the website and contact-provider stage. Published source contacts can still be stored. |
| `--skip-drafts` | Bypass the Gmail integration for this process. A separate scheduler remains active. |
| `--skip-sheets` | Keep this run from copying leads to a spreadsheet. |
| `--no-alerts` | Skip operational email and Slack alerts for this run. |
| `--browser-fallback` | Allow the optional Playwright renderer for supported page fetches. Install the browser extra and Chromium first. |
| `--trigger manual-review` | Store a label in `runs.trigger` for later inspection. |
| `--log-level WARNING` | Choose a Python log level. The default is `INFO`. |

</details>

<details>
<summary><strong>Storage, login and service settings</strong></summary>

| Setting | Purpose |
| --- | --- |
| `DATABASE_URL` | Connection string for local Python processes. Compose supplies a separate internal URL to services. |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Set these before initializing a new database volume. The sample credentials are for local development. |
| `AUTH_REQUIRED` | The default Compose API requires login. Keep the API and dashboard settings consistent when overriding it. |
| `API_TOKEN` | Optional bearer credential for direct API clients. Keep it on the server. |
| `API_URL` | Next.js uses this server-side address. It defaults to `http://localhost:8000` outside Docker. |
| `API_CORS_ORIGINS` | Comma-separated browser origins. Compose derives its origin from the dashboard port. |
| `COOKIE_SECURE` | Set to `true` for HTTPS sessions. Local HTTP development defaults to `false`. |
| `RUN_HOUR_UTC` | Hour from 0 to 23 in daily mode. Defaults to 2. |
| `LIVE_COLLECTORS` | Overrides the Compose live worker’s collector list. A direct Python run reads `COLLECTORS`. |

</details>

<details>
<summary><strong>Search and network settings</strong></summary>

| Setting | Purpose |
| --- | --- |
| `SEARCH_PROVIDERS` | Try providers in order. The default is `serper,serpapi`. Missing keys are skipped. |
| `SERPER_KEY` | Enables Serper requests when included in the provider order. |
| `SERPAPI_KEY` | Used for SerpAPI web and event queries. |
| `SERPAPI_SYNC_FREE_PLAN` | When enabled, continuous mode verifies the active free balance. Unverified balances pause SerpAPI searches. |
| `REQUEST_DELAY_SECONDS` | Minimum request spacing for the shared fetcher. Default 1.5 seconds. |
| `MAX_RETRIES` | Default 3 retries for eligible network errors and response codes. |
| `REQUEST_TIMEOUT_SECONDS` | The shared fetcher uses 20 seconds by default. |
| `HTTP_USER_AGENT` | Identify your crawler and provide a real contact URL. Page requests respect `robots.txt`. |

</details>

<details>
<summary><strong>Provider budgets</strong></summary>

The [usage ledger](pipeline/budget.py) tracks calls per database and counts retries. Daily budgets use UTC. Monthly limits use a rolling 31-day window. Check your own plan before enabling a provider.

| Setting | Purpose |
| --- | --- |
| `SERPAPI_DAILY_LIMIT`, `SERPAPI_MONTHLY_LIMIT` | Default ceilings of 8 and 240 calls. |
| `SERPAPI_MAX_PAGES` | Defaults to one page per query. Additional result pages consume calls. |
| `SERPER_DAILY_LIMIT`, `SERPER_TOTAL_LIMIT` | Daily and lifetime ceilings of 25 and 2,400 calls. |
| `HUNTER_DAILY_LIMIT`, `HUNTER_MONTHLY_LIMIT` | Defaults of 5 and 45 contact lookups. |
| `APOLLO_DAILY_LIMIT`, `APOLLO_MONTHLY_LIMIT` | Both default to zero. Company enrichment also requires the collector and key. |
| `APIFY_DAILY_LIMIT`, `APIFY_MONTHLY_LIMIT` | Defaults of 0 and 60. Review source conditions before enabling. |
| `APIFY_MAX_CHARGE_USD` | The Apify request supplies this ceiling per actor run. Default 0.07. |
| `APIFY_EVENTS_PER_RUN` | Limits how many discovered events the Facebook enrichment step checks. Default 5. |

</details>

<details>
<summary><strong>Optional services and alerts</strong></summary>

| Setting | Purpose |
| --- | --- |
| `HUNTER_KEY` | Enables a domain lookup when the website search yields no email. |
| `APOLLO_KEY` | Provides company information when `apollo_companies` is enabled. |
| `EVENTBRITE_TOKEN` | Authenticates official event lookups for IDs discovered through SerpAPI. |
| `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT` | Configure the optional collector only after reviewing provider terms. |
| `APIFY_TOKEN` | Authenticates actor calls when the corresponding collector and budget are enabled. |
| `SHEETS_CLIENT_ID`, `SHEETS_CLIENT_SECRET`, `SHEETS_REFRESH_TOKEN` | OAuth credentials for optional Sheets sync. |
| `SHEETS_SPREADSHEET_ID`, `SHEETS_WORKSHEET` | Select the destination and worksheet. The tab defaults to `Leads`. |
| `SLACK_WEBHOOK_URL` | Private destination for run alerts when notifications are enabled. |
| `RESEND_API_KEY`, `ALERT_EMAIL_FROM`, `ALERT_EMAIL_TO` | Deliver operational alerts to the configured team address. Lead outreach stays in Gmail Drafts. |
| `ALERT_ERROR_RATE` | Defaults to 0.3. Failed runs and zero collected events can also trigger alerts. |

</details>

## Development

The [Python pipeline](pipeline/README.md) writes to PostgreSQL. [FastAPI](api/README.md) serves data and validates edits. The [Next.js dashboard](dashboard/README.md) calls the API from the server. Use Python 3.12, uv and Node.js 22 to work on these components locally.

<details>
<summary><strong>Set up the database and run a local import</strong></summary>

From the root, point `DATABASE_URL` at a development database. These commands use the Compose database with the default port.

```sh
docker compose up -d --wait db
uv sync --project pipeline --locked
uv run --project pipeline alembic -c pipeline/alembic.ini upgrade head
uv run --project pipeline python -m pipeline.run --mock --countries FR,ES --no-alerts
```

</details>

<details>
<summary><strong>Start FastAPI with automatic reload</strong></summary>

Use the same database URL as the pipeline. Set `AUTH_REQUIRED=true` in `.env` for login and create your development user once.

```sh
uv sync --project api --locked
uv run --project api python -m api.create_user you@example.com
uv run --project api uvicorn api.main:app --reload
```

</details>

<details>
<summary><strong>Start the dashboard locally</strong></summary>

Open a second terminal. If the API uses a custom port, set `API_URL` for Next.js in `dashboard/.env.local`.

```sh
cd dashboard
npm ci
npm run dev
```

</details>

<details>
<summary><strong>Run the checks used in development</strong></summary>

Run Python commands from the repository root. Run npm commands in `dashboard/` after `npm ci`.

| Check | Command |
| --- | --- |
| Pipeline tests | `uv run --project pipeline pytest pipeline/tests -q` |
| API tests | `uv run --project api pytest api/tests -q` |
| Python quality | `uv run --project pipeline ruff check pipeline api` and `uv run --project pipeline ruff format --check pipeline api` |
| Dashboard | `npm run lint`, `npm run typecheck` and `npm run build` |
| Local access | `node --test tests/local-access.mjs` on a test stack with login disabled. Set `DASHBOARD_TEST_URL` and `API_TEST_URL` for cross-checks. |

</details>

<details>
<summary><strong>Troubleshooting</strong></summary>

Start with `docker compose --profile auto ps` and check the service associated with the symptom.

| Symptom | First check |
| --- | --- |
| No events after setup | The default stack starts the web services and applies migrations. Run the mock job once in a clean demo database or import a live feed. |
| Empty email queue | Use **All organizers** first. Check the next event, lead status, draft history and contact restrictions. |
| No new search results | Review `docker compose --profile auto logs --tail 50 scheduler` for exhausted budgets, paused providers or missing keys. |
| No new Gmail draft | Check the dry-run switch, daily allowance and the recipient in both Sent and Drafts. Review the scheduler log for retry messages. |
| Event counts differ | Compare the inbox, all upcoming events and draft history. Only Latest events includes the complete history by default. |

</details>

---

<p align="center">
  <a href="docs/architecture.md">Architecture</a> &nbsp; · &nbsp;
  <a href="docs/runbook.md">Runbook</a> &nbsp; · &nbsp;
  <a href="docs/sources-and-terms.md">Source policies</a> &nbsp; · &nbsp;
  <a href=".github/workflows/ci.yml">CI workflow</a>
</p>
