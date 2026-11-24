"""Minimal Google OAuth2 refresh-token flow over httpx (shared by Gmail and Sheets).

Get a refresh token once, locally, e.g. with Google's OAuth Playground or
`google-auth-oauthlib`'s InstalledAppFlow, using a "Desktop app" OAuth client.

TODO: support service accounts for Sheets (needs JWT signing -> google-auth dependency).
"""

from __future__ import annotations

import time

import httpx

TOKEN_URL = "https://oauth2.googleapis.com/token"


class GoogleOAuth:
    def __init__(
        self, client_id: str, client_secret: str, refresh_token: str, client: httpx.Client
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self.client = client
        self._token: str | None = None
        self._expires_at = 0.0

    def access_token(self) -> str:
        if self._token is None or time.monotonic() >= self._expires_at:
            response = self.client.post(
                TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "refresh_token": self.refresh_token,
                },
            )
            response.raise_for_status()
            payload = response.json()
            self._token = payload["access_token"]
            self._expires_at = time.monotonic() + int(payload.get("expires_in", 3600)) - 60
        return self._token

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token()}"}
