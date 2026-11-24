"""Shared dependencies: DB session and optional bearer-token auth.

TODO: replace the shared API_TOKEN with Supabase Auth JWT verification for per-user access.
"""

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


def require_token(authorization: Annotated[str | None, Header()] = None) -> None:
    """No-op unless API_TOKEN is set; then requires `Authorization: Bearer <API_TOKEN>`."""
    expected = os.getenv("API_TOKEN", "").strip()
    if not expected:
        return
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or missing API token")
