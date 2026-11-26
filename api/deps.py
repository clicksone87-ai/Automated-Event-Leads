"""Shared dependencies: DB session and bearer-token auth."""

from __future__ import annotations

import hmac
import os
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import Annotated

from dotenv import load_dotenv
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session, sessionmaker

from api.auth import valid_session
from pipeline.db.session import make_sessionmaker
from pipeline.db.url import DEFAULT_DATABASE_URL

load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)


@cache
def _sessionmaker() -> sessionmaker[Session]:
    return make_sessionmaker(os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL))


def get_session() -> Iterator[Session]:
    with _sessionmaker()() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def require_token(
    session: SessionDep, authorization: Annotated[str | None, Header()] = None
) -> None:
    """Accepts API_TOKEN or a login session. Open only when neither kind of auth is switched on."""
    expected = os.getenv("API_TOKEN", "").strip()
    login_required = os.getenv("AUTH_REQUIRED", "").strip().lower() == "true"
    if not expected and not login_required:
        return
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    is_token = bool(expected) and hmac.compare_digest(supplied.encode(), expected.encode())
    if not is_token and not valid_session(session, supplied):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or missing API token")
