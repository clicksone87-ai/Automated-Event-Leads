"""Run health alerts via Slack (incoming webhook) and/or email (Resend).

Fires when:
  * the run failed,
  * zero events were collected,
  * the error rate (failed queries / attempted queries) exceeds ALERT_ERROR_RATE.

With nothing configured, alerts are only logged.

TODO: alert when a single collector's yield drops > 50% vs its 7-day average.
TODO: daily summary message (new leads, drafts created) even when healthy.
"""

from __future__ import annotations

import logging

import httpx

from pipeline.settings import Settings

log = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"


def evaluate(
    *, collected: int, attempts: int, errors: int, threshold: float, failed: bool = False
) -> list[str]:
    messages: list[str] = []
    if failed:
        messages.append("Pipeline run FAILED, see the runs table / job logs.")
    if collected == 0:
        messages.append(f"Zero events collected ({attempts} queries attempted).")
    if attempts and errors / attempts > threshold:
        messages.append(
            f"High error rate: {errors}/{attempts} queries failed "
            f"({errors / attempts:.0%} > {threshold:.0%})."
        )
    return messages


def send(
    messages: list[str],
    settings: Settings,
    *,
    run_id: int | None,
    client: httpx.Client | None = None,
) -> None:
    if not messages:
        return
    title = f"[event-leads] run {run_id}: {len(messages)} alert(s)"
    text = "\n".join(f"- {m}" for m in messages)
    log.warning("%s\n%s", title, text)

    own_client = client is None
    client = client or httpx.Client(timeout=15)
    try:
        if settings.slack_webhook_url:
            _safe_post(client, settings.slack_webhook_url, json={"text": f"*{title}*\n{text}"})
        if settings.resend_api_key and settings.alert_email_to and settings.alert_email_from:
            _safe_post(
                client,
                RESEND_URL,
                headers={"Authorization": f"Bearer {settings.resend_api_key}"},
                json={
                    "from": settings.alert_email_from,
                    "to": [e.strip() for e in settings.alert_email_to.split(",") if e.strip()],
                    "subject": title,
                    "text": text,
                },
            )
    finally:
        if own_client:
            client.close()


def _safe_post(client: httpx.Client, url: str, **kwargs: object) -> None:
    """Alerting must never crash the pipeline."""
    try:
        client.post(url, **kwargs).raise_for_status()
    except httpx.HTTPError as exc:
        log.error("alert delivery failed: %s", type(exc).__name__)
