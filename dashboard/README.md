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
| `/events` | Events table you can filter (region, country, keyword, date range, lead status, search), sort and page through |
| `/organizers` | Organizers ranked by lead score, with their needs and contact details. The lead status can be changed inline (a server action calls `PATCH /leads/{id}`). |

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

- [ ] Sign-in with Supabase Auth, and protect the server actions
- [ ] Organizer detail drawer: score breakdown, notes editor, list of events
- [ ] A "pipeline health" page backed by a `/runs` API endpoint
- [ ] Manual dark-mode toggle (the tokens already support `data-theme`)
