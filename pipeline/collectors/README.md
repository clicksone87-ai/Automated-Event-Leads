# Collectors

| Name | Module | Needs | Status (see docs/sources-and-terms.md) |
| --- | --- | --- | --- |
| `mock` | `mock.py` | Nothing | ✅ Local and CI only |
| `serpapi_google` | `serpapi_google.py` | `SERPAPI_KEY` | ✅ Approved |
| `reddit` | `reddit.py` | `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT` | ⚠️ Conditional |
| `eventbrite` | `eventbrite.py` | `EVENTBRITE_TOKEN`, `SERPAPI_KEY` | ⚠️ Conditional |
| `luma` | `luma.py` | `SERPAPI_KEY` | ⛔ Not approved |

Enable collectors with `COLLECTORS=serpapi_google,reddit`, or override them for one run with `--collectors`.

## Adding a collector

1. Subclass `Collector` (in `base.py`). Set `name` and `required_settings`, and implement `fetch(country, keyword, lang) -> list[RawEvent]`.
2. Make every HTTP call through `self.http` (an `HttpFetcher`), which provides throttling, retries and robots.txt checks. Use `self.http.get_html()` for pages and `get_json()` for APIs.
3. Put `parse()` in a static method and test it against a recorded payload in `tests/test_collectors.py`.
4. Register the class in `REGISTRY` in `__init__.py`.
5. Add a row to `docs/sources-and-terms.md` **before** enabling the collector in production.

Rules:

- Raise `CollectorError` when something fails. The orchestrator counts it towards the error rate and moves on to the next query.
- Return raw strings for dates. The cleaner parses them, including dates with no year and "TBA".
- Don't put API keys in exception messages. `HttpFetcher` already removes query strings.
