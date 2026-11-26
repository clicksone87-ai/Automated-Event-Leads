"""Database URL helpers shared by the pipeline, alembic and the API.

TODO: support a transaction pooler (port 6543) which needs prepared statements off.
"""

from __future__ import annotations

DEFAULT_DATABASE_URL = "postgresql+psycopg://eventleads:eventleads@localhost:5432/eventleads"


def normalize_database_url(url: str) -> str:
    """Force the psycopg 3 driver for bare postgres URLs."""
    url = url.strip()
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url
