from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock

import httpx
import pytest
from sqlalchemy import select

from pipeline import scheduler
from pipeline.collectors.base import HttpFetcher
from pipeline.collectors.city_events import HelsinkiEvents, ParisEvents, _paris_phone
from pipeline.db.models import DoNotContact, DraftReservation, Event, Lead, LeadStatus, Organizer
from pipeline.outreach.gmail_drafts import (
    Draft,
    ImapDrafter,
    create_drafts_for_leads,
    render_introduction,
)
from pipeline.run import RunOptions, run_pipeline


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("01 23 45 67 89", "+33123456789"),
        ("+33 (0)1.23.45.67.89", "+33123456789"),
        ("0033 9 12 34 56 78", "+33912345678"),
        ("06 12 34 56 78", None),
        ("08 12 34 56 78", None),
        ("01 23 45 67 89 / 01 23 45 67 80", None),
        (None, None),
    ],
)
def test_paris_office_numbers(value, expected):
    assert _paris_phone(value) == expected


def test_published_gmail_org_and_local_event_day(settings, today):
    day = today + timedelta(days=20)
    listing = {
        "id": "gmail-org",
        "title": "Concert",
        "date_start": f"{day}T23:30:00Z",
        "url": "https://www.paris.fr/evenements/music",
        "contact_organisation_name": "Musique de Paris",
        "contact_mail": "Musique.De.Paris@gmail.com",
    }
    http = Mock()
    http.get_json.return_value = [listing, dict(listing, contact_mail="unrelated.person@gmail.com")]
    rows = ParisEvents(settings, http).for_day(today)
    assert len(rows) == 1
    assert rows[0].organizer_email == "musique.de.paris@gmail.com"
    assert rows[0].start == (day + timedelta(days=1)).isoformat()


def test_city_scheduler_without_search_credits(settings, session_factory, monkeypatch):
    monkeypatch.setenv("CITY_EVENT_COLLECTORS", "paris_events,helsinki_events")
    monkeypatch.setattr("pipeline.settings.get_settings", lambda: settings)
    monkeypatch.setattr("pipeline.db.session.make_sessionmaker", lambda _: session_factory)
    launch = Mock(return_value=0)
    monkeypatch.setattr(scheduler.subprocess, "call", launch)
    monkeypatch.setattr(scheduler.time, "sleep", Mock(side_effect=SystemExit))
    with pytest.raises(SystemExit):
        scheduler.continuous()
    cmd = launch.call_args.args[0]
    assert cmd[cmd.index("--collectors") + 1] == "paris_events,helsinki_events"
    assert "--skip-sheets" in cmd and "--no-alerts" in cmd and "--skip-drafts" not in cmd


@pytest.mark.parametrize("country", ["IT", "CL", "SE"])
def test_email_only_drafts_have_no_invented_event(country):
    subject, body = render_introduction("Studio", "ClicksOne", country)
    assert "Studio" in subject and "ClicksOne" in body
    assert "TBA" not in body


