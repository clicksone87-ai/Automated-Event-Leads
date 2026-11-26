"""Website checks and the do-not-contact list. No network."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from pipeline.db.models import DoNotContact, Event, Lead, Organizer
from pipeline.enricher.contacts import ContactResult
from pipeline.enricher.site_check import check_organizers, check_site, due, make_fetcher
from pipeline.exports.sheets_sync import lead_rows
from pipeline.outreach.do_not_contact import (
    Blocklist,
    block,
    entries_for,
    normalize_entry,
    unblock,
)
from pipeline.outreach.gmail_drafts import Draft, create_drafts_for_leads
from pipeline.run import RunStats, find_contacts, score_organizers
from pipeline.scoring.needs_tagger import site_issues, tag_needs
from pipeline.scripts import check_websites
from pipeline.scripts import do_not_contact as cli

NOW = datetime(2026, 11, 25, 12, tzinfo=UTC)
MOBILE = '<meta name="viewport" content="width=device-width">'
BODY = "<body><p>" + "Our annual trade show for makers. " * 20 + "</p>%s</body>"


def page(extra="", head=MOBILE):
    return f"<html><head>{head}</head>{BODY % extra}</html>"


def fetcher(settings, pages, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(str(request.url))
        if request.url.path == "/robots.txt":
            return pages.get("robots", httpx.Response(404))
        found = pages.get(str(request.url).rstrip("/"))
        if found is None:
            raise httpx.ConnectError("no such host")
        return found if isinstance(found, httpx.Response) else httpx.Response(200, html=found)

    http = make_fetcher(settings, transport=httpx.MockTransport(handler))
    http.max_retries = 0
    return http


def check(settings, pages, url="https://x.test", event=None, seen=None):
    return check_site(fetcher(settings, pages, seen), url, event)


def test_healthy_site(settings):
    links = '<a href="/buy-tickets">x</a><a href="https://apps.apple.com/app/1">App</a>'
    result = check(settings, {"https://x.test": page(links)})
    assert result == {"status": "ok", "https": True, "mobile": True, "tickets": True, "app": True}


@pytest.mark.parametrize(
    ("response", "status"),
    [
        (None, "down"),
        (httpx.Response(503), "down"),
        (httpx.Response(404), "missing"),
        (httpx.Response(403), "unknown"),
        (httpx.Response(200, content=b"x", headers={"content-type": "application/pdf"}), "unknown"),
        (page(head='<meta http-equiv="Refresh" content="0;url=/en">'), "unknown"),
        ("<html><body>This domain is for sale</body></html>", "parked"),
    ],
)
def test_status(settings, response, status):
    pages = {} if response is None else {"https://x.test": response}
    assert check(settings, pages)["status"] == status


def test_robots_is_respected(settings):
    seen = []
    pages = {
        "robots": httpx.Response(200, text="User-agent: *\nDisallow: /"),
        "https://x.test": page(),
    }
    assert check(settings, pages, seen=seen)["status"] == "unknown"
    assert seen == ["https://x.test/robots.txt"]


def test_social_networks_are_never_opened(settings):
    opened = []

    def handler(request):
        opened.append(request.url.host)
        return httpx.Response(302, headers={"location": "https://www.facebook.com/x"})

    http = make_fetcher(settings, transport=httpx.MockTransport(handler))
    http.max_retries = 0
    assert check_site(http, "https://x.test")["status"] == "social"
    assert set(opened) == {"x.test"}


def test_http_only_and_not_mobile(settings):
    result = check(settings, {"http://x.test": page(head="")}, "http://x.test")
    assert (result["https"], result["mobile"]) == (False, False)
    both = {"http://x.test": page(), "https://x.test": page()}
    assert check(settings, both, "http://x.test")["https"] is True
    refused = {"http://x.test": page(), "https://x.test": httpx.Response(403)}
    assert check(settings, refused, "http://x.test")["https"] is None


def test_missing_tickets_needs_the_event_page(settings):
    event = "https://x.test/expo"
    home = {"https://x.test": page()}
    assert check(settings, home)["tickets"] is None
    assert check(settings, home, event="https://other.test/e")["tickets"] is None
    assert check(settings, home, event=event)["tickets"] is None  # event page unreadable
    assert check(settings, {**home, event: page()}, event=event)["tickets"] is False
    sells = page('<a href="https://www.eventbrite.com/e/1">Go</a>')
    assert check(settings, {**home, event: sells}, event=event)["tickets"] is True
    arabic = page("<button>التسجيل</button>")
    assert check(settings, {**home, event: arabic}, event=event)["tickets"] is True


def test_javascript_shell_is_not_judged(settings):
    shell = '<html><body><div id="root"></div></body></html>'
    result = check(settings, {"https://x.test": shell}, event="https://x.test")
    assert result["mobile"] is None and result["tickets"] is None


# -- storing ------------------------------------------------------------------------------


def org(session, name="Expo", country="GB", website="https://x.test", emails=(), event=None):
    row = Organizer(
        name=name, normalized_name=name.lower(), country=country, website=website, socials={},
        emails=list(emails), domain="x.test",
    )  # fmt: skip
    session.add(row)
    session.flush()
    if event:
        session.add(
            Event(
                source="web_search", url=f"https://x.test/{name}", title="Expo 2027",
                start_date=event, country=country, region="Europe", keyword="k", lang="en",
                organizer_id=row.id, raw={},
            )
        )  # fmt: skip
    session.commit()
    return row


def run(session, http, rows, today, now=NOW):
    return check_organizers(session, http, rows, today=today, now=now)


def test_broken_needs_two_failures_a_day_apart(settings, session_factory, today):
    pages = {"https://x.test": httpx.Response(404)}
    with session_factory() as s:
        row = org(s)
        run(s, fetcher(settings, pages), [row], today)
        assert site_issues(row) == []
        soon, later = NOW + timedelta(hours=5), NOW + timedelta(days=2)
        assert due(s, now=soon, limit=5, countries=[]) == []
        assert due(s, now=later, limit=5, countries=[]) == [row]
        run(s, fetcher(settings, pages), [row], today, later)
        assert site_issues(row) == ["broken"]
        assert due(s, now=later + timedelta(days=2), limit=5, countries=[]) == []
        run(s, fetcher(settings, {"https://x.test": page()}), [row], today)
        assert site_issues(row) == []


@pytest.mark.parametrize(("online", "saved"), [(False, 0), (True, 1)])
def test_own_connection_failure_saves_nothing(settings, session_factory, today, online, saved):
    pages = {"https://example.com": page()} if online else {}
    with session_factory() as s:
        row = org(s)
        assert len(run(s, fetcher(settings, pages), [row], today)) == saved
        assert (row.site_check is not None) == bool(saved)


def test_one_crash_does_not_stop_the_rest(settings, session_factory, today, monkeypatch):
    def boom(http, url, event_url=None):
        if "bad" in url:
            raise RuntimeError
        return {"status": "ok"}

    monkeypatch.setattr("pipeline.enricher.site_check.check_site", boom)
    with session_factory() as s:
        bad, good = org(s, "A", website="https://bad.test"), org(s, "B")
        run(s, fetcher(settings, {}), [bad, good], today)
        assert (bad.site_check["status"], good.site_check["status"]) == ("unknown", "ok")


def test_findings_become_needs_and_unchecked_leads_do_not_change(session_factory, today):
    with session_factory() as s:
        row = org(s, emails=["info@x.test"], event=today + timedelta(days=30))
        before = tag_needs(row, row.events, today)
        assert "website" not in before and "ticketing" not in before
        row.site_check = {"status": "ok", "https": True, "mobile": False, "tickets": False}
        assert {"website", "ticketing"} <= set(tag_needs(row, row.events, today))
        row.site_check = {"status": "unknown", "note": "HTTP 403"}
        assert tag_needs(row, row.events, today) == before
        score_organizers(s, {row.id}, today, RunStats())
        assert s.query(Lead).one().needs == before


def test_existing_app_removes_the_guess_but_not_a_request(session_factory, today):
    with session_factory() as s:
        row = org(s, event=today)
        row.events[0].end_date = today + timedelta(days=4)
        assert "app" in tag_needs(row, row.events, today)
        row.site_check = {"status": "ok", "app": True}
        assert "app" not in tag_needs(row, row.events, today)
        assert "app" in tag_needs(row, row.events, today, ["app"])


def test_script_opens_nothing_without_visit(settings, session_factory, monkeypatch, capsys):
    monkeypatch.setattr(check_websites, "get_settings", lambda: settings)
    monkeypatch.setattr(check_websites, "make_fetcher", lambda *a: pytest.fail("opened"))
    with session_factory() as s:
        org(s, "Expo")
        org(s, "Dubai Expo", country="AE")
    assert check_websites.main([]) == 0
    out = capsys.readouterr().out
    assert "1 of 1 due websites. Nothing was opened" in out and "Dubai" not in out


def test_script_visit_checks_and_scores(settings, session_factory, monkeypatch, capsys):
    http = fetcher(settings, {"https://x.test": page(head="")})
    monkeypatch.setattr(check_websites, "get_settings", lambda: settings)
    monkeypatch.setattr(check_websites, "make_fetcher", lambda s: http)
    with session_factory() as s:
        org(s, emails=["info@x.test"], event=date.today() + timedelta(days=30))
    assert check_websites.main(["--visit"]) == 0
    assert "Website is not set up for phones" in capsys.readouterr().out
    with session_factory() as s:
        assert "website" in s.query(Lead).one().needs


# -- do not contact -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "entry"),
    [
        (" Info@X.test ", "info@x.test"),
        ("https://www.X.test/a", "x.test"),
        ("www.x.test", "x.test"),
    ],
)
def test_normalize_entry(value, entry):
    assert normalize_entry(value) == entry


@pytest.mark.parametrize("value", ["", "x", "@x.test", "name:GB:x.y", "two words.test", "com"])
def test_bad_entries(value):
    with pytest.raises(ValueError):
        normalize_entry(value)


@pytest.mark.parametrize(
    ("entry", "blocked"),
    [
        ("x.test", True), ("sub.mail.test", True), ("mail.test", True), ("a@sub.mail.test", True),
        ("name:GB:expo", True), ("name:CA:expo", False), ("b@sub.mail.test", False),
        ("ax.test", False), ("test", False),
    ],
)  # fmt: skip
def test_matching(session_factory, entry, blocked):
    with session_factory() as s:
        row = org(s, emails=["A@sub.mail.test"])
        assert not Blocklist.load(s).blocks(row)
        assert Blocklist({entry}).blocks(row) is blocked


def test_block_is_reversible_and_deletes_nothing(session_factory):
    with session_factory() as s:
        row = org(s, emails=["a@mail.test"])
        for _ in range(2):
            block(s, entries_for(row), "asked")
        assert s.query(DoNotContact).count() == 3 and Blocklist.load(s).blocks(row)
        assert row.emails == ["a@mail.test"]
        assert unblock(s, entries_for(row)) == 3 and not Blocklist.load(s).blocks(row)


def test_blocked_organisers_get_no_draft_lookup_check_or_sheet_email(
    settings, session_factory, today
):
    drafted, looked_up = [], []

    class Drafter:
        def create_draft(self, *, to, **kwargs):
            drafted.append(to)
            return Draft("d", None)

    class Finder:
        def find(self, website):
            looked_up.append(website)
            return ContactResult()

    with session_factory() as s:
        soon = today + timedelta(days=30)
        no = org(s, "No", website="https://no.test", emails=["a@no.test"], event=soon)
        yes = org(s, "Yes", website="https://yes.test", emails=["a@yes.test"], event=soon)
        s.add_all([Lead(organizer_id=o.id, score=99, needs=[]) for o in (no, yes)])
        block(s, ["no.test"])
        s.commit()
        assert due(s, now=NOW, limit=5, countries=[]) == [yes]
        find_contacts(s, Finder(), {no.id, yes.id}, RunStats(), 5)
        assert looked_up == ["https://yes.test"]
        rows = {r[1]: r for r in lead_rows(s, today)}
        assert (rows["No"][3], rows["No"][7]) == ("do not contact", "")
        assert (rows["Yes"][3], rows["Yes"][7]) == ("new", "a@yes.test")
        assert create_drafts_for_leads(s, Drafter(), settings, today=today) == 1
        assert drafted == ["a@yes.test"]


def test_command_line(settings, session_factory, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    cli.main(["add", "https://X.test", "--reason", "asked"])
    cli.main(["list"])
    cli.main(["remove", "x.test"])
    cli.main(["remove", "x.test"])
    out = capsys.readouterr().out.splitlines()
    assert out == ["blocked x.test", "x.test  asked", "removed x.test", "x.test was not listed"]
