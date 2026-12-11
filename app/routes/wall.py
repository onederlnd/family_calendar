"""The wall display."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.deps import get_db, render
from app.security import DEVICE_COOKIE
from app.services import active_members, get_household

router = APIRouter()

TEN_YEARS = 10 * 365 * 24 * 3600


def week_days(tz_name: str) -> list[dict]:
    """The next 7 days starting today, in the household's timezone."""
    today = datetime.now(ZoneInfo(tz_name)).date()
    return [
        {"date": d, "weekday": d.strftime("%a"), "day": d.day, "is_today": d == today}
        for d in (today + timedelta(days=i) for i in range(7))
    ]


@router.get("/")
def wall(request: Request, kiosk: bool = False, db: Session = Depends(get_db)):
    household = get_household(db)
    response = render(
        request,
        "wall.html",
        {"household": household, "members": active_members(db), "days": week_days(household.timezone)},
    )
    if kiosk:
        # The Pi's browser opens /?kiosk=1 once; from then on this browser is "the wall"
        # and gets the short parent-portal timeout.
        response.set_cookie(DEVICE_COOKIE, "wall", max_age=TEN_YEARS, httponly=True, samesite="strict")
    return response


@router.get("/healthz")
def healthz(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}
