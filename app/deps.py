"""FastAPI dependencies: database sessions, templates and parent-portal access."""

from collections.abc import Iterator

from fastapi import Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.models import Member
from app.security import DEVICE_COOKIE, SESSION_COOKIE, get_active_session


def get_db(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def render(request: Request, name: str, context: dict, status_code: int = 200):
    return request.app.state.templates.TemplateResponse(request, name, context, status_code=status_code)


def is_https(request: Request) -> bool:
    """True when the browser reached the app over https, such as through `tailscale serve`
    (uvicorn reads the proxy's X-Forwarded-Proto header). Cookies set then are https-only."""
    return request.url.scheme == "https"


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def from_add(request: Request) -> bool:
    """Started from the Parents home's "+" panel (its tiles add ?from=add, which the form keeps)."""
    return request.query_params.get("from") == "add"


def add_query(request: Request) -> str:
    """For a form's action, so a save started from the "+" panel still knows it."""
    return "?from=add" if from_add(request) else ""


def after_add(request: Request, url: str) -> RedirectResponse:
    """Where to go after adding something: back to the Parents home if it came from the "+" panel."""
    return redirect("/portal?notice=add_done" if from_add(request) else url)


def is_wall(request: Request) -> bool:
    return request.cookies.get(DEVICE_COOKIE) == "wall"


NEXT_COOKIE = "fc_next"  # the parent page to open after unlocking


class PortalLocked(Exception):
    """Raised when a parent-only page is opened without an unlocked portal."""


def require_parent(request: Request, db: Session = Depends(get_db)) -> Member:
    session = get_active_session(db, request.cookies.get(SESSION_COOKIE))
    if session is None:
        raise PortalLocked()
    request.state.idle_seconds = session.idle_minutes * 60
    return session.member


def safe_next(value: str | None, default: str = "/") -> str:
    """Only allow going back to a page on this site."""
    # No backslashes or control characters: browsers drop tabs and newlines, so "/\t/evil.example"
    # would become "//evil.example", another site.
    if (value and value.startswith("/") and not value.startswith("//") and "\\" not in value
            and not any(ord(c) < 32 or ord(c) == 127 for c in value)):
        return value
    return default
