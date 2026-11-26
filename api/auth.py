"""Email + password login stored in our own Postgres. Create users with:

docker compose run --rm api python -m api.create_user you@example.com
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pipeline.db.models import AuthSession, User

SESSION_DAYS = 7
MAX_FAILURES = 5
LOCK_SECONDS = 900
_N, _R, _P = 2**14, 8, 1
_failures: dict[str, list[float]] = {}  # per process; enough for a single API container


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"{salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    salt, _, digest = stored.partition("$")
    actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=_N, r=_R, p=_P)
    return hmac.compare_digest(actual.hex(), digest)


_DUMMY = hash_password("no such user")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def locked(email: str) -> bool:
    cutoff = time.monotonic() - LOCK_SECONDS
    recent = [t for t in _failures.get(email, []) if t > cutoff]
    if recent:
        _failures[email] = recent
    else:
        _failures.pop(email, None)
    return len(recent) >= MAX_FAILURES


def login(session: Session, email: str, password: str) -> str | None:
    email = email.strip().lower()
    user = session.scalar(select(User).where(User.email == email))
    # Always hash, so response time doesn't reveal which emails exist.
    ok = check_password(password, user.password_hash if user else _DUMMY)
    if user is None or not ok:
        _failures.setdefault(email, []).append(time.monotonic())
        return None
    _failures.pop(email, None)
    token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    session.execute(delete(AuthSession).where(AuthSession.expires_at < now))
    session.add(
        AuthSession(
            token_hash=token_hash(token),
            user_id=user.id,
            expires_at=now + timedelta(days=SESSION_DAYS),
        )
    )
    session.commit()
    return token


def valid_session(session: Session, token: str) -> bool:
    if not token:
        return False
    expires = session.scalar(
        select(AuthSession.expires_at).where(AuthSession.token_hash == token_hash(token))
    )
    if expires is None:
        return False
    if expires.tzinfo is None:  # SQLite
        expires = expires.replace(tzinfo=UTC)
    return expires > datetime.now(UTC)
