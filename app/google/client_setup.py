"""The app's own Google sign-in credentials (the "OAuth client"), pasted in Parents -> Google.

They can also come from FC_GOOGLE_CLIENT_ID / FC_GOOGLE_CLIENT_SECRET in .env; ones saved in
the app win. The secret is stored encrypted, like the Google tokens (app/crypto.py).
"""

from urllib.parse import urlsplit

import httpx2
from sqlalchemy.orm import Session

from app.config import Settings
from app.crypto import InvalidToken, fernet_for
from app.google.oauth import TOKEN_URL
from app.services import get_household

ID_END = ".apps.googleusercontent.com"
LOCAL_NAMES = {"localhost", "127.0.0.1", "::1", "[::1]"}


def apply_saved(settings: Settings, db: Session) -> None:
    """At startup: use the credentials saved in the app, if any."""
    household = get_household(db)
    if not (household and household.google_client_id and household.google_client_secret_enc):
        return
    try:
        secret = fernet_for(settings).decrypt(household.google_client_secret_enc.encode()).decode()
    except InvalidToken:
        return  # data/secret.key changed; the page asks for the secret again
    settings.google_client_id = household.google_client_id
    settings.google_client_secret = secret


def save(settings: Settings, db: Session, client_id: str, secret: str) -> None:
    household = get_household(db)
    household.google_client_id = client_id
    household.google_client_secret_enc = fernet_for(settings).encrypt(secret.encode()).decode()
    db.commit()
    settings.google_client_id = client_id
    settings.google_client_secret = secret


def clean(value: str) -> str:
    """Pasted values often bring spaces, quotes or the .env name along."""
    value = value.strip().strip("\"'").strip()
    if "=" in value and value.split("=", 1)[0].upper().startswith("FC_GOOGLE_CLIENT"):
        value = value.split("=", 1)[1].strip().strip("\"'").strip()
    return value


def problem_with(client_id: str, secret: str) -> str | None:
    """A plain-words problem with what was pasted, before asking Google."""
    if not client_id or not secret:
        return "Paste both the Client ID and the Client secret."
    if not client_id.endswith(ID_END):
        return f"That doesn't look like a Client ID. It ends with {ID_END}"
    if secret.endswith(ID_END):
        return "That's the Client ID in the secret box. The secret is the other one (it often starts with GOCSPX-)."
    if " " in client_id or " " in secret:
        return "There's a space in the middle. Copy each one again with Google's copy button."
    return None


def check(http: httpx2.Client, client_id: str, secret: str, redirect: str) -> str | None:
    """Ask Google whether the client ID and secret belong together, without anyone signing in.

    We trade a made-up sign-in code: Google answers "invalid_client" when the pair is wrong,
    and "invalid_grant" (the code is no good) when the pair is right.
    Returns a plain-words problem, or None when Google accepted the pair.
    """
    try:
        resp = http.post(TOKEN_URL, timeout=15, data={
            "code": "family-calendar-check", "client_id": client_id, "client_secret": secret,
            "redirect_uri": redirect, "grant_type": "authorization_code",
        })
    except httpx2.HTTPError:
        return "offline"
    try:
        error = resp.json().get("error", "")
    except ValueError:
        error = ""
    if error == "invalid_client" or resp.status_code == 401:
        return ("Google doesn't recognize that Client ID and secret together. Copy both again from the "
                "same client in Google (Clients → Family Calendar).")
    if error == "redirect_uri_mismatch":
        return f"Google is missing the redirect address. Add {redirect} under Authorized redirect URIs (step 4)."
    return None


def base_url(settings: Settings, url: str) -> str:
    """The address Google should send people back to, for the address this page was opened at.

    A Tailscale https link (or any https address) works from phones and tablets too; anything
    else uses public_url (http://localhost:8000), so it only works on the computer itself.
    """
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host and host not in LOCAL_NAMES and (parts.scheme == "https" or (host.endswith(".ts.net") and not parts.port)):
        return f"https://{host}"
    return settings.public_url.rstrip("/")


def from_env(settings: Settings, db: Session) -> bool:
    """Are the credentials in use from .env (not saved in the app)?"""
    household = get_household(db)
    return settings.google_configured and not (household and household.google_client_id)
