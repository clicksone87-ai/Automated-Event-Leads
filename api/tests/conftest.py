"""API test fixtures: in-memory SQLite with a small seeded dataset.

TODO: run the same suite against Postgres in CI (service container) to catch dialect issues.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.deps import get_session
from api.main import app
from pipeline.db.models import Base, Event, Lead, LeadStatus, Organizer, Run, RunStatus

TODAY = date.today()


@pytest.fixture
def session_factory():
    engine = create_engine(
        "sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    _seed(factory)
    yield factory
    engine.dispose()


def _seed(factory) -> None:
    with factory() as s:
        s.add(Run(status=RunStatus.SUCCESS, collectors=["mock"], stats={}, errors=[]))
        berlin = Organizer(
            name="Berlin Sound", normalized_name="berlin sound", country="DE",
            website="https://bs.test", socials={}, emails=["info@bs.test"],
        )  # fmt: skip
        madrid = Organizer(
            name="Madrid Arte", normalized_name="madrid arte", country="ES", socials={}, emails=[]
        )
        s.add_all([berlin, madrid])
        s.flush()
        s.add_all(
            [
                Lead(organizer_id=berlin.id, status=LeadStatus.NEW, score=80, needs=["poster"],
                     score_breakdown={"events": 30}),
                Lead(organizer_id=madrid.id, status=LeadStatus.CONTACTED, score=40,
                     needs=["website"], score_breakdown={}),
            ]
        )  # fmt: skip
        for i, (org, city, country, region, kw, days) in enumerate(
            [
                (berlin, "Berlin", "DE", "Europe", "Konferenz", 10),
                (berlin, "Berlin", "DE", "Europe", "Party", 40),
                (madrid, "Madrid", "ES", "Europe", "fiesta", 70),
                (None, "São Paulo", "BR", "South America", "festa", None),
            ]
        ):
            s.add(
                Event(
                    source="mock",
                    url=f"https://e.test/{i}",
                    title=f"Event {i}",
                    start_date=TODAY + timedelta(days=days) if days is not None else None,
                    date_tba=days is None,
                    city=city,
                    country=country,
                    region=region,
                    keyword=kw,
                    lang="en",
                    organizer_id=org.id if org else None,
                    raw={},
                )
            )
        s.commit()


@pytest.fixture
def client(session_factory, monkeypatch):
    monkeypatch.delenv("API_TOKEN", raising=False)
    monkeypatch.setenv("AUTH_REQUIRED", "false")

    def override():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
