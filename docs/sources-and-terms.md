# Sources, terms of service and compliance

> **Not legal advice.** This is an engineering risk register. Terms change, so re-read each
> provider's current terms before enabling a source in production, and have counsel review
> anything marked *Conditional* or *Not approved*.
> **TODO:** record the date each row was last checked and who checked it.

## Status key

| Status | Meaning |
| --- | --- |
| ✅ **Approved** | Official API used within its terms. OK for `COLLECTORS` in production. |
| ⚠️ **Conditional** | OK only under the conditions listed in the row. Check them before enabling. |
| ⛔ **Not approved** | Don't enable in production. The code exists only for evaluation. |

## Event sources

| Source | Access method | Terms risk | Status | Conditions and notes |
| --- | --- | --- | --- | --- |
| **Mock** (`mock`) | Generated locally | None | ✅ Approved | Local development and CI only. |
| **SerpAPI, Google Events** (`serpapi_google`) | Paid API (`engine=google_events`) | Low | ✅ Approved | Covered by SerpAPI's terms and plan quotas. We store event facts and links, not Google's page content. Each query uses one credit, so control cost with `--max-queries` and the keyword lists. |
| **Reddit** (`reddit`) | Official Data API, OAuth application-only | Medium | ⚠️ Conditional | Requires a registered app and a descriptive User-Agent, and must stay within rate limits. Commercial use of the Data API needs Reddit's approval or agreement. Don't use Reddit data to train ML models. Store links and titles, not user profiles or usernames. |
| **Eventbrite** (`eventbrite`) | Event IDs found through SerpAPI `site:` search. Details come from the official v3 API with our private token. | Medium | ⚠️ Conditional | Eventbrite's terms prohibit scraping, so we never crawl eventbrite.* pages or search results. The public search endpoint was removed from the API in 2020. Respect API rate limits, and don't present the data as Eventbrite's. |
| **Luma** (`luma`) | URLs found through SerpAPI `site:` search. Details come from JSON-LD on public event pages. | High | ⛔ Not approved | Luma has no public discovery API; its API only covers calendars you own. Fetching public pages respects robots.txt, but the terms need legal review first. Disabled by default. |
| **Meetup, Facebook Events, Instagram, Ticketmaster, RA, DICE** | n/a | High | ⛔ Not approved | Don't add scrapers for these. Use official partner APIs only if an agreement exists. |

## Enrichment and contacts

| Source | Access method | Status | Conditions and notes |
| --- | --- | --- | --- |
| **Event pages** (organiser extraction) | HTTP GET of the event URL, parsing JSON-LD and HTML | ⚠️ Conditional | Respect robots.txt (built in), throttle requests (`REQUEST_DELAY_SECONDS`), use an identifying User-Agent, and fetch one page per event. Playwright is an opt-in fallback only. |
| **Organiser websites** (contact pages) | HTTP GET of the homepage plus one contact or impressum page | ⚠️ Conditional | Same crawling rules as event pages. Collect only business contact details that are published for enquiries. |
| **Hunter.io** (`HUNTER_KEY`) | Official API | ✅ Approved | Stay within plan quotas. Store the source of each email. |
| **Apollo** (`APOLLO_KEY`) | Official API | ⚠️ Conditional (not implemented) | Check Apollo's terms on storing and exporting data before implementing. |
| **GeoNames** | Data file | ✅ Approved | CC BY 4.0. Attribution is required in the product. |

## Outreach and exports

| Integration | Status | Notes |
| --- | --- | --- |
| **Gmail API** (drafts and labels) | ✅ Approved | Scopes: `gmail.compose` and `gmail.modify`. **Drafts only; there is no send path, and a test enforces this.** A person reviews and sends each email. If the OAuth app is used outside your own Workspace, it needs Google's restricted-scope verification. |
| **Google Sheets API** | ✅ Approved | One-way export of lead data. Share the sheet only with people who need it. |
| **Slack and Resend** (alerts) | ✅ Approved | Alerts contain run counts and error text. They never contain contact data. |

## Law on cold B2B email (summary for the regions we target)

| Market | Regime | Practical rule for this project |
| --- | --- | --- |
| EU and UK | GDPR + ePrivacy / PECR | Legitimate-interest assessment on file. Prefer role addresses (info@, hello@). Include an opt-out in every email (it's in the templates). Honour objections permanently (TODO: suppression list). Give a privacy notice on request. |
| **Germany and Austria** | UWG §7 (DE) and TKG (AT) | Cold email advertising generally needs **prior consent, even for B2B**. **Don't email DE or AT leads cold.** Use the leads for other channels, or confirm with counsel. TODO: block drafts for these countries in `gmail_drafts.py`. |
| US | CAN-SPAM | Accurate headers, a physical address, an opt-out honoured within 10 business days. |
| Canada | CASL | Stricter than CAN-SPAM. Implied consent applies only if the address is conspicuously published, there's no "no solicitation" statement, and the message is relevant to the recipient's role. Keep records. |
| Brazil | LGPD | A legitimate-interest basis is possible. An opt-out and data-subject rights must be honoured. |
| Rest of South America | Various (AR, CL and CO have data-protection laws) | Treat like GDPR-lite: role addresses, an opt-out, and honour removals. |

## Operating rules

1. A source moves to ✅ only after someone has read its terms and updated this file in a PR.
2. Remove a source from `COLLECTORS` immediately if its provider objects or its terms change.
3. Erasure requests: delete the organizer and add its key to a suppression list. **TODO:** implement this in `db/` and `run.py` so the organizer isn't collected again.
