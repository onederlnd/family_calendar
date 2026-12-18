"""The babysitter's locked page: each sitter unlocks it with their own code. It shows what a
sitter needs tonight (emergency info, phone numbers, the kids, today's schedule, house rules)
and lets them tick off bedtime routines. Parents can open it too, to see what sitters see."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.orm import Session

from app.agenda import events_between, items_for_day
from app.deps import get_db, is_https, is_wall, redirect, render
from app.homes import lines_for
from app.house import contacts
from app.models import BEDTIME, Sitter
from app.routines import current_period, routines_for
from app.school import card_line, days_off_between, school_hours
from app.security import SESSION_COOKIE, get_active_session, try_passcode
from app.services import active_members, get_household
from app.sitters import SITTER_COOKIE, end_sitter_session, get_sitter_session, start_sitter_session, tonight_note, usable_sitters
from app.timeutil import utcnow

router = APIRouter()

KEYPAD_IDLE_SECONDS = 60


@router.get("/sitter")
def sitter_page(request: Request, db: Session = Depends(get_db)):
    session = get_sitter_session(db, request.cookies.get(SITTER_COOKIE))
    parent = None
    if session is None:
        parent_session = get_active_session(db, request.cookies.get(SESSION_COOKIE))
        if parent_session is None:
            return redirect("/sitter/unlock")
        parent = parent_session.member
    settings = request.app.state.settings
    idle = session.idle_minutes if session else (
        settings.portal_idle_minutes_wall if is_wall(request) else settings.portal_idle_minutes_other)

    h = get_household(db)
    tz = ZoneInfo(h.timezone)
    now = datetime.now(tz)
    today = now.date()
    members = active_members(db)
    kids = [m for m in members if not m.is_parent]
    period = current_period(h, now, db) or BEDTIME
    routines = routines_for(db, period, today, kids)
    off = days_off_between(db, today, today + timedelta(days=1))
    hours = school_hours(db, today, off)
    events = items_for_day(events_between(db, today, today + timedelta(days=1), tz), today, tz)
    return render(
        request,
        "sitter.html",
        {
            "household": h,
            "sitter": session.sitter if session else None,
            "parent_preview": parent,
            "note": tonight_note(h, utcnow()),
            "contacts": contacts(db),
            "kids": kids,
            "homes": lines_for(db, kids, now),
            "school": {k.id: card_line(k.id, today, off, hours) for k in kids},
            "routines": routines,
            "events": events,
            "idle_seconds": idle * 60 if session else 0,
        },
    )


@router.get("/sitter/unlock")
def sitter_choose(request: Request, db: Session = Depends(get_db)):
    sitters = usable_sitters(db)
    if len(sitters) == 1:
        return redirect(f"/sitter/unlock/{sitters[0].id}")
    return render(request, "sitter_choose.html", {"sitters": sitters, "idle_seconds": KEYPAD_IDLE_SECONDS})


def _usable(db: Session, sitter_id: int) -> Sitter | None:
    s = db.get(Sitter, sitter_id)
    return s if s is not None and s.passcode_hash and s.usable(utcnow()) else None


def _keypad(request, db, sitter, message=None, status_code=200):
    return render(
        request,
        "sitter_keypad.html",
        {"sitter": sitter, "message": message, "idle_seconds": KEYPAD_IDLE_SECONDS,
         "others": len(usable_sitters(db)) > 1},
        status_code=status_code,
    )


@router.get("/sitter/unlock/{sitter_id}")
def sitter_keypad(request: Request, sitter_id: int, db: Session = Depends(get_db)):
    sitter = _usable(db, sitter_id)
    if sitter is None:
        return redirect("/sitter/unlock")
    return _keypad(request, db, sitter)


@router.post("/sitter/unlock/{sitter_id}")
def sitter_unlock(request: Request, sitter_id: int, passcode: str = Form(""), db: Session = Depends(get_db)):
    sitter = _usable(db, sitter_id)
    if sitter is None:
        return redirect("/sitter/unlock")
    result = try_passcode(db, sitter, passcode.strip())  # same lockouts as a parent's passcode
    if result.ok:
        settings = request.app.state.settings
        idle = settings.portal_idle_minutes_wall if is_wall(request) else settings.portal_idle_minutes_other
        response = redirect("/sitter")
        response.set_cookie(
            SITTER_COOKIE, start_sitter_session(db, sitter, idle), httponly=True, samesite="strict", secure=is_https(request)
        )
        return response
    if result.locked_seconds:
        wait = result.locked_seconds
        when = f"{wait} seconds" if wait < 90 else f"{round(wait / 60)} minutes"
        return _keypad(request, db, sitter, f"Too many wrong tries. Try again in {when}.", 429)
    tries = "1 try" if result.attempts_left == 1 else f"{result.attempts_left} tries"
    return _keypad(request, db, sitter, f"Wrong code. {tries} left.", 401)


@router.post("/sitter/lock")
def sitter_lock(request: Request, db: Session = Depends(get_db)):
    end_sitter_session(db, request.cookies.get(SITTER_COOKIE))
    response = redirect("/guests")
    response.delete_cookie(SITTER_COOKIE)
    return response
