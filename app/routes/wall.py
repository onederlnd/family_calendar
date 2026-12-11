"""The wall display: a 7-day week, plus the small API the wall uses to refresh itself."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.agenda import week_of, week_title
from app.deps import get_db, is_wall, render
from app.security import DEVICE_COOKIE
from app.services import active_members, get_household

router = APIRouter()

TEN_YEARS = 10 * 365 * 24 * 3600
WALL_RETURN_SECONDS = 180  # the wall drifts back to this week after browsing others


@router.get("/")
def wall(request: Request, kiosk: int | None = None, start: str | None = None, db: Session = Depends(get_db)):
    household = get_household(db)
    tz = ZoneInfo(household.timezone)
    today = datetime.now(tz).date()
    try:
        first = date.fromisoformat(start) if start else today
    except ValueError:
        first = today
    on_this_week = first == today
    here = "/" if on_this_week else f"/?start={first.isoformat()}"

    response = render(
        request,
        "wall.html",
        {
            "household": household,
            "members": active_members(db),
            "days": week_of(first, tz, db),
            "week_title": week_title(first),
            "prev_start": (first - timedelta(days=7)).isoformat(),
            "next_start": (first + timedelta(days=7)).isoformat(),
            "on_this_week": on_this_week,
            "here": here,
            "add_day": first.isoformat() if not on_this_week else today.isoformat(),
            "idle_seconds": WALL_RETURN_SECONDS if (is_wall(request) or kiosk) and not on_this_week else 0,
        },
    )
    if kiosk:
        # The Pi's browser opens /?kiosk=1 once; from then on this browser is "the wall":
        # short parent-portal timeout, night mode, no mouse pointer.
        response.set_cookie(DEVICE_COOKIE, "wall", max_age=TEN_YEARS, httponly=True, samesite="strict")
    elif kiosk == 0:
        # /?kiosk=0 turns a browser back into an ordinary one.
        response.delete_cookie(DEVICE_COOKIE)
    return response


@router.get("/api/version")
def data_version(db: Session = Depends(get_db)):
    """The wall polls this and reloads when the number changes."""
    return {"version": get_household(db).data_version}


@router.get("/healthz")
def healthz(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}
