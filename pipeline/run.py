"""Pipeline orchestrator.

    collect -> clean (normalize + dedupe) -> enrich organisers -> upsert events/organizers
            -> enrich contacts -> score -> upsert leads -> Gmail drafts -> Sheets -> alerts

Contacts are looked up *after* the first upsert so known organisers aren't re-queried
(and re-billed by Hunter) every day.

Examples:
    python -m pipeline.run --mock                       # no network, no secrets
    python -m pipeline.run --countries DE,ES --max-queries 20
    python -m pipeline.run --collectors serpapi_google --skip-drafts

`--mock` forces the mock collector and disables every external call (enrichment, contacts,
Gmail, Sheets). Alerts still go out if configured.

TODO: --since / incremental mode per collector (store cursors in runs.stats).
TODO: structured JSON logging for GitHub Actions log search.
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import NamedTuple

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from pipeline import alerts
from pipeline.budget import ApiBudget, BudgetExceeded
from pipeline.cleaner.dedupe import dedupe_events
from pipeline.cleaner.normalize import CleanEvent, normalize_events
from pipeline.collectors import build_collectors
from pipeline.collectors.apify import ApifyFacebookCollector
from pipeline.collectors.base import Collector, CollectorError, HttpFetcher, RawEvent
from pipeline.collectors.city_events import CityEvents
from pipeline.config import active_countries, load_countries, load_keywords
from pipeline.db.models import Lead, LeadStatus, Organizer, Run, RunStatus
from pipeline.db.repository import upsert_event, upsert_lead, upsert_organizer
from pipeline.db.session import make_sessionmaker
from pipeline.enricher import apollo
from pipeline.enricher.contacts import ContactFinder
from pipeline.enricher.facebook_events import enrich_facebook_events
from pipeline.enricher.organizer import OrganizerEnricher
from pipeline.it_requests import build_request_queries, find_requests
from pipeline.outreach.do_not_contact import Blocklist
from pipeline.outreach.eligibility import outreach_event
from pipeline.privacy import allowed_emails
from pipeline.scoring.lead_score import score_lead
from pipeline.scoring.needs_tagger import tag_needs
from pipeline.search import configured, daily_capacity
from pipeline.settings import Settings, get_settings

log = logging.getLogger("pipeline.run")

CONTACT_MAX_AGE = timedelta(days=90)


class Query(NamedTuple):
    country: str
    keyword: str
    lang: str


@dataclass
class RunOptions:
    mock: bool = False
    collectors: list[str] | None = None
    countries: list[str] | None = None
    langs: list[str] | None = None
    max_queries: int | None = None
    query_offset: int = 0
    enrich: bool = True
    contacts: bool = True
    drafts: bool = True
    sheets: bool = True
    alerts: bool = True
    browser_fallback: bool = False
    max_enrich: int = 200
    max_contacts: int = 100
    trigger: str = "manual"
    today: date | None = None


@dataclass
class RunStats:
    queries: int = 0
    attempts: int = 0
    failed_queries: int = 0
    budget_stops: int = 0
    collected: int = 0
    rejected: Counter[str] = field(default_factory=Counter)
    duplicates: int = 0
    clean: int = 0
    enriched: int = 0
    events_new: int = 0
    events_updated: int = 0
    organizers: int = 0
    contacts_found: int = 0
    leads_scored: int = 0
    facebook_checked: int = 0
    facebook_organizers: int = 0
    companies_checked: int = 0
    companies_matched: int = 0
    requests_seen: int = 0
    requests_new: int = 0
    drafts_created: int = 0
    replies_found: int = 0
    sheets_rows: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["rejected"] = dict(self.rejected)
        data["error_count"] = len(data.pop("errors"))
        return data


# -- stages -------------------------------------------------------------------------------


def build_queries(opts: RunOptions, *, rotate_on: date | None = None, step: int = 0) -> list[Query]:
    """With `rotate_on`, start `step` queries further each day so small daily budgets
    still cover every market over time."""
    countries = load_countries()
    keywords = load_keywords()
    queries: list[Query] = []
    for code in opts.countries or active_countries():
        country = countries.get(code.upper())
        if country is None:
            log.warning("unknown country %s (not in countries.yaml)", code)
            continue
        for lang in country.langs:
            if opts.langs and lang not in opts.langs:
                continue
            queries.extend(Query(country.code, kw, lang) for kw in keywords.get(lang, ()))
    if rotate_on and step > 0 and queries:
        start = rotate_on.toordinal() * step % len(queries)
        queries = queries[start:] + queries[:start]
    return queries[: opts.max_queries] if opts.max_queries else queries


def interleave(queries: list[Query]) -> list[Query]:
    """One query per country at a time, in a fixed shuffled country order."""
    by_country: dict[str, list[Query]] = {}
    for q in queries:
        by_country.setdefault(q.country, []).append(q)
    groups = list(by_country.values())
    random.Random(0).shuffle(groups)
    depth = max((len(g) for g in groups), default=0)
    return [g[i] for i in range(depth) for g in groups if i < len(g)]


def search_shares(settings: Settings, budget: ApiBudget | None = None) -> dict[str, int]:
    """Split today's searches (what is left of them, given a budget) between the stages."""
    if budget is None:
        capacity = daily_capacity(settings)
    else:
        capacity = sum(budget.remaining(p) for p in configured(settings))
    web = capacity * 2 // 5
    social = capacity * 3 // 10
    return {"web_search": web, "social_search": social, "it_requests": capacity - web - social}


