"""Login and logout. Sessions are opaque tokens; only their hash is stored."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete

from api import auth
from api.deps import SessionDep
from pipeline.db.models import AuthSession

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=200)


class LoginOut(BaseModel):
    token: str


@router.post("/login", response_model=LoginOut)
def login(body: LoginIn, session: SessionDep) -> LoginOut:
    if auth.locked(body.email.strip().lower()):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too many attempts, try later")
    token = auth.login(session, body.email, body.password)
    if token is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "wrong email or password")
    return LoginOut(token=token)


@router.post("/logout", status_code=204)
def logout(session: SessionDep, authorization: Annotated[str | None, Header()] = None) -> None:
    token = (authorization or "").removeprefix("Bearer ").strip()
    session.execute(delete(AuthSession).where(AuthSession.token_hash == auth.token_hash(token)))
    session.commit()
