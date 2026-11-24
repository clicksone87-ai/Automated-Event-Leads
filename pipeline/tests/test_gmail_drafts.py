"""Gmail drafts: templates render in every language, labels are created, NOTHING is sent.

TODO: test create_drafts_for_leads against a seeded SQLite DB.
"""

from __future__ import annotations

import ast
import dataclasses
import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from pipeline.outreach import gmail_drafts
from pipeline.outreach.gmail_drafts import (
    GmailDrafter,
    available_languages,
    draft_labels,
    render_email,
)


@pytest.mark.parametrize("lang", ["en", "es", "pt", "de", "fr", "it"])
def test_templates_render_without_placeholders(lang):
    assert lang in available_languages()
    subject, body = render_email(
        lang,
        organizer_name="Org",
        event_title="Fest 2027",
        city="Madrid",
        start_date=date(2027, 3, 14),
        needs=["poster", "website"],
        sender_name="Ana",
    )
    assert "Fest 2027" in subject
    assert "$" not in subject + body
    assert "Madrid" in body and "Ana" in body


def test_unknown_language_falls_back_to_english():
    subject, _ = render_email(
        "nl", organizer_name="O", event_title="E", city=None, start_date=None, needs=[],
        sender_name="S",
    )  # fmt: skip
    assert subject.startswith("Design support")


def test_create_draft_creates_labels_and_never_sends(settings):
    settings = dataclasses.replace(
        settings,
        gmail_client_id="id",
        gmail_client_secret="secret",
        gmail_refresh_token="refresh",
        gmail_sender="me@studio.test",
    )
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path = request.url.path
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if path.endswith("/labels") and request.method == "GET":
            return httpx.Response(200, json={"labels": [{"name": "event-leads", "id": "L0"}]})
        if path.endswith("/labels"):
            name = json.loads(request.content)["name"]
            return httpx.Response(200, json={"id": f"id:{name}", "name": name})
        if path.endswith("/drafts"):
            return httpx.Response(200, json={"id": "D1", "message": {"id": "M1"}})
        if path.endswith("/modify"):
            return httpx.Response(200, json={})
        return httpx.Response(404)

    drafter = GmailDrafter(settings, client=httpx.Client(transport=httpx.MockTransport(handler)))
    draft_id = drafter.create_draft(
        to="info@org.test", subject="Hi", body="Body", labels=draft_labels("Europe", "fiesta")
    )
    assert draft_id == "D1"
    assert not any("send" in r.url.path for r in requests)
    modify = next(r for r in requests if r.url.path.endswith("/modify"))
    assert len(json.loads(modify.content)["addLabelIds"]) == 3


def test_module_has_no_send_code_path():
    """Guard rail: drafts only. Fails if anyone adds a send method or calls a /send endpoint."""
    source = Path(gmail_drafts.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {n.name.lower() for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert not any("send" in n for n in names)
    strings = [
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]
    assert not any("/send" in s for s in strings)
