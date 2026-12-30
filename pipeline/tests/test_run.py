"""End-to-end orchestrator tests with the mock collector on SQLite."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import func, select

from pipeline import alerts
from pipeline.collectors.mock import MockCollector
from pipeline.config import load_countries
from pipeline.db.models import Event, Lead, LeadStatus, Organizer, Run, RunStatus
from pipeline.run import RunOptions, RunStats, build_queries, run_pipeline, score_organizers


def _opts(today, **kw) -> RunOptions:
    return RunOptions(mock=True, countries=["DE", "ES", "BR"], today=today, **kw)


def test_build_queries_respects_filters():
    queries = build_queries(RunOptions(countries=["CH"], langs=["fr"]))
    assert (
        queries and {q.lang for q in queries} == {"fr"} and {q.country for q in queries} == {"CH"}
    )
    assert len(build_queries(RunOptions(countries=["CH"], max_queries=2))) == 2


def test_all_queries_failed_is_not_a_completed_batch(settings, session_factory, today, monkeypatch):
    collector = MockCollector(settings, today=today)

    def unavailable(*args):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(collector, "fetch", unavailable)
    with pytest.raises(RuntimeError, match="all collection queries failed"):
        run_pipeline(
            _opts(today, max_queries=2, alerts=False),
            settings=settings,
            session_factory=session_factory,
            collectors=[collector],
        )
    with session_factory() as session:
        run = session.scalars(select(Run)).one()
        assert run.status == RunStatus.FAILED
        assert run.stats["failed_queries"] == 2


def test_paused_country_is_only_searched_when_named(monkeypatch):
    paused = {**load_countries(), "AE": replace(load_countries()["AE"], paused=True)}
    monkeypatch.setattr("pipeline.config.load_countries", lambda: paused)
    assert "AE" not in {q.country for q in build_queries(RunOptions())}
    assert {q.country for q in build_queries(RunOptions(countries=["AE"]))} == {"AE"}


def test_mock_run_end_to_end_and_idempotent(settings, session_factory, today):
    collectors = [MockCollector(settings, today=today)]
    stats = run_pipeline(
        _opts(today), settings=settings, session_factory=session_factory, collectors=collectors
    )
    assert stats.collected > 0 and stats.clean > 0
    assert stats.rejected["start_before_2018"] > 0
    assert stats.duplicates > 0
    assert stats.leads_scored > 0 and not stats.errors

    with session_factory() as s:
        n_events = s.scalar(select(func.count(Event.id)))
        assert n_events == stats.events_new == stats.clean
        assert s.scalar(select(func.count(Lead.id))) > 0
        assert s.scalar(select(func.count(Organizer.id))) >= s.scalar(select(func.count(Lead.id)))
        for lead in s.scalars(select(Lead)):
            assert lead.organizer.emails
            assert any(
                (e.end_date or e.start_date or today) >= today for e in lead.organizer.events
            )
        assert s.scalar(select(Run.status)) == RunStatus.SUCCESS
        assert (
            s.scalar(select(func.count(Event.id)).where(Event.start_date < date(2018, 1, 1))) == 0
        )
        # a human moves a lead forward...
        lead = s.scalars(select(Lead)).first()
        lead.status = LeadStatus.CONTACTED
        s.commit()
        lead_id = lead.id

    stats2 = run_pipeline(
        _opts(today),
        settings=settings,
        session_factory=session_factory,
        collectors=[MockCollector(settings, today=today)],
    )
    assert stats2.events_new == 0
    with session_factory() as s:
        assert s.scalar(select(func.count(Event.id))) == n_events
        assert s.get(Lead, lead_id).status == LeadStatus.CONTACTED  # never overwritten
        assert s.scalar(select(func.count(Run.id))) == 2


def test_new_lead_requires_email_and_can_qualify_after_backfill(session_factory, today):
    with session_factory() as session:
        org = Organizer(
            name="Festival",
            normalized_name="festival",
            country="GB",
            phones=["+442079460123"],
            emails=[],
        )
        org.events = [
            Event(
                source="fixture",
                url="https://example.test/festival",
                title="Festival",
                country="GB",
                region="Europe",
                keyword="music",
                lang="en",
                date_tba=True,
            )
        ]
        session.add(org)
        session.commit()
        score_organizers(session, {org.id}, today, RunStats())
        assert session.scalar(select(func.count(Lead.id))) == 0
        org.emails = ["events@example.test"]
        score_organizers(session, {org.id}, today, RunStats())
        assert session.scalar(select(func.count(Lead.id))) == 0
        org.events[0].start_date = today
        score_organizers(session, {org.id}, today, RunStats())
        assert session.scalar(select(func.count(Lead.id))) == 1


def test_alert_rules():
    assert alerts.evaluate(collected=0, attempts=5, errors=0, threshold=0.3)
    assert alerts.evaluate(collected=10, attempts=10, errors=4, threshold=0.3)
    assert not alerts.evaluate(collected=10, attempts=10, errors=1, threshold=0.3)
    assert alerts.evaluate(collected=10, attempts=10, errors=0, threshold=0.3, failed=True)
