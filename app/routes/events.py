"""Adding, editing and deleting events, and the day view.

Anyone in the family can add and edit events (no passcode), on the wall or a phone.
"""

from datetime import date, datetime, timedelta
from urllib.parse import quote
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
from app.event_view import view_data
from app.deps import get_db, is_wall, redirect, render, safe_next
from app.kid_day import EVENT_ICONS, ICON_CHOICES, event_icon
from app.models import Event, GoogleCalendar
from app.repeats import CHOICES, DAY_NAMES, add_exdate, describe, end_before, key_for, occurrence_of
from app.services import active_members, bump_version, get_active_member, get_household
from app.school import school_notes
from app.timeutil import utcnow

router = APIRouter()

WALL_IDLE_SECONDS = 180
ICON_WORDS = dict(EVENT_ICONS)  # an abandoned form on the wall goes back to the calendar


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


def _auto_calendar(db: Session, member_ids: list[int]) -> GoogleCalendar | None:
    """Where a new event goes when nobody picked: one person's own calendar if they have one,
    else the calendar for new family events."""
    calendars = _writable_calendars(db)
    if len(member_ids) == 1:
        own = [c for c in calendars if c.member_id == member_ids[0]]
        if own:
            return own[0]
    return next((c for c in calendars if c.is_default), None)


def _read_only(event: Event | None) -> bool:
    return bool(event and event.calendar and not event.calendar.writable)


def _mark_changed(event: Event) -> None:
    """A change made here: note when (phones ask, see app/phone_ops.py), and send it to Google
    on the next sync if it's on a Google calendar."""
    event.edited_at = utcnow()
    if event.calendar_id:
        event.needs_push = True


def _after_change(request: Request, event_calendar_id: int | None) -> None:
    """Ask for a sync soon if the change belongs in Google."""
    if event_calendar_id:
        request.app.state.sync.trigger()


async def _raw_form(request: Request) -> dict:
    form = await request.form()
    lists = ("member_ids", "repeat_days", "dates")
    raw = {k: str(v) for k, v in form.items() if k not in lists}
    for k in lists:
        raw[k] = form.getlist(k)
    return raw


