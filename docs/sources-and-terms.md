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
| **Paris Data** (`paris_events`) | [Ville de Paris event API](https://opendata.paris.fr/explore/assets/que-faire-a-paris-/) | Low | ⚠️ Conditional | Keep event facts, source, published organization contact and attribution. [ODbL](https://opendatacommons.org/licenses/odbl/1-0/) applies to this dataset. Review before public redistribution. |
| **Helsinki** (`helsinki_events`) | [City of Helsinki Linked Events API](https://api.hel.fi/linkedevents/v1/) | Low | ⚠️ Conditional | Keep CC BY 4.0 attribution and event facts. Only use published provider contacts. No images. |
| **SerpAPI, Google Events** (`serpapi_google`) | Paid API (`engine=google_events`) | Low | ✅ Approved | Covered by SerpAPI's terms and plan quotas. We store event facts and links, not Google's page content. Each query uses one credit, so control cost with `--max-queries` and the keyword lists. |
| **SerpAPI, Google web results** (`serpapi_web`) | Official API; result pages fetched by the organiser enricher | Low | ⚠️ Conditional | One credit per query. Social, ticketing and listing sites are dropped. Page fetches respect robots.txt. The site owner is assumed to be the organiser when the page names none, so review before contacting. |
| **Web search** (`web_search`) | Serper, then SerpAPI (official APIs) | Low | ⚠️ Conditional | Same rules as `serpapi_web`. Brave can be added to `SEARCH_PROVIDERS`, but its site says storing results needs a custom plan, and we store results. |
| **Facebook and Instagram, through search** (`social_search`) | Titles and snippets the search engine shows for public pages. Facebook and Instagram are never opened. | Medium | ⚠️ Conditional | Requested by management on 2026-11-25. Keep event facts and the organising account only. |
| **Facebook and Instagram, through Apify** (`apify_events`; also `apify_facebook` and `apify_instagram`, off by default) | Apify opens Facebook events that search already found, to read the organiser, city and date | High | ⚠️ Conditional | Requested by management on 2026-11-25. Meta's terms restrict automated collection, so `APIFY_DAILY_LIMIT` is 0 (off) by default. Raise it only with written management approval. No comments, likes, guests or images are kept. |
| **IT requests** (`it_requests`) | Web search, then one fetch of ordinary (non-social) pages | Medium | ⚠️ Conditional | Posts may be written by individuals, so personal-data rules apply. A person reads every request before contact. |
| **Reddit** (`reddit`) | Official Data API, OAuth application-only | Medium | ⚠️ Conditional | Requires a registered app and a descriptive User-Agent, and must stay within rate limits. Commercial use of the Data API needs Reddit's approval or agreement. Don't use Reddit data to train ML models. Store links and titles, not user profiles or usernames. |
| **Eventbrite** (`eventbrite`) | Event IDs found through SerpAPI `site:` search. Details come from the official v3 API with our private token. | Medium | ⚠️ Conditional | Eventbrite's terms prohibit scraping, so we never crawl eventbrite.* pages or search results. The public search endpoint was removed from the API in 2020. Respect API rate limits, and don't present the data as Eventbrite's. |
| **Luma** (`luma`) | URLs found through SerpAPI `site:` search. Details come from JSON-LD on public event pages. | High | ⛔ Not approved | Luma has no public discovery API; its API only covers calendars you own. Fetching public pages respects robots.txt, but the terms need legal review first. Disabled by default. |
| **Meetup, Ticketmaster, RA, DICE, and our own Facebook or Instagram scrapers** | n/a | High | ⛔ Not approved | Don't add scrapers for these. Use official partner APIs only if an agreement exists. |

## Enrichment and contacts

| Source | Access method | Status | Conditions and notes |
| --- | --- | --- | --- |
| **Event pages** (organiser extraction) | HTTP GET of the event URL, parsing JSON-LD and HTML | ⚠️ Conditional | Respect robots.txt (built in), throttle requests (`REQUEST_DELAY_SECONDS`), use an identifying User-Agent, and fetch one page per event. Playwright is an opt-in fallback only. |
| **Organiser websites** (contact pages) | HTTP GET of the homepage plus one contact or impressum page | ⚠️ Conditional | Same crawling rules as event pages. Collect only business contact details that are published for enquiries. |
| **Website checks** (`pipeline.scripts.check_websites`) | Homepage plus the next event's page on the same site | ⚠️ Conditional | Same crawling rules as event pages. Never opens social networks. Only yes/no findings are stored. Run by hand, not part of normal runs. UAE is left out unless named. |
| **Hunter.io** (`HUNTER_KEY`) | Official API | ✅ Approved | Stay within plan quotas. Store the source of each email. |
| **Apollo** (`apollo_companies`) | Official API, organization enrichment, 1 credit per company | ⚠️ Conditional (off: `APOLLO_DAILY_LIMIT` and `APOLLO_MONTHLY_LIMIT` are 0) | Internal business use only; no reselling or sharing (Apollo pricing page). **The API terms and storage rules have not been reviewed yet.** Keeps industry, employee range, country, company social links and event tools. No people, phones, emails, addresses or revenue. Never used for the UAE or do-not-contact organisers. |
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
| **Germany and Austria** | UWG §7 (DE) and TKG (AT) | Cold email advertising generally needs **prior consent, even for B2B**. **Don't email DE or AT leads cold.** Use the leads for other channels, or confirm with counsel. `gmail_drafts.py` creates no drafts for DE/AT organisers or .de/.at addresses. |
| **UAE** | PDPL (Federal Decree-Law 45/2021), TDRA spam rules, separate DIFC and ADGM law | **Drafts are blocked** (`gmail_drafts.py`: AE organisers and .ae addresses) until counsel signs off. See "UAE review" below. |
| US | CAN-SPAM | Accurate headers, a physical address, an opt-out honoured within 10 business days. |
| Canada | CASL | Stricter than CAN-SPAM. Implied consent applies only if the address is conspicuously published, there's no "no solicitation" statement, and the message is relevant to the recipient's role. Keep records. |
| Brazil | LGPD | A legitimate-interest basis is possible. An opt-out and data-subject rights must be honoured. |
| Rest of South America | Various (AR, CL and CO have data-protection laws) | Treat like GDPR-lite: role addresses, an opt-out, and honour removals. |

### UAE review (2026-11-25, desk research, not legal advice)

**Status: not cleared. No cold email to UAE leads, drafted by this system or by hand.**

| Point | What we found | Confidence |
| --- | --- | --- |
| Consent | CMS (8 Oct 2025) says the PDPL does not detail direct marketing, and understands that express consent is effectively required. The 2010 TRA Spam Policy defaults to opt-in. Other summaries say TDRA's current rules are opt-in too. | Medium: secondary sources |
| B2B | No exemption for business recipients found. The 2010 policy binds telecom licensees rather than businesses, and left the effect on business contact lists open. | Low |
| Senders abroad | The PDPL covers controllers outside the UAE that process data of people inside it. The 2010 policy covers recipients physically in the UAE. | Medium |
| PDPL status | Executive regulations were unpublished, and so not enforced, as of 8 Oct 2025. **Not confirmed for November 2026.** | Out of date |
| Collecting and storing | CMS notes Article 13 of the Cybercrime Law: collecting or storing personal data of UAE residents in breach of applicable law is an offence. This matters for named people's emails, not only for sending. | Needs counsel |
| DIFC and ADGM | Own data-protection laws. Sources disagree on opt-in for DIFC email. | Low |
| Phone and SMS | Cabinet Decision 56 of 2024 (telemarketing, Do Not Call Registry). Not reviewed. | n/a |

Read: [CMS guide](https://cms.law/en/int/expert-guides/cms-expert-guide-to-data-protection-and-cyber-security-laws/united-arab-emirates),
and the 2010 article [on the Spam Policy](https://www.legal500.com/intelligence/united-arab-emirates/media-telecoms-it-entertainment/new-electronic-marketing-consent-regime-for-the-uae).
Could not be opened: the official law text on uaelegislation.gov.ae and Baker McKenzie's handbook.

**Email minimisation (`pipeline/privacy.py`):** for UAE organisers, requests and events only generic
business addresses (info@, sales@ ...) are stored, whatever the source. Named addresses are dropped,
and removed from titles, descriptions and snippets. Addresses stored earlier are never deleted
automatically. The list is an allowlist, so an unusual generic address may be dropped too. Not
covered: people's names, social handles, phone numbers and emails written as "name at domain".

Before unblocking, counsel must confirm: (1) the current TDRA and PDPL position on email to business
addresses; (2) whether role addresses such as info@ differ from named people; (3) whether storing
named contacts is allowed, and for how long; (4) DIFC and ADGM recipients; (5) sender details and
opt-out wording. Then record who approved it and when here, and remove AE and .ae from
`CONSENT_COUNTRIES` and `CONSENT_TLDS`.

## Operating rules

1. A source moves to ✅ only after someone has read its terms and updated this file in a PR.
2. Remove a source from `COLLECTORS` immediately if its provider objects or its terms change.
3. Do-not-contact list: mark an organiser in the dashboard or use `pipeline.scripts.do_not_contact`.
   It stops drafts, contact lookups and website checks, and hides emails. It deletes nothing.
4. Erasure requests: delete the organizer and add its key to a suppression list. **TODO:** implement this in `db/` and `run.py` so the organizer isn't collected again.
