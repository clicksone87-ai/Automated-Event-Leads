"""Shared fixtures. Tests never touch the network or a real Postgres (SQLite file per test).

TODO: add a `postgres` marker + fixture (testcontainers) for dialect-specific tests.
"""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest
from sqlalchemy.orm import Session, sessionmaker

from pipeline.db.models import Base
from pipeline.db.session import make_sessionmaker
from pipeline.settings import Settings, get_settings

TODAY = date(2026, 11, 24)


@pytest.fixture
def today() -> date:
    return TODAY


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Settings with every external integration disabled."""
    keep = {"database_url", "user_agent", "reddit_user_agent", "sheets_worksheet"}
    blank = {f.name: "" for f in dataclasses.fields(Settings) if f.type == "str"}
    return dataclasses.replace(
        get_settings(),
        **{k: v for k, v in blank.items() if k not in keep},
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        collectors=("mock",),
        request_delay=0.0,
    )


@pytest.fixture
def session_factory(settings: Settings) -> sessionmaker[Session]:
    factory = make_sessionmaker(settings.database_url)
    Base.metadata.create_all(factory.kw["bind"])
    return factory
