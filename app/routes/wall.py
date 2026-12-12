"""The wall display: the Today board (home), the week, and the small API the wall uses to
refresh itself."""

from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.agenda import sunday_of, week_of, week_title
from app.deps import get_db, is_https, is_wall, redirect, render
from app.school import days_off_between
from app.security import DEVICE_COOKIE
from app.services import active_members, get_household
from app.today import today_board

router = APIRouter()

TEN_YEARS = 10 * 365 * 24 * 3600
WALL_RETURN_SECONDS = 180  # the wall drifts back to the Today board after this long untouched


@router.get("/")
def today_page(request: Request, kiosk: int | None = None, start: str | None = None, db: Session = Depends(get_db)):
    """The wall's home: a sticker card for each person's day."""
    if start is not None:  # old week links (/?start=...) now live at /week
        return redirect(f"/week?start={quote(start)}")
    household = get_household(db)
    members = active_members(db)
    if not members or not household.setup_done:
        # A brand-new box (or setup stopped part way): walk the family through setting up.
        response = redirect("/setup")
    else:
        now = datetime.now(ZoneInfo(household.timezone))
        response = render(
            request,
            "today.html",
            {"household": household, "members": members, **today_board(db, household, members, now)},
        )
    if kiosk:
        # The Pi's browser opens /?kiosk=1 once; from then on this browser is "the wall":
        # short parent-portal timeout, night mode, no mouse pointer.
        response.set_cookie(
            DEVICE_COOKIE, "wall", max_age=TEN_YEARS, httponly=True, samesite="strict", secure=is_https(request)
        )
    elif kiosk == 0:
        # /?kiosk=0 turns a browser back into an ordinary one.
        response.delete_cookie(DEVICE_COOKIE)
    return response


@router.get("/week")
def week_page(request: Request, start: str | None = None, db: Session = Depends(get_db)):
    """Seven days as notes on the fridge, Sunday to Saturday: this week, or the week with `start`."""
    household = get_household(db)
    tz = ZoneInfo(household.timezone)
    today = datetime.now(tz).date()
    this_sunday = sunday_of(today)
    try:
        first = sunday_of(date.fromisoformat(start)) if start else this_sunday
    except ValueError:
        first = this_sunday
    on_this_week = first == this_sunday
    here = "/week" if on_this_week else f"/week?start={first.isoformat()}"
    members = active_members(db)
    off = days_off_between(db, first, first + timedelta(days=6))
    no_school = {}  # {day: "Sam, Kim"}: kids with no school that day
    for n in range(7):
        day = first + timedelta(days=n)
        names = [m.name for m in members if day in off.get(m.id, {})]
        if names:
            no_school[day] = ", ".join(names)
    return render(
        request,
        "wall.html",
        {
            "household": household,
            "members": members,
            "days": week_of(first, tz, db),
            "no_school": no_school,
            "week_title": week_title(first),
            "prev_start": (first - timedelta(days=7)).isoformat(),
            "next_start": (first + timedelta(days=7)).isoformat(),
            "on_this_week": on_this_week,
            "here": here,
            "add_day": first.isoformat() if not on_this_week else today.isoformat(),
            "idle_seconds": WALL_RETURN_SECONDS if is_wall(request) else 0,
        },
    )


@router.get("/api/version")
def data_version(db: Session = Depends(get_db)):
    """The wall polls this and reloads when the number changes."""
    return {"version": get_household(db).data_version}


SERVICE_WORKER = Path(__file__).resolve().parent.parent / "static" / "sw.js"


@router.get("/sw.js", include_in_schema=False)
def service_worker():
    """Served from the site's root (not /static/) so it may look after every page."""
    return FileResponse(
        SERVICE_WORKER,
        media_type="text/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )


@router.get("/healthz")
def healthz(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}
