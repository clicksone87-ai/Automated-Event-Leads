"""Runtime settings read from environment variables (and `.env` in local dev).

Every secret is optional: an integration whose credentials are missing is skipped with a
warning instead of failing the run.

TODO: move to pydantic-settings if validation needs grow.
TODO: per-environment overrides (staging vs prod Supabase projects).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from pipeline.db.url import DEFAULT_DATABASE_URL, normalize_database_url

REPO_ROOT = Path(__file__).resolve().parents[1]
# Real environment variables always win over values in .env.
load_dotenv(REPO_ROOT / ".env", override=False)


def _str(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _float(name: str, default: float) -> float:
    raw = _str(name)
    return float(raw) if raw else default


def _int(name: str, default: int) -> int:
    raw = _str(name)
    return int(raw) if raw else default


def _list(name: str, default: str = "") -> tuple[str, ...]:
    return tuple(item.strip() for item in _str(name, default).split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    database_url: str
    supabase_url: str
    collectors: tuple[str, ...]
    request_delay: float
    max_retries: int
    request_timeout: float
    user_agent: str
    # sources
    reddit_client_id: str
    reddit_client_secret: str
    reddit_user_agent: str
    serpapi_key: str
    eventbrite_token: str
    # enrichment
    hunter_key: str
    apollo_key: str
    # outreach
    gmail_client_id: str
    gmail_client_secret: str
    gmail_refresh_token: str
    gmail_sender: str
    gmail_sender_name: str
    draft_min_score: float
    max_drafts_per_run: int
    # export
    sheets_client_id: str
    sheets_client_secret: str
    sheets_refresh_token: str
    sheets_spreadsheet_id: str
    sheets_worksheet: str
    # alerts
    resend_api_key: str
    alert_email_from: str
    alert_email_to: str
    slack_webhook_url: str
    alert_error_rate: float

    @property
    def gmail_enabled(self) -> bool:
        return all(
            (
                self.gmail_client_id,
                self.gmail_client_secret,
                self.gmail_refresh_token,
                self.gmail_sender,
            )
        )

    @property
    def sheets_enabled(self) -> bool:
        return all(
            (
                self.sheets_client_id,
                self.sheets_client_secret,
                self.sheets_refresh_token,
                self.sheets_spreadsheet_id,
            )
        )


def get_settings() -> Settings:
    """Read settings from the environment. Cheap enough to call per run; not cached on purpose."""
    return Settings(
        database_url=normalize_database_url(_str("DATABASE_URL", DEFAULT_DATABASE_URL)),
        supabase_url=_str("SUPABASE_URL"),
        collectors=_list("COLLECTORS", "mock"),
        request_delay=_float("REQUEST_DELAY_SECONDS", 1.5),
        max_retries=_int("MAX_RETRIES", 3),
        request_timeout=_float("REQUEST_TIMEOUT_SECONDS", 20.0),
        user_agent=_str("HTTP_USER_AGENT", "event-leads/0.1 (+https://example.com/bot)"),
        reddit_client_id=_str("REDDIT_CLIENT_ID"),
        reddit_client_secret=_str("REDDIT_CLIENT_SECRET"),
        reddit_user_agent=_str("REDDIT_USER_AGENT", "event-leads/0.1"),
        serpapi_key=_str("SERPAPI_KEY"),
        eventbrite_token=_str("EVENTBRITE_TOKEN"),
        hunter_key=_str("HUNTER_KEY"),
        apollo_key=_str("APOLLO_KEY"),
        gmail_client_id=_str("GMAIL_CLIENT_ID"),
        gmail_client_secret=_str("GMAIL_CLIENT_SECRET"),
        gmail_refresh_token=_str("GMAIL_REFRESH_TOKEN"),
        gmail_sender=_str("GMAIL_SENDER"),
        gmail_sender_name=_str("GMAIL_SENDER_NAME"),
        draft_min_score=_float("DRAFT_MIN_SCORE", 60.0),
        max_drafts_per_run=_int("MAX_DRAFTS_PER_RUN", 25),
        sheets_client_id=_str("SHEETS_CLIENT_ID"),
        sheets_client_secret=_str("SHEETS_CLIENT_SECRET"),
        sheets_refresh_token=_str("SHEETS_REFRESH_TOKEN"),
        sheets_spreadsheet_id=_str("SHEETS_SPREADSHEET_ID"),
        sheets_worksheet=_str("SHEETS_WORKSHEET", "Leads"),
        resend_api_key=_str("RESEND_API_KEY"),
        alert_email_from=_str("ALERT_EMAIL_FROM"),
        alert_email_to=_str("ALERT_EMAIL_TO"),
        slack_webhook_url=_str("SLACK_WEBHOOK_URL"),
        alert_error_rate=_float("ALERT_ERROR_RATE", 0.3),
    )
