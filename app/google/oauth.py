"""Google sign-in (OAuth 2.0 authorization code flow with PKCE)."""

import base64
import hashlib
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode

import httpx2

from app.config import Settings
from app.google.errors import GoogleAuthError, GoogleError
from app.timeutil import utcnow

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"

SCOPES = [
    "openid",
    "email",
    # See the list of calendars.
    "https://www.googleapis.com/auth/calendar.readonly",
    # Read and change events.
    "https://www.googleapis.com/auth/calendar.events",
    # Create calendars, and rename or delete them (not their sharing, not other settings).
    "https://www.googleapis.com/auth/calendar.calendars",
    # Set a calendar's color in Google to the person's color (not its sharing).
    "https://www.googleapis.com/auth/calendar.calendarlist",
]
MANAGE_SCOPE = "https://www.googleapis.com/auth/calendar.calendars"
COLOR_SCOPE = "https://www.googleapis.com/auth/calendar.calendarlist"


def can_manage(scopes: str | None) -> bool:
    """Did Google allow creating, renaming and deleting calendars at the last sign-in?"""
    return MANAGE_SCOPE in (scopes or "").split()


def can_color(scopes: str | None) -> bool:
    """Did Google allow setting calendar colors? (Accounts connected before 0.9 need to reconnect.)"""
    return COLOR_SCOPE in (scopes or "").split()


def redirect_uri(settings: Settings, base: str | None = None) -> str:
    """Where Google sends people back to: base is the address sign-in started from
    (client_setup.base_url), else public_url."""
    return (base or settings.public_url).rstrip("/") + "/portal/google/callback"


def new_pkce() -> tuple[str, str]:
    """Returns (verifier, challenge)."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def authorization_url(settings: Settings, state: str, challenge: str, login_hint: str | None = None,
                      redirect: str | None = None) -> str:
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": redirect or redirect_uri(settings),
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",  # we need a refresh token to sync in the background
        "prompt": "consent",  # always return a refresh token, even on reconnect
        "include_granted_scopes": "true",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if login_hint:
        params["login_hint"] = login_hint  # reconnecting: Google picks that account
    return f"{AUTH_URL}?{urlencode(params)}"


def _token_request(http: httpx2.Client, data: dict) -> dict:
    try:
        resp = http.post(TOKEN_URL, data=data, timeout=20)
    except httpx2.HTTPError as e:
        raise GoogleError(f"Couldn't reach Google: {e}") from e
    body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    if resp.status_code == 400 and body.get("error") == "invalid_grant":
        raise GoogleAuthError("Google sign-in expired or was revoked.")
    if resp.status_code >= 400:
        raise GoogleError(f"Google sign-in failed ({resp.status_code}): {body.get('error_description') or body.get('error') or resp.text[:200]}")
    return body


def exchange_code(http: httpx2.Client, settings: Settings, code: str, verifier: str,
                  redirect: str | None = None) -> dict:
    """Trade the code Google sent back for tokens. Returns the token response."""
    return _token_request(
        http,
        {
            "code": code,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "redirect_uri": redirect or redirect_uri(settings),
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        },
    )


def refresh_access_token(http: httpx2.Client, settings: Settings, refresh_token: str) -> tuple[str, datetime]:
    """Returns (access_token, expires_at)."""
    body = _token_request(
        http,
        {
            "refresh_token": refresh_token,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "grant_type": "refresh_token",
        },
    )
    return body["access_token"], utcnow() + timedelta(seconds=int(body.get("expires_in", 3600)))


def fetch_email(http: httpx2.Client, access_token: str) -> str:
    resp = http.get(USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"}, timeout=20)
    if resp.status_code >= 400:
        raise GoogleError(f"Couldn't read the Google account's email ({resp.status_code}).")
    return resp.json().get("email", "Google account")


def revoke(http: httpx2.Client, token: str) -> None:
    """Best effort: tell Google we no longer need access."""
    try:
        http.post(REVOKE_URL, data={"token": token}, timeout=10)
    except httpx2.HTTPError:
        pass