def daily_slice(queries: list[Query], count: int, today: date) -> list[Query]:
    if not queries or count <= 0:
        return []
    start = today.toordinal() * count % len(queries)
    return (queries[start:] + queries[:start])[:count]


def collect(
    collectors: list[Collector],
    queries: list[Query],
    stats: RunStats,
    caps: dict[str, int] | None = None,
    today: date | None = None,
) -> list[RawEvent]:
    """`caps` limits the queries of the named collectors; the rest get every query."""
    raws: list[RawEvent] = []
    all_queries = queries
    for collector in collectors:
        found = 0
        queries = all_queries
        if caps and collector.name in caps:
            queries = daily_slice(all_queries, caps[collector.name], today or date.today())
        if isinstance(collector, CityEvents):
            queries = [q for q in all_queries if q.country == collector.country][:1]
        for q in queries:
            stats.attempts += 1
            try:
                if isinstance(collector, CityEvents):
                    items = collector.for_day(today or date.today())
                else:
                    items = collector.fetch(q.country, q.keyword, q.lang)
            except BudgetExceeded as exc:
                stats.attempts -= 1
                stats.budget_stops += 1
                log.warning("%s stopped: %s", collector.name, exc)
                break
            except Exception as exc:  # one failing query must not stop the run
                stats.failed_queries += 1
                stats.errors.append(f"{collector.name} {q.country}/{q.lang}/{q.keyword}: {exc}")
                log.warning("%s failed for %s: %s", collector.name, q, exc)
                continue
            raws.extend(items)
            found += len(items)
        log.info("collector %s: %d raw events from %d queries", collector.name, found, len(queries))
    stats.collected = len(raws)
    return raws


