"""Adding, editing and deleting events, and the day view.

Anyone in the family can add and edit events (no passcode), on the wall or a phone.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.agenda import (
    blank_form_values,
    events_between,
    form_values_for,
    items_for_day,
    parse_event_form,
)
from app.deps import get_db, is_wall, redirect, render
from app.models import Event
from app.services import active_members, bump_version, get_household

router = APIRouter()

WALL_IDLE_SECONDS = 180  # an abandoned form on the wall goes back to the calendar


def safe_next(value: str | None, default: str = "/") -> str:
    """Only allow going back to a page on this site."""
    if value and value.startswith("/") and not value.startswith(("//", "/\\")):
        return value
    return default


def _tz(db: Session) -> ZoneInfo:
    return ZoneInfo(get_household(db).timezone)


def _event_or_404(db: Session, event_id: int) -> Event:
    event = db.get(Event, event_id)
    if event is None:
        raise HTTPException(404, "Event not found")
    return event


async def _raw_form(request: Request) -> dict:
    form = await request.form()
    raw = {k: str(v) for k, v in form.items() if k != "member_ids"}
    raw["member_ids"] = form.getlist("member_ids")
    return raw


def _form_page(request: Request, db: Session, event: Event | None, values: dict, errors: dict, next_url: str,
               status_code: int = 200):
    return render(
        request,
        "events/form.html",
        {
            "event": event,
            "values": values,
            "errors": errors,
            "members": active_members(db),
            "next": next_url,
            "idle_seconds": WALL_IDLE_SECONDS if is_wall(request) else 0,
        },
        status_code=status_code,
    )


@router.get("/events/new")
def event_new(request: Request, day: str | None = None, next: str | None = None, db: Session = Depends(get_db)):
    tz = _tz(db)
    try:
        d = date.fromisoformat(day) if day else datetime.now(tz).date()
    except ValueError:
        d = datetime.now(tz).date()
    return _form_page(request, db, None, blank_form_values(d, tz), {}, safe_next(next))


@router.post("/events/new")
async def event_create(request: Request, db: Session = Depends(get_db)):
    raw = await _raw_form(request)
    next_url = safe_next(raw.get("next"))
    members = active_members(db)
    values, errors, fields = parse_event_form(raw, _tz(db), members)
    if errors:
        return _form_page(request, db, None, values, errors, next_url, status_code=400)

    event = Event(household_id=get_household(db).id, **fields)
    event.members = [m for m in members if m.id in values["member_ids"]]
    db.add(event)
    bump_version(db)
    db.commit()
    return redirect(next_url)


@router.get("/events/{event_id}")
def event_edit(request: Request, event_id: int, next: str | None = None, db: Session = Depends(get_db)):
    event = _event_or_404(db, event_id)
    return _form_page(request, db, event, form_values_for(event, _tz(db)), {}, safe_next(next))


@router.post("/events/{event_id}")
async def event_update(request: Request, event_id: int, db: Session = Depends(get_db)):
    event = _event_or_404(db, event_id)
    raw = await _raw_form(request)
    next_url = safe_next(raw.get("next"))
    members = active_members(db)
    values, errors, fields = parse_event_form(raw, _tz(db), members)
    if errors:
        return _form_page(request, db, event, values, errors, next_url, status_code=400)

    for key, value in fields.items():
        setattr(event, key, value)
    # Keep links to members who were removed from the family; replace the active ones.
    inactive = [m for m in event.members if not m.active]
    event.members = inactive + [m for m in members if m.id in values["member_ids"]]
    bump_version(db)
    db.commit()
    return redirect(next_url)


@router.post("/events/{event_id}/delete")
async def event_delete(request: Request, event_id: int, db: Session = Depends(get_db)):
    event = _event_or_404(db, event_id)
    raw = await _raw_form(request)
    db.delete(event)
    bump_version(db)
    db.commit()
    return redirect(safe_next(raw.get("next")))


@router.get("/day/{day}")
def day_view(request: Request, day: str, db: Session = Depends(get_db)):
    try:
        d = date.fromisoformat(day)
    except ValueError:
        raise HTTPException(404, "Not a date")
    household = get_household(db)
    tz = ZoneInfo(household.timezone)
    events = events_between(db, d, d + timedelta(days=1), tz)
    today = datetime.now(tz).date()
    return render(
        request,
        "events/day.html",
        {
            "household": household,
            "day": d,
            "is_today": d == today,
            "items": items_for_day(events, d, tz),
            "prev_day": d - timedelta(days=1),
            "next_day": d + timedelta(days=1),
            # Back to the normal wall if this day is in the coming week, else a week starting here.
            "week_link": "/" if today <= d < today + timedelta(days=7) else f"/?start={d.isoformat()}",
            "here": f"/day/{d.isoformat()}",
            "idle_seconds": WALL_IDLE_SECONDS if is_wall(request) else 0,
        },
    )
