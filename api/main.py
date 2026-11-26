"""FastAPI app. Run from the repo root:

    uv run --project api uvicorn api.main:app --reload

Docs at /docs. Every router except /auth needs a login when AUTH_REQUIRED=true (see deps.py).

TODO: rate limiting + request logging middleware before exposing publicly.
TODO: /runs endpoint for a pipeline-health page in the dashboard.
"""

from __future__ import annotations

import os

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from api.deps import SessionDep, require_token
from api.routers import auth, events, leads, organizers

app = FastAPI(
    title="event-leads API",
    version="0.1.0",
    description="Events, organizers and leads collected by the event-leads pipeline.",
)

origins = [o.strip() for o in os.getenv("API_CORS_ORIGINS", "http://localhost:3000").split(",")]
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o for o in origins if o],
    allow_methods=["GET", "PATCH"],
    allow_headers=["Authorization", "Content-Type"],
)

protected = [Depends(require_token)]
app.include_router(events.router, dependencies=protected)
app.include_router(organizers.router, dependencies=protected)
app.include_router(leads.router, dependencies=protected)
app.include_router(auth.router)


@app.get("/health", tags=["meta"])
def health(session: SessionDep) -> dict[str, str]:
    session.execute(text("SELECT 1"))
    return {"status": "ok"}