def test_city_feed_runs_once_without_search_credits_and_reuses_inbox(
    settings, session_factory, today
):
    start = (today + timedelta(days=21)).isoformat()
    listing = {
        "id": "1",
        "title": "Festival",
        "date_start": start,
        "url": "https://www.paris.fr/evenements/1",
        "address_city": "Paris",
        "contact_organisation_name": "Les Arts",
        "contact_mail": "contact@arts.test",
    }
    rows = [
        listing,
        dict(
            listing,
            id="2",
            title="Conférence",
            url="https://www.paris.fr/evenements/2",
            contact_organisation_name="Les Arts et Amis",
            contact_phone="01 23 45 67 80",
        ),
        dict(listing, contact_mail="jane.smith@arts.test"),
        dict(listing, title="Festival annulé"),
        dict(listing, date_start=today.isoformat()),
        dict(listing, url="https://fake.test/"),
    ]
    calls = []

    def handle(request):
        calls.append(request.url.host)
        if request.url.host == "api.hel.fi":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "3",
                            "name": {"en": "Music"},
                            "event_status": "EventScheduled",
                            "provider": {"fi": "Musiikki"},
                            "provider_contact_info": {"email": "info@music.test"},
                            "start_time": start,
                            "info_url": {"en": "https://music.test/show"},
                        },
                        {"id": "4", "event_status": "EventCancelled"},
                    ]
                },
            )
        assert "contact_phone" in request.url.params["select"]
        if len(calls) > 2:
            rows[0]["contact_phone"] = "01 23 45 67 89"
        return httpx.Response(200, json=rows)

    opts = RunOptions(
        today=today,
        countries=["FR", "FI"],
        enrich=False,
        contacts=False,
        sheets=False,
        alerts=False,
        drafts=False,
    )
    for expected in (3, 0):
        with httpx.Client(transport=httpx.MockTransport(handle)) as client:
            fetcher = HttpFetcher(client=client, delay=0)
            stats = run_pipeline(
                opts,
                settings=settings,
                session_factory=session_factory,
                collectors=[ParisEvents(settings, fetcher), HelsinkiEvents(settings, fetcher)],
            )
        assert not stats.errors and stats.events_new == expected
    assert calls == ["opendata.paris.fr", "api.hel.fi"] * 2
    with session_factory() as db:
        assert db.query(Organizer).count() == db.query(Lead).count() == 2
        assert db.query(Organizer).filter_by(name="Les Arts").one().phones == ["+33123456789"]
        assert db.query(Event).count() == 3
        drafter = Mock()
        drafter.create_draft.return_value = Draft("D", None)
        enabled = replace(settings, draft_min_score=0)
        assert create_drafts_for_leads(db, drafter, enabled, today=today) == 2
        assert create_drafts_for_leads(db, drafter, enabled, today=today) == 0
        assert db.query(Event).filter(Event.moved_to_drafts_on.is_not(None)).count() == 2


def test_saved_leads_without_events_and_mailbox_history(settings, session_factory, today):
    settings = replace(settings, draft_min_score=0, draft_without_event=True)
    with session_factory() as db:
        for i, addr in enumerate(
            [
                "info@org.test",
                "INFO@org.test",
                "hi@gmail.com",
                "stop@blocked.test",
                "a@domain.de",
                "no-reply@test.com",
                "sent@org.test",
                "draft@org.test",
                "closed@company.test",
                "bad@test.com\nBcc: second@other.test",
            ]
        ):
            org = Organizer(name=f"Org {i}", normalized_name=str(i), country="FR", emails=[addr])
            org.lead = Lead(status=LeadStatus.CLOSED if i == 8 else LeadStatus.NEW)
            db.add(org)
        db.add(DoNotContact(value="blocked.test"))
        db.commit()
        drafter = ImapDrafter(settings)
        drafter.recipient_history = Mock(
            return_value=({"draft@org.test": "<found@event-leads.local>"}, {"sent@org.test"})
        )
        drafter.create_draft = Mock(return_value=Draft("new", None))
        assert create_drafts_for_leads(db, drafter, settings, today=today) == 2
        calls = drafter.create_draft.call_args_list
        assert [c.kwargs["to"] for c in calls] == ["info@org.test", "hi@gmail.com"]
        assert all("upcoming event" in c.kwargs["body"] for c in calls)
        assert db.scalar(select(Lead).where(Lead.gmail_draft_id == "<found@event-leads.local>"))


