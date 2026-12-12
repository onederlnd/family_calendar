"""Adding, editing and deleting events, and the day view.

Anyone in the family can add and edit events (no passcode), on the wall or a phone.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agenda import (
    blank_form_values,
    events_between,
    form_values_for,
    items_for_day,
    parse_event_form,
    sunday_of,
)
from app.deps import get_db, is_wall, redirect, render, safe_next
from app.models import Event, GoogleCalendar
from app.services import active_members, bump_version, get_active_member, get_household
from app.timeutil import utcnow

router = APIRouter()

WALL_IDLE_SECONDS = 180  # an abandoned form on the wall goes back to the calendar


def _tz(db: Session) -> ZoneInfo:
    return ZoneInfo(get_household(db).timezone)


def _event_or_404(db: Session, event_id: int) -> Event:
    event = db.get(Event, event_id)
    if event is None or event.deleted:
        raise HTTPException(404, "Event not found")
    return event


def _writable_calendars(db: Session) -> list[GoogleCalendar]:
    """Google calendars new events can be saved to."""
    query = select(GoogleCalendar).where(GoogleCalendar.enabled.is_(True), GoogleCalendar.writable.is_(True))
    return sorted(db.scalars(query), key=lambda c: (not c.is_default, c.name.lower()))


def _chosen_calendar(db: Session, value: str | None) -> GoogleCalendar | None:
    if value and value.isdigit():
        return next((c for c in _writable_calendars(db) if c.id == int(value)), None)
    return None


def _read_only(event: Event | None) -> bool:
    return bool(event and event.calendar and not event.calendar.writable)


def _mark_changed(event: Event) -> None:
    """A change made here: send it to Google on the next sync."""
    if event.calendar_id:
        event.needs_push = True
        event.edited_at = utcnow()


def _after_change(request: Request, event_calendar_id: int | None) -> None:
    """Ask for a sync soon if the change belongs in Google."""
    if event_calendar_id:
        request.app.state.sync.trigger()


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
            "calendars": _writable_calendars(db),
            "read_only": _read_only(event),
            "next": next_url,
            "idle_seconds": WALL_IDLE_SECONDS if is_wall(request) else 0,
        },
        status_code=status_code,
    )


@router.get("/events/new")
def event_new(
    request: Request,
    day: str | None = None,
    next: str | None = None,
    who: int | None = None,
    db: Session = Depends(get_db),
):
    tz = _tz(db)
    try:
        d = date.fromisoformat(day) if day else datetime.now(tz).date()
    except ValueError:
        d = datetime.now(tz).date()
    values = blank_form_values(d, tz)
    calendars = _writable_calendars(db)
    values["calendar_id"] = str(calendars[0].id) if calendars and calendars[0].is_default else ""
    person = get_active_member(db, who) if who else None
    if person is not None:
        # Adding from someone's profile: tick them, and save to their own Google calendar if they have one.
        values["member_ids"] = [person.id]
        own = [c for c in calendars if c.member_id == person.id]
        if own:
            values["calendar_id"] = str(own[0].id)
    return _form_page(request, db, None, values, {}, safe_next(next))


@router.post("/events/new")
async def event_create(request: Request, db: Session = Depends(get_db)):
    raw = await _raw_form(request)
    next_url = safe_next(raw.get("next"))
    members = active_members(db)
    values, errors, fields = parse_event_form(raw, _tz(db), members)
    calendar = _chosen_calendar(db, raw.get("calendar_id"))
    values["calendar_id"] = str(calendar.id) if calendar else ""
    if errors:
        return _form_page(request, db, None, values, errors, next_url, status_code=400)

    event = Event(household_id=get_household(db).id, calendar_id=calendar.id if calendar else None, **fields)
    event.members = [m for m in members if m.id in values["member_ids"]]
    _mark_changed(event)
    db.add(event)
    bump_version(db)
    db.commit()
    _after_change(request, event.calendar_id)
    return redirect(next_url)


@router.get("/events/{event_id}")
def event_edit(request: Request, event_id: int, next: str | None = None, db: Session = Depends(get_db)):
    event = _event_or_404(db, event_id)
    values = form_values_for(event, _tz(db))
    values["calendar_id"] = str(event.calendar_id or "")
    return _form_page(request, db, event, values, {}, safe_next(next))


@router.post("/events/{event_id}")
async def event_update(request: Request, event_id: int, db: Session = Depends(get_db)):
    event = _event_or_404(db, event_id)
    raw = await _raw_form(request)
    next_url = safe_next(raw.get("next"))
    if _read_only(event):
        values = form_values_for(event, _tz(db))
        values["calendar_id"] = str(event.calendar_id)
        return _form_page(request, db, event, values, {}, next_url, status_code=403)
    members = active_members(db)
    values, errors, fields = parse_event_form(raw, _tz(db), members)
    if event.calendar_id is None:
        # A wall-only event can be moved into a Google calendar.
        calendar = _chosen_calendar(db, raw.get("calendar_id"))
        values["calendar_id"] = str(calendar.id) if calendar else ""
    else:
        calendar = None
        values["calendar_id"] = str(event.calendar_id)
    if errors:
        return _form_page(request, db, event, values, errors, next_url, status_code=400)

    for key, value in fields.items():
        setattr(event, key, value)
    if calendar is not None:
        event.calendar_id = calendar.id
    _mark_changed(event)
    # Keep links to members who were removed from the family; replace the active ones.
    inactive = [m for m in event.members if not m.active]
    event.members = inactive + [m for m in members if m.id in values["member_ids"]]
    bump_version(db)
    db.commit()
    _after_change(request, event.calendar_id)
    return redirect(next_url)


@router.post("/events/{event_id}/delete")
async def event_delete(request: Request, event_id: int, db: Session = Depends(get_db)):
    event = _event_or_404(db, event_id)
    raw = await _raw_form(request)
    next_url = safe_next(raw.get("next"))
    if _read_only(event):
        return redirect(next_url)
    calendar_id = event.calendar_id
    if event.google_event_id:
        event.deleted = True  # hidden now; deleted in Google on the next sync
        _mark_changed(event)
    else:
        db.delete(event)
    bump_version(db)
    db.commit()
    _after_change(request, calendar_id)
    return redirect(next_url)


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
            # Back to the normal wall if this day is in this week, else the week it's in.
            "week_link": "/week" if sunday_of(d) == sunday_of(today) else f"/week?start={sunday_of(d).isoformat()}",
            "here": f"/day/{d.isoformat()}",
            "idle_seconds": WALL_IDLE_SECONDS if is_wall(request) else 0,
        },
    )
