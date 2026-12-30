"""Runtime settings read from environment variables (and `.env` in local dev).

Every secret is optional: an integration whose credentials are missing is skipped with a
warning instead of failing the run.

TODO: move to pydantic-settings if validation needs grow.
TODO: per-environment overrides (staging vs prod).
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
    serper_key: str
    brave_key: str
    apify_token: str
    search_providers: tuple[str, ...]
    eventbrite_token: str
    # enrichment
    hunter_key: str
    apollo_key: str
    apollo_daily_limit: int
    apollo_monthly_limit: int
    # free-tier caps (0 = never call the provider)
    serpapi_daily_limit: int
    serpapi_monthly_limit: int
    serpapi_max_pages: int
    hunter_daily_limit: int
    hunter_monthly_limit: int
    serper_daily_limit: int
    serper_total_limit: int
    brave_daily_limit: int
    brave_monthly_limit: int
    apify_daily_limit: int
    apify_monthly_limit: int
    apify_max_charge_usd: float
    apify_events_per_run: int
    # outreach
    gmail_client_id: str
    gmail_client_secret: str
    gmail_refresh_token: str
    gmail_sender: str
    gmail_sender_name: str
    gmail_auth_mode: str
    gmail_app_password: str
    draft_dry_run: bool
    draft_without_event: bool
    draft_min_score: float
    max_drafts_per_run: int
    daily_draft_limit: int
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
        if self.gmail_auth_mode == "imap":
            return bool(self.gmail_sender and self.gmail_app_password)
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
        collectors=_list("COLLECTORS", "mock"),
        request_delay=_float("REQUEST_DELAY_SECONDS", 1.5),
        max_retries=_int("MAX_RETRIES", 3),
        request_timeout=_float("REQUEST_TIMEOUT_SECONDS", 20.0),
        user_agent=_str("HTTP_USER_AGENT", "event-leads/0.1 (+https://example.com/bot)"),
        reddit_client_id=_str("REDDIT_CLIENT_ID"),
        reddit_client_secret=_str("REDDIT_CLIENT_SECRET"),
        reddit_user_agent=_str("REDDIT_USER_AGENT", "event-leads/0.1"),
        serpapi_key=_str("SERPAPI_KEY"),
        serper_key=_str("SERPER_KEY"),
        brave_key=_str("BRAVE_KEY"),
        apify_token=_str("APIFY_TOKEN"),
        search_providers=_list("SEARCH_PROVIDERS", "serper,serpapi"),
        eventbrite_token=_str("EVENTBRITE_TOKEN"),
        hunter_key=_str("HUNTER_KEY"),
        apollo_key=_str("APOLLO_KEY"),
        apollo_daily_limit=_int("APOLLO_DAILY_LIMIT", 0),
        apollo_monthly_limit=_int("APOLLO_MONTHLY_LIMIT", 0),
        serpapi_daily_limit=_int("SERPAPI_DAILY_LIMIT", 8),
        serpapi_monthly_limit=_int("SERPAPI_MONTHLY_LIMIT", 240),
        serpapi_max_pages=_int("SERPAPI_MAX_PAGES", 1),
        hunter_daily_limit=_int("HUNTER_DAILY_LIMIT", 5),
        hunter_monthly_limit=_int("HUNTER_MONTHLY_LIMIT", 45),
        serper_daily_limit=_int("SERPER_DAILY_LIMIT", 25),
        serper_total_limit=_int("SERPER_TOTAL_LIMIT", 2400),
        brave_daily_limit=_int("BRAVE_DAILY_LIMIT", 25),
        brave_monthly_limit=_int("BRAVE_MONTHLY_LIMIT", 900),
        apify_daily_limit=_int("APIFY_DAILY_LIMIT", 0),
        apify_monthly_limit=_int("APIFY_MONTHLY_LIMIT", 60),
        apify_max_charge_usd=_float("APIFY_MAX_CHARGE_USD", 0.07),
        apify_events_per_run=_int("APIFY_EVENTS_PER_RUN", 5),
        gmail_client_id=_str("GMAIL_CLIENT_ID"),
        gmail_client_secret=_str("GMAIL_CLIENT_SECRET"),
        gmail_refresh_token=_str("GMAIL_REFRESH_TOKEN"),
        gmail_sender=_str("GMAIL_SENDER"),
        gmail_sender_name=_str("GMAIL_SENDER_NAME"),
        gmail_auth_mode=_str("GMAIL_AUTH_MODE", "oauth").lower(),
        gmail_app_password=_str("GMAIL_APP_PASSWORD"),
        draft_dry_run=_str("DRAFT_DRY_RUN").lower() in {"true", "yes", "1"},
        draft_without_event=_str("DRAFT_WITHOUT_EVENT").lower() in {"true", "yes", "1"},
        draft_min_score=_float("DRAFT_MIN_SCORE", 60.0),
        max_drafts_per_run=_int("MAX_DRAFTS_PER_RUN", 25),
        daily_draft_limit=min(500, max(0, _int("DAILY_DRAFT_LIMIT", 500))),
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