def test_imap_checks_exact_addresses_without_reading_bodies(settings):
    drafter = ImapDrafter(settings)
    drafter.folder, drafter.sent_folder = b"Drafts", b"Sent"
    drafter.client = Mock()
    drafter.client.select.return_value = ("OK", [])
    drafter.client.uid.side_effect = [
        ("OK", [b"3"]),
        ("OK", [(b"3", b"To: Team <A@x.test>\r\nMessage-ID: <123>\r\n")]),
        ("OK", [b"5 6"]),
        ("OK", [(b"5", b"To: b@x.test\r\n"), (b"6", b"To: abc@x.test\r\n")]),
    ]
    assert drafter.recipient_history({"a@x.test", "b@x.test"}) == (
        {"a@x.test": "<123>"},
        {"b@x.test"},
    )
    assert all(c.kwargs["readonly"] for c in drafter.client.select.call_args_list)
    assert all(
        "BODY.PEEK[HEADER" in c.args[-1]
        for c in drafter.client.uid.call_args_list
        if c.args[0] == "FETCH"
    )


@pytest.mark.parametrize("result", ["absent", "draft", "sent", "unavailable", "tomorrow"])
def test_interrupted_imap_append_rechecks_mailbox_and_reuses_slot(
    settings, session_factory, today, result
):
    settings = replace(settings, draft_min_score=0, draft_without_event=True, daily_draft_limit=1)
    address = "info@arts.test"
    with session_factory() as db:
        org = Organizer(name="Arts", normalized_name="arts", country="FR", emails=[address])
        org.lead = Lead()
        db.add(org)
        db.commit()
        mailbox = ImapDrafter(settings)
        mailbox.recipient_history = Mock(return_value=({}, set()))
        mailbox.create_draft = Mock(side_effect=TimeoutError)
        with pytest.raises(TimeoutError):
            create_drafts_for_leads(db, mailbox, settings, today=today)

    with session_factory() as db:
        original = db.query(DraftReservation).one()
        day = original.day
        if result == "tomorrow":
            original.day -= timedelta(days=1)
            db.commit()
        recovered = "<recovered@event-leads.local>"
        mailbox = ImapDrafter(settings)
        mailbox.recipient_history = Mock(
            return_value=(
                {address: recovered} if result == "draft" else {},
                {address} if result == "sent" else set(),
            )
        )
        mailbox.create_draft = Mock(return_value=Draft("retry", None))
        if result == "unavailable":
            mailbox.recipient_history.side_effect = RuntimeError("offline")
            with pytest.raises(RuntimeError, match="offline"):
                create_drafts_for_leads(db, mailbox, settings, today=today)
            mailbox.create_draft.assert_not_called()
            return
        retry = result in {"absent", "tomorrow"}
        assert create_drafts_for_leads(db, mailbox, settings, today=today) == int(retry)
        mailbox.recipient_history.assert_called_once_with({address})
        assert mailbox.create_draft.call_count == int(retry)
        expected = {"draft": recovered, "sent": None}.get(result, "retry")
        assert db.query(Lead).one().gmail_draft_id == expected
        slot = db.query(DraftReservation).one()
        assert (slot.day, slot.slot) == (day, 1)


def test_imap_poll_reconnects_after_outage(settings, session_factory, monkeypatch):
    settings = replace(
        settings,
        gmail_auth_mode="imap",
        gmail_sender="me@studio.test",
        gmail_app_password="test",
        draft_dry_run=False,
    )
    assert scheduler._poll_imap(settings)
    assert not scheduler._poll_imap(replace(settings, draft_dry_run=True))
    assert not scheduler._poll_imap(replace(settings, gmail_app_password=""))
    assert not scheduler._poll_imap(replace(settings, daily_draft_limit=0))
    client = Mock()
    client.list.return_value = ("OK", [b'(\\Drafts) "/" "Drafts"', b'(\\Sent) "/" "Sent"'])
    connect = Mock(side_effect=[TimeoutError, client])
    monkeypatch.setattr("pipeline.outreach.gmail_drafts.imaplib.IMAP4_SSL", connect)
    sleep = Mock(side_effect=[None, SystemExit])
    monkeypatch.setattr(scheduler.time, "sleep", sleep)
    with pytest.raises(SystemExit):
        scheduler._draft_worker(settings, session_factory)
    assert [call.args for call in sleep.call_args_list] == [(300,), (300,)]
    assert connect.call_count == 2
    client.logout.assert_called_once()
    client.append.assert_not_called()
