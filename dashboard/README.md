# dashboard

A Next.js 15 App Router dashboard, styled with Tailwind CSS 4, with charts drawn in Recharts.

```bash
npm install
npm run dev          # http://localhost:3000 ; API_URL defaults to http://localhost:8000
npm run lint && npm run typecheck && npm run build
```

| Route | What it shows |
| --- | --- |
| `/` | KPI tiles, events by month, top cities. Each chart can be shown as a table. |
| `/events` | Upcoming inbox. Click an organizer name to see its contact record. |
| `/events?view=latest` | All saved events, newest imports first, with dates added. |
| `/events?view=upcoming` | Upcoming events including draft history. |
| `/leads` | All leads, including email, phone and status filters. |
| `/organizers` | Email queue for upcoming events. |
| `/organizers?view=all` | Full directory, including organizers without a lead. |
| `/phone-leads` | Phone queue with a message preview and WhatsApp links. |
| `/drafts` | Lead history and daily allowance. A shared inbox may cover multiple leads and a previously created draft may already be sent. |
| `/drafts/events` | Events used in recorded drafts. |

Run `node --test tests/local-access.mjs` against a local installation with login disabled.
Set `DASHBOARD_TEST_URL` and `API_TEST_URL` to the matching services to compare page totals
and verify that each saved lead appears once. The checks use only GET requests.

## How it talks to the API

All data is fetched in server components through `lib/api.ts`, using `API_URL` and the optional
`API_TOKEN`. The browser never calls the API directly, so the API can stay private and no
`NEXT_PUBLIC_*` variables are needed. Filters, sorting and paging are stored in the URL query
string, so any view can be shared as a link.

## Environment

| Variable | Default | Notes |
| --- | --- | --- |
| `API_URL` | `http://localhost:8000` | In Docker this is `http://api:8000` |
| `API_TOKEN` | (unset) | Must match the API's `API_TOKEN` when that is set |

## TODO

- [x] Sign-in with users stored in Postgres (`api.create_user`)
- [ ] Organizer detail drawer: score breakdown, notes editor, list of events
- [ ] A "pipeline health" page backed by a `/runs` API endpoint
- [ ] Manual dark-mode toggle (the tokens already support `data-theme`)