def persist(session: Session, events: list[CleanEvent], run_id: int, stats: RunStats) -> set[int]:
    """Upsert organizers + events. Returns ids of organizers touched in this run."""
    touched: set[int] = set()
    # City listings often vary the host name by co-sponsor. Match an exact shared
    # business inbox within the market before creating another organizer.
    inboxes = {}
    city_sources = {"paris_events", "helsinki_events"}
    if any(e.source in city_sources for e in events):
        for org in session.scalars(select(Organizer).order_by(Organizer.id)):
            for address in org.emails or []:
                inboxes.setdefault((org.country, address.strip().lower()), org)
    for event in events:
        key = (event.country, event.organizer_email)
        org = inboxes.get(key) if event.source in city_sources else None
        # A recurring city listing may publish its office number after the first import.
        # A shared inbox alone does not establish that a co-host uses the same phone.
        if (
            org is not None
            and event.organizer_phone
            and event.organizer_name == org.name
            and event.organizer_phone not in (org.phones or [])
        ):
            org.phones = [*(org.phones or []), event.organizer_phone]
        if org is None:
            org = upsert_organizer(session, event)
            if org and event.organizer_email and event.source in city_sources:
                inboxes[key] = org
        if org is not None:
            touched.add(org.id)
        _, created = upsert_event(
            session, event, organizer_id=org.id if org else None, run_id=run_id
        )
        if created:
            stats.events_new += 1
        else:
            stats.events_updated += 1
    session.flush()
    stats.organizers = len(touched)
    return touched


def find_contacts(
    session: Session, finder: ContactFinder, organizer_ids: set[int], stats: RunStats, limit: int
) -> None:
    """Look up contacts per organiser with a website, again after CONTACT_MAX_AGE."""
    stmt = (
        select(Organizer)
        .where(
            Organizer.id.in_(organizer_ids),
            Organizer.website.is_not(None),
            or_(
                Organizer.contacts_checked_at.is_(None),
                Organizer.contacts_checked_at < datetime.now(UTC) - CONTACT_MAX_AGE,
            ),
        )
        .order_by(Organizer.contacts_checked_at.asc().nulls_first())
        .limit(limit)
    )
    blocklist = Blocklist.load(session)
    for org in session.scalars(stmt):
        if blocklist.blocks(org):
            continue
        result = finder.find(org.website or "")
        found_new = False
        if emails := allowed_emails(org.country, result.emails):
            merged = list(dict.fromkeys([*(org.emails or []), *emails]))
            if merged != (org.emails or []):
                org.emails = merged
                found_new = True
        if result.phones:
            merged_phones = list(dict.fromkeys([*(org.phones or []), *result.phones]))
            if merged_phones != (org.phones or []):
                org.phones = merged_phones
                found_new = True
        if found_new:
            stats.contacts_found += 1
        org.contact_page = result.contact_page or org.contact_page
        if not result.deferred:
            org.contacts_checked_at = datetime.now(UTC)


def _is_eligible_lead(org: Organizer, today: date) -> bool:
    if org.emails and not org.events:
        return True
    return bool(org.emails or org.phones) and (
        bool(org.requests) or outreach_event(org.events, today) is not None
    )


def prune_unusable_leads(session: Session, today: date) -> int:
    """Delete unworked (status=new, no draft) leads that lack contact info or upcoming events."""
    stmt = (
        select(Lead)
        .where(Lead.status == LeadStatus.NEW, Lead.gmail_draft_id.is_(None))
        .options(
            selectinload(Lead.organizer).selectinload(Organizer.events),
            selectinload(Lead.organizer).selectinload(Organizer.requests),
        )
    )
    removed = 0
    for lead in session.scalars(stmt).all():
        if not _is_eligible_lead(lead.organizer, today):
            session.delete(lead)
            removed += 1
    return removed