def _form_page(request: Request, db: Session, event: Event | None, values: dict, errors: dict, next_url: str,
               status_code: int = 200, occ: str | None = None):
    tz = _tz(db)
    return render(
        request,
        "events/form.html",
        {
            "event": event,
            "occ": occ,
            "values": values,
            "errors": errors,
            "members": active_members(db),
            "calendars": _writable_calendars(db),
            "read_only": _read_only(event),
            "can_move": event is None or not event.recurring_google_id,
            "repeat_choices": CHOICES,
            "repeat_days": [(d, DAY_NAMES[d]) for d in ("SU", "MO", "TU", "WE", "TH", "FR", "SA")],
            "rule_text": describe(event.rrule, tz) if event is not None else "",
            "icons": [(i, ICON_WORDS.get(i, ())) for i in ICON_CHOICES],
            "auto_icon": event_icon(values.get("title", "")),
            "next": next_url,
            "view_href": ((occ and occurrence_of(event, occ, tz)) or event).link(next_url) if event is not None else next_url,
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


def _new_values(db: Session, d: date, who: int | None) -> dict:
    """A blank new event on day d; adding from someone's page ticks them, on their own calendar."""
    tz = _tz(db)
    values = blank_form_values(d, tz)
    person = get_active_member(db, who) if who else None
    values["member_ids"] = [person.id] if person is not None else []
    calendar = _auto_calendar(db, values["member_ids"])
    values["calendar_id"] = str(calendar.id) if calendar else ""
    return values


def _quick_page(request: Request, db: Session, values: dict, errors: dict, next_url: str,
                source: Event | None = None, source_day: date | None = None, status_code: int = 200):
    """Add Event (or Copy Event) as the shared pop-up: events/quick.html."""
    tz = _tz(db)
    today = datetime.now(tz).date()
    return render(
        request,
        "events/quick.html",
        {
            "values": values,
            "errors": errors,
            "source": source,
            "source_day": source_day,
            "today": today,
            "months": _months(max(source_day, today), 2) if source_day else [],
            "members": active_members(db),
            "calendars": _writable_calendars(db),
            "repeat_choices": CHOICES,
            "repeat_days": [(d, DAY_NAMES[d]) for d in ("SU", "MO", "TU", "WE", "TH", "FR", "SA")],
            "icons": [(i, ICON_WORDS.get(i, ())) for i in ICON_CHOICES],
            "auto_icon": event_icon(values.get("title", "")),
            "next": next_url,
            "idle_seconds": WALL_IDLE_SECONDS if is_wall(request) else 0,
        },
        status_code=status_code,
    )


@router.get("/events/quick")
def event_quick(
    request: Request,
    day: str | None = None,
    who: int | None = None,
    copy: int | None = None,
    occ: str | None = None,
    next: str | None = None,
    db: Session = Depends(get_db),
):
    """The pop-up for adding an event, or copying one (copy=id) to other days and people.
    On a wide screen pop.js opens it over the page; /events/new and /events/{id}/copy stay
    as the full pages."""
    tz = _tz(db)
    next_url = safe_next(next)
    if copy is not None:
        event = _event_or_404(db, copy)
        one = occurrence_of(event, occ, tz) or event
        values = form_values_for(one, tz)
        values.update(repeat="none", member_ids=[m.id for m in event.members])
        calendar = event.calendar if event.calendar and event.calendar.writable and event.calendar.enabled else None
        values["calendar_id"] = str(calendar.id) if calendar else ""
        first = one.start_date if one.all_day else one.starts_at.astimezone(tz).date()
        return _quick_page(request, db, values, {}, next_url, source=event, source_day=first)
    try:
        d = date.fromisoformat(day) if day else datetime.now(tz).date()
    except ValueError:
        d = datetime.now(tz).date()
    return _quick_page(request, db, _new_values(db, d, who), {}, next_url)


@router.post("/events/new")
async def event_create(request: Request, db: Session = Depends(get_db)):
    raw = await _raw_form(request)
    next_url = safe_next(raw.get("next"))
    members = active_members(db)
    values, errors, fields = parse_event_form(raw, _tz(db), members)
    if "calendar_id" in raw:
        calendar = _chosen_calendar(db, raw.get("calendar_id"))
    else:  # not asked (a quick add): the person's own calendar, or the family one
        calendar = _auto_calendar(db, values["member_ids"])
    values["calendar_id"] = str(calendar.id) if calendar else ""
    source = _event_or_404(db, int(raw["copy_of"])) if str(raw.get("copy_of", "")).isdigit() else None
    source_day = _date_or_none(values["start_date"])
    days = [source_day]
    if source is not None:
        days = sorted({d for d in (_date_or_none(v) for v in raw.get("dates", [])) if d})[:60]
        if not days:
            errors["dates"] = "Tap the days it should happen."
        fields["rrule"] = None
    if errors:
        if raw.get("quick") or source is not None:
            return _quick_page(request, db, values, errors, next_url, source=source,
                               source_day=source_day if source is not None else None, status_code=400)
        return _form_page(request, db, None, values, errors, next_url, status_code=400)

    household_id = get_household(db).id
    chosen = [m for m in members if m.id in values["member_ids"]]
    for d in days:
        shift = d - source_day
        moved = dict(fields)
        for key in ("start_date", "end_date", "starts_at", "ends_at"):
            if moved.get(key) is not None:
                moved[key] = moved[key] + shift
        event = Event(household_id=household_id, calendar_id=calendar.id if calendar else None, **moved)
        event.members = list(chosen)
        _mark_changed(event)
        db.add(event)
    bump_version(db)
    db.commit()
    _after_change(request, event.calendar_id)
    return redirect(next_url)


@router.get("/events/{event_id}")
def event_view(request: Request, event_id: int, next: str | None = None, occ: str | None = None,
               db: Session = Depends(get_db)):
    """What tapping an event opens: the event to look at, with Edit, Copy and Delete."""
    event = _event_or_404(db, event_id)
    tz = _tz(db)
    one = occurrence_of(event, occ, tz)
    shown = one or event
    next_url = safe_next(next)
    tail = (f"occ={one.occ}&" if one else "") + "next=" + quote(next_url, safe="")
    return render(
        request,
        "events/view.html",
        {
            "event": event,
            "one": shown,
            "occ": one.occ if one else None,
            "info": view_data(shown, tz, datetime.now(tz)),
            "who": [m for m in event.members if m.active],
            "read_only": _read_only(event),
            "next": next_url,
            "edit_href": f"/events/{event.id}/edit?{tail}",
            "copy_href": f"/events/{event.id}/copy?{tail}",
            "idle_seconds": WALL_IDLE_SECONDS if is_wall(request) else 0,
        },
    )


@router.get("/events/{event_id}/edit")
def event_edit(request: Request, event_id: int, next: str | None = None, occ: str | None = None,
               db: Session = Depends(get_db)):
    event = _event_or_404(db, event_id)
    tz = _tz(db)
    one = occurrence_of(event, occ, tz)
    values = form_values_for(one or event, tz)
    values["calendar_id"] = str(event.calendar_id or "")
    return _form_page(request, db, event, values, {}, safe_next(next), occ=one.occ if one else None)


def _copy_of(event: Event, fields: dict, members: list) -> Event:
    """A new event like this one (same calendar), with these fields."""
    copy = Event(household_id=event.household_id, calendar_id=event.calendar_id, **fields)
    copy.members = list(members)
    _mark_changed(copy)
    return copy


def _overrides(db: Session, event: Event) -> list[Event]:
    """The separately stored times of a repeating Google event."""
    if not (event.rrule and event.google_event_id and event.calendar_id):
        return []
    return list(db.scalars(select(Event).where(Event.calendar_id == event.calendar_id,
                                               Event.recurring_google_id == event.google_event_id)))


def _move(db: Session, event: Event, target: GoogleCalendar | None) -> list[int]:
    """Put the event in another Google calendar, or only on the wall. Returns the ids of the
    calendars that need a sync."""
    old = db.get(GoogleCalendar, event.calendar_id) if event.calendar_id else None
    if (old.id if old else None) == (target.id if target else None):
        return []
    overrides = _overrides(db, event)
    if old is not None and target is not None and event.google_event_id and old.account_id == target.account_id:
        # Same Google account: Google moves it, and it stays one event (with all its times).
        event.moved_from_id = event.moved_from_id or old.id
        event.calendar_id = target.id
        for o in overrides:
            o.calendar_id = target.id
        _mark_changed(event)
        return [old.id, target.id]
    if old is not None and event.google_event_id:
        # Another account, or off Google: delete it there, and add it again where it goes.
        db.add(Event(household_id=event.household_id, calendar_id=old.id, google_event_id=event.google_event_id,
                     title=event.title, deleted=True, needs_push=True, edited_at=utcnow()))
        for o in overrides:
            if o.original_start:
                add_exdate(event, o.original_start)
            if o.deleted:
                db.delete(o)
            else:  # a changed time becomes an event of its own
                o.recurring_google_id = o.original_start = o.google_event_id = None
                o.calendar_id = target.id if target else None
                o.needs_push = False
                _mark_changed(o)
    event.google_event_id = None
    event.google_updated_at = None
    event.moved_from_id = None
    event.calendar = target
    event.calendar_id = target.id if target else None
    event.needs_push = False
    _mark_changed(event)
    return [c.id for c in (old, target) if c is not None]


def _shift(event: Event, one, fields: dict) -> dict:
    """For "all of them": move the whole series by however much this time was moved."""
    fields = dict(fields)
    if one is None:
        return fields
    if fields["all_day"] and event.all_day:
        moved = fields["start_date"] - one.start_date
        length = fields["end_date"] - fields["start_date"]
        fields["start_date"] = event.start_date + moved
        fields["end_date"] = fields["start_date"] + length
    elif not fields["all_day"] and not event.all_day:
        moved = fields["starts_at"] - one.starts_at
        length = fields["ends_at"] - fields["starts_at"]
        fields["starts_at"] = event.starts_at + moved
        fields["ends_at"] = fields["starts_at"] + length
    return fields


def apply_update(db: Session, event: Event, one, scope: str, fields: dict, chosen: list,
                 target: GoogleCalendar | None, moving: bool, tz: ZoneInfo) -> list[int | None]:
    """Save checked changes to an event, or to one or more times of a repeating one. Used by the
    edit form and by phones syncing (app/phone_ops.py). Returns the ids of the Google calendars
    that need a sync. Caller commits."""
    synced = [event.calendar_id]
    if one is not None and scope == "following" and one.occ == key_for(event.starts_at or event.start_date):
        scope = "all"  # from the first time on is all of them
    if one is not None and scope in ("one", "following"):
        # The series keeps its times before this one; this time (and, for "following", the
        # rest) becomes a new event.
        if scope == "one":
            add_exdate(event, one.occ)
            fields["rrule"] = None
        else:
            event.rrule = end_before(event.rrule, one.occ, event.all_day, tz)
        _mark_changed(event)
        new = _copy_of(event, fields, chosen)
        db.add(new)
        synced += _move(db, new, target)
    else:
        for key, value in _shift(event, one, fields).items():
            setattr(event, key, value)
        _mark_changed(event)
        # Keep links to members who were removed from the family; replace the active ones.
        inactive = [m for m in event.members if not m.active]
        event.members = inactive + chosen
        if moving:
            synced += _move(db, event, target)
    return synced


@router.post("/events/{event_id}")
async def event_update(request: Request, event_id: int, db: Session = Depends(get_db)):
    event = _event_or_404(db, event_id)
    raw = await _raw_form(request)
    next_url = safe_next(raw.get("next"))
    tz = _tz(db)
    one = occurrence_of(event, raw.get("occ"), tz)
    if _read_only(event):
        values = form_values_for(one or event, tz)
        values["calendar_id"] = str(event.calendar_id)
        return _form_page(request, db, event, values, {}, next_url, status_code=403, occ=one.occ if one else None)
    members = active_members(db)
    values, errors, fields = parse_event_form(raw, tz, members, current_rule=event.rrule)
    moving = "calendar_id" in raw and not event.recurring_google_id
    target = _chosen_calendar(db, raw.get("calendar_id")) if moving else event.calendar
    values["calendar_id"] = str(target.id) if target else ""
    if errors:
        return _form_page(request, db, event, values, errors, next_url, status_code=400, occ=one.occ if one else None)

    chosen = [m for m in members if m.id in values["member_ids"]]
    synced = apply_update(db, event, one, raw.get("scope", "all"), fields, chosen, target, moving, tz)
    bump_version(db)
    db.commit()
    for cal_id in set(c for c in synced if c):
        _after_change(request, cal_id)
    return redirect(next_url)


def apply_delete(db: Session, event: Event, one, scope: str, tz: ZoneInfo) -> None:
    """Delete an event, or one or more times of a repeating one. Caller commits."""
    if one is not None and scope == "following" and one.occ == key_for(event.starts_at or event.start_date):
        scope = "all"
    if one is not None and scope == "one":
        add_exdate(event, one.occ)
        _mark_changed(event)
    elif one is not None and scope == "following":
        event.rrule = end_before(event.rrule, one.occ, event.all_day, tz)
        _mark_changed(event)
    else:
        for o in _overrides(db, event):
            db.delete(o)  # Google removes them with the series
        if event.google_event_id:
            event.deleted = True  # hidden now; deleted in Google on the next sync
            _mark_changed(event)
        else:
            db.delete(event)


@router.post("/events/{event_id}/delete")
async def event_delete(request: Request, event_id: int, db: Session = Depends(get_db)):
    event = _event_or_404(db, event_id)
    raw = await _raw_form(request)
    next_url = safe_next(raw.get("next"))
    if _read_only(event):
        return redirect(next_url)
    tz = _tz(db)
    one = occurrence_of(event, raw.get("occ"), tz)
    calendar_id = event.calendar_id
    apply_delete(db, event, one, raw.get("scope", "all"), tz)
    bump_version(db)
    db.commit()
    _after_change(request, calendar_id)
    return redirect(next_url)


# ---------- Copy ----------


def _months(first: date, count: int) -> list[dict]:
    """Small month calendars, weeks Sunday to Saturday, for picking days."""
    out = []
    month = first.replace(day=1)
    for _ in range(count):
        nxt = (month + timedelta(days=32)).replace(day=1)
        start = sunday_of(month)
        weeks = []
        d = start
        while d < nxt:
            weeks.append([d + timedelta(days=i) for i in range(7)])
            d += timedelta(days=7)
        out.append({"title": month.strftime("%B %Y"), "month": month.month, "weeks": weeks})
        month = nxt
    return out


@router.get("/events/{event_id}/copy")
def event_copy_page(request: Request, event_id: int, next: str | None = None, occ: str | None = None,
                    db: Session = Depends(get_db)):
    event = _event_or_404(db, event_id)
    tz = _tz(db)
    one = occurrence_of(event, occ, tz) or event
    first = one.start_date if one.all_day else one.starts_at.astimezone(tz).date()
    today = datetime.now(tz).date()
    return render(request, "events/copy.html", {
        "event": event,
        "one": one,
        "occ": one.occ,
        "source_day": first,
        "today": today,
        "months": _months(max(first, today), 3),
        "members": active_members(db),
        "member_ids": [m.id for m in event.members],
        "when": items_for_day([one], first, tz)[0].detail if items_for_day([one], first, tz) else "",
        "next": safe_next(next),
        "idle_seconds": WALL_IDLE_SECONDS if is_wall(request) else 0,
    })


@router.post("/events/{event_id}/copy")
async def event_copy(request: Request, event_id: int, db: Session = Depends(get_db)):
    event = _event_or_404(db, event_id)
    raw = await _raw_form(request)
    tz = _tz(db)
    one = occurrence_of(event, raw.get("occ"), tz) or event
    days = sorted({d for d in (_date_or_none(v) for v in raw["dates"]) if d})[:60]
    if not days:
        return redirect(f"/events/{event.id}/copy?next={safe_next(raw.get('next'))}")
    members = active_members(db)
    chosen = [m for m in members if str(m.id) in raw["member_ids"]]
    calendar = event.calendar if event.calendar and event.calendar.writable and event.calendar.enabled else None
    for d in days:
        fields = {"title": event.title, "location": event.location, "notes": event.notes, "icon": event.icon,
                  "all_day": event.all_day}
        if event.all_day:
            fields.update(start_date=d, end_date=d + (one.end_date - one.start_date))
        else:
            start = one.starts_at.astimezone(tz)
            starts_at = datetime.combine(d, start.time(), tzinfo=tz)
            fields.update(starts_at=starts_at, ends_at=starts_at + (one.ends_at - one.starts_at))
        copy = Event(household_id=event.household_id, calendar_id=calendar.id if calendar else None, **fields)
        copy.members = chosen
        _mark_changed(copy)
        db.add(copy)
    bump_version(db)
    db.commit()
    _after_change(request, calendar.id if calendar else None)
    return redirect(safe_next(raw.get("next")))


def _date_or_none(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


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
            "schools": school_notes(db, d, d),
            "prev_day": d - timedelta(days=1),
            "next_day": d + timedelta(days=1),
            # Back to the normal wall if this day is in this week, else the week it's in.
            "week_link": "/week" if sunday_of(d) == sunday_of(today) else f"/week?start={sunday_of(d).isoformat()}",
            "here": f"/day/{d.isoformat()}",
            "idle_seconds": WALL_IDLE_SECONDS if is_wall(request) else 0,
        },
    )