def score_organizers(
    session: Session, organizer_ids: set[int], today: date, stats: RunStats
) -> None:
    """Score from *all* stored events of each organiser, not just this run's."""
    stmt = (
        select(Organizer)
        .where(Organizer.id.in_(organizer_ids))
        .options(
            selectinload(Organizer.events),
            selectinload(Organizer.requests),
            selectinload(Organizer.lead),
        )
    )
    for org in session.scalars(stmt):
        if not _is_eligible_lead(org, today):
            if org.lead and org.lead.status == LeadStatus.NEW and org.lead.gmail_draft_id is None:
                session.delete(org.lead)
            continue
        # Keep the organizer for phone outreach. Promote it to a lead once we find an email.
        if org.lead is None and not org.emails:
            continue
        requested = sorted({s for r in org.requests for s in r.services})
        needs = tag_needs(org, org.events, today, requested)
        result = score_lead(org, org.events, needs, today)
        score, breakdown = result.score, dict(result.breakdown)
        asked = max((r.score for r in org.requests), default=0.0)
        if asked > score:  # someone asking outright beats our guesses
            breakdown["request"] = round(asked - score, 2)
            score = asked
        upsert_lead(session, org, score=score, needs=needs, breakdown=breakdown)
        stats.leads_scored += 1


# -- orchestration ------------------------------------------------------------------------


def run_pipeline(
    opts: RunOptions,
    *,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    collectors: list[Collector] | None = None,
) -> RunStats:
    settings = settings or get_settings()
    session_factory = session_factory or make_sessionmaker(settings.database_url)
    today = opts.today or date.today()
    offline = opts.mock
    stats = RunStats()
    budget = ApiBudget.from_settings(settings, session_factory)
    want_requests = want_facebook = want_companies = False

    if collectors is None:
        names = ["mock"] if opts.mock else (opts.collectors or list(settings.collectors))
        want_requests = "it_requests" in names
        want_facebook = "apify_events" in names
        want_companies = "apollo_companies" in names
        names = [n for n in names if n not in ("it_requests", "apify_events", "apollo_companies")]
        collectors = build_collectors(names, settings)
        for collector in collectors:
            collector.http.budget = budget

    http: HttpFetcher | None = None
    failed = False
    with session_factory() as session:
        run = Run(
            trigger=opts.trigger,
            collectors=[c.name for c in collectors],
            status=RunStatus.RUNNING,
        )
        session.add(run)
        session.commit()
        log.info("run %s started with collectors %s", run.id, run.collectors)

        try:
            # One SerpAPI query costs up to `serpapi_max_pages` calls.
            step = max(1, settings.serpapi_daily_limit // max(1, settings.serpapi_max_pages))
            if opts.max_queries:
                step = min(step, opts.max_queries)
            caps: dict[str, int] = {}
            if opts.mock:
                queries = build_queries(opts)
            else:
                # Shared-search collectors take their own slice of the full list.
                caps = {
                    **search_shares(settings, budget),
                    "apify_facebook": 1,
                    "apify_instagram": 1,
                }
                if not want_requests:
                    capacity = sum(budget.remaining(p) for p in configured(settings))
                    caps.update(web_search=(capacity + 1) // 2, social_search=capacity // 2)
                if opts.max_queries:
                    caps = {k: min(v, opts.max_queries) for k, v in caps.items()}
                everything = interleave(build_queries(replace(opts, max_queries=None)))
                offset = opts.query_offset % max(1, len(everything))
                everything = everything[offset:] + everything[:offset]
                queries = everything
                if any(c.name not in caps for c in collectors):
                    queries = daily_slice(everything, opts.max_queries or len(everything), today)
                    if not opts.max_queries:
                        start = today.toordinal() * step % max(1, len(everything))
                        queries = everything[start:] + everything[:start]
            stats.queries = len(queries)
            # First, so event searches cannot use up its share.
            asking: set[int] = set()
            if want_requests and configured(settings):
                http = HttpFetcher.from_settings(settings, budget=budget)
                stats.requests_seen, stats.requests_new, asking = find_requests(
                    session,
                    settings,
                    http,
                    build_request_queries(
                        opts.countries, opts.langs, today=today, count=caps["it_requests"]
                    ),
                    today=today,
                    run_id=run.id,
                    errors=stats.errors,
                )
            elif want_requests:
                log.warning("skipping it_requests: no search API key set")

            raws = collect(collectors, queries, stats, caps, today)

            events, stats.rejected = normalize_events(raws, today=today)
            events, stats.duplicates = dedupe_events(events)
            stats.clean = len(events)

            if opts.enrich and not offline:
                if http is not None:
                    http.close()
                http = HttpFetcher.from_settings(
                    settings, browser_fallback=opts.browser_fallback, budget=budget
                )
                enricher = OrganizerEnricher(http, max_pages=opts.max_enrich)
                stats.enriched = enricher.enrich(events, today=today)

            if not offline:
                qualified = [e for e in events if e.start_date and e.start_date >= today]
                stats.rejected["past_or_unconfirmed"] += len(events) - len(qualified)
                events = qualified
            organizer_ids = persist(session, events, run.id, stats)
            session.commit()

            if opts.contacts and not offline and organizer_ids:
                http = http or HttpFetcher.from_settings(settings, budget=budget)
                finder = ContactFinder(http, settings.hunter_key, settings.apollo_key)
                find_contacts(session, finder, organizer_ids, stats, opts.max_contacts)
                session.commit()

            organizer_ids |= asking
            if want_facebook:
                organizer_ids |= _facebook(session, settings, budget, stats, today)
            score_organizers(session, organizer_ids, today, stats)
            session.commit()
            if want_companies and (found := _companies(session, settings, budget, stats)):
                score_organizers(session, found, today, stats)
                session.commit()

            _run_integrations(session, settings, opts, stats, today)
            if stats.attempts and stats.failed_queries == stats.attempts:
                raise RuntimeError("all collection queries failed")
            run.status = RunStatus.SUCCESS
        except Exception as exc:
            failed = True
            session.rollback()
            run.status = RunStatus.FAILED
            stats.errors.append(f"fatal: {type(exc).__name__}: {exc}")
            log.exception("run %s failed", run.id)
        finally:
            if http is not None:
                http.close()
            for collector in collectors:
                collector.close()
            run.finished_at = datetime.now(UTC)
            run.stats = stats.to_dict()
            run.errors = stats.errors[:100]
            run.error_count = len(stats.errors)
            run.events_collected = stats.collected
            run.events_upserted = stats.events_new + stats.events_updated
            session.commit()

        if opts.alerts:
            messages = alerts.evaluate(
                collected=stats.collected,
                attempts=stats.attempts,
                errors=len(stats.errors),
                threshold=settings.alert_error_rate,
                failed=failed,
            )
            alerts.send(messages, settings, run_id=run.id)

    if failed:
        raise RuntimeError(f"pipeline run failed: {stats.errors[-1]}")
    return stats


def _facebook(
    session: Session, settings: Settings, budget: ApiBudget, stats: RunStats, today: date
) -> set[int]:
    apify = ApifyFacebookCollector(settings)
    if not apify.is_configured():
        log.warning("skipping apify_events: missing %s", apify.missing_settings())
        return set()
    apify.http.budget = budget
    try:
        stats.facebook_checked, found = enrich_facebook_events(
            session, apify, today=today, limit=settings.apify_events_per_run
        )
    except BudgetExceeded as exc:
        stats.budget_stops += 1
        log.warning("apify_events stopped: %s", exc)
        return set()
    except CollectorError as exc:
        stats.errors.append(f"apify_events: {exc}")
        log.warning("apify_events failed: %s", exc)
        return set()
    finally:
        apify.close()
    stats.facebook_organizers = len(found)
    return found


def _companies(
    session: Session, settings: Settings, budget: ApiBudget, stats: RunStats
) -> set[int]:
    if not apollo.is_enabled(settings):
        log.warning("skipping apollo_companies: switched off (APOLLO_* limits or key)")
        return set()
    http = apollo.make_http(settings, budget=budget)
    try:
        stats.companies_checked, found = apollo.enrich_companies(
            session, http, settings.apollo_key, limit=budget.remaining("apollo")
        )
    except BudgetExceeded as exc:
        stats.budget_stops += 1
        log.warning("apollo_companies stopped: %s", exc)
        return set()
    except CollectorError as exc:
        stats.errors.append(f"apollo_companies: {exc}")
        log.warning("apollo_companies failed: %s", exc)
        return set()
    finally:
        http.close()
    stats.companies_matched = len(found)
    return found


def _run_integrations(
    session: Session, settings: Settings, opts: RunOptions, stats: RunStats, today: date
) -> None:
    """Gmail drafts + Sheets. Failures are recorded but do not fail the run."""
    if opts.mock:
        return
    if opts.drafts and settings.draft_dry_run:
        log.info("DRAFT_DRY_RUN active; skipping Gmail")
    elif opts.drafts and settings.gmail_enabled:
        from pipeline.outreach.gmail_drafts import (
            GmailDrafter,
            ImapDrafter,
            create_drafts_for_leads,
            mark_replies,
        )

        try:
            transport = ImapDrafter if settings.gmail_auth_mode == "imap" else GmailDrafter
            with transport(settings) as drafter:
                if isinstance(drafter, GmailDrafter):
                    stats.replies_found = mark_replies(session, drafter)
                stats.drafts_created = create_drafts_for_leads(
                    session, drafter, settings, today=today
                )
        except Exception as exc:
            session.rollback()
            stats.errors.append(f"gmail: {type(exc).__name__}: {exc}")
            log.exception("gmail drafts failed")
    elif opts.drafts:
        log.info("gmail not configured; skipping drafts")

    if opts.sheets and settings.sheets_enabled:
        from pipeline.exports.sheets_sync import SheetsSync, lead_rows

        sync = SheetsSync(settings)
        try:
            stats.sheets_rows = sync.push(lead_rows(session, today))
        except Exception as exc:
            stats.errors.append(f"sheets: {type(exc).__name__}: {exc}")
            log.exception("sheets sync failed")
        finally:
            sync.close()


# -- CLI ----------------------------------------------------------------------------------


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m pipeline.run", description=__doc__.split("\n")[0])
    p.add_argument("--mock", action="store_true", help="mock collector, no external calls")
    p.add_argument(
        "--collectors", type=_csv, help="override COLLECTORS, e.g. serpapi_google,reddit"
    )
    p.add_argument("--countries", type=_csv, help="ISO2 codes, e.g. DE,ES,BR (default: all)")
    p.add_argument("--langs", type=_csv, help="restrict keyword languages, e.g. en,es")
    p.add_argument("--max-queries", type=int, help="cap (country, keyword, lang) queries")
    p.add_argument("--query-offset", type=int, default=0)
    p.add_argument("--skip-enrich", action="store_true")
    p.add_argument("--skip-contacts", action="store_true")
    p.add_argument("--skip-drafts", action="store_true")
    p.add_argument("--skip-sheets", action="store_true")
    p.add_argument("--no-alerts", action="store_true")
    p.add_argument("--browser-fallback", action="store_true", help="use Playwright if installed")
    p.add_argument("--trigger", default="manual", help="label stored on the run (cron, docker...)")
    p.add_argument("--log-level", default="INFO")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    # httpx logs full URLs at INFO, and query strings can carry API keys.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    opts = RunOptions(
        mock=args.mock,
        collectors=args.collectors,
        countries=args.countries,
        langs=args.langs,
        max_queries=args.max_queries,
        query_offset=args.query_offset,
        enrich=not args.skip_enrich,
        contacts=not args.skip_contacts,
        drafts=not args.skip_drafts,
        sheets=not args.skip_sheets,
        alerts=not args.no_alerts,
        browser_fallback=args.browser_fallback,
        trigger=args.trigger,
    )
    try:
        stats = run_pipeline(opts)
    except Exception:
        log.error("pipeline run failed")
        return 1
    log.info("run finished: %s", json.dumps(stats.to_dict()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
