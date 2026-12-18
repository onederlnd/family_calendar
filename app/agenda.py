"""Calendar logic: which events fall on which day, time labels, and the event form.

Everything here works in the household's timezone. Timed events are stored in UTC and
converted for display; all-day events are plain dates.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.models import Event, Member
from app.repeats import MAX_COUNT, build_rule, form_choice, occurrences

DEFAULT_DURATION = timedelta(hours=1)


# ---------- Formatting ----------


def fmt_time(dt: datetime) -> str:
    """9 AM, 9:30 AM."""
    hour = dt.strftime("%I").lstrip("0") or "12"
    minutes = f":{dt.minute:02d}" if dt.minute else ""
    return f"{hour}{minutes} {dt.strftime('%p')}"


def fmt_range(start: datetime, end: datetime) -> str:
    return f"{fmt_time(start)} – {fmt_time(end)}"


def day_bounds(d: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Start of this day and start of the next, in the household timezone."""
    return datetime.combine(d, time.min, tzinfo=tz), datetime.combine(d + timedelta(days=1), time.min, tzinfo=tz)


# ---------- Placing events on days ----------


@dataclass
class DayItem:
    event: Event
    label: str  # short, for the week view: "All day", "9 AM", "until 1 AM"
    detail: str  # longer, for the day view: "9 AM – 10:30 AM"
    whole_day: bool
    sort_key: tuple


def events_between(db: Session, first_day: date, end_day: date, tz: ZoneInfo) -> list[Event]:
    """Events that touch any day from first_day up to (not including) end_day. A repeating
    event comes once for each of its times (as an Occurrence, see app/repeats.py)."""
    start, _ = day_bounds(first_day, tz)
    end, _ = day_bounds(end_day, tz)
    query = select(Event).where(
        Event.deleted.is_(False),
        Event.rrule.is_(None),
        or_(
            and_(Event.all_day.is_(False), Event.starts_at < end, Event.ends_at > start),
            and_(Event.all_day.is_(True), Event.start_date < end_day, Event.end_date > first_day),
        )
    )
    events = list(db.scalars(query))
    series = list(db.scalars(select(Event).where(
        Event.deleted.is_(False),
        Event.rrule.is_not(None),
        or_(and_(Event.all_day.is_(False), Event.starts_at < end),
            and_(Event.all_day.is_(True), Event.start_date < end_day)),
    )))
    if series:
        # Times of a Google repeating event that were changed or cancelled there are stored on
        # their own; skip those times in the series.
        changed: dict[tuple, set[str]] = {}
        for cal_id, gid, key in db.execute(select(Event.calendar_id, Event.recurring_google_id, Event.original_start)
                                           .where(Event.recurring_google_id.is_not(None))):
            changed.setdefault((cal_id, gid), set()).add(key)
        for s in series:
            events += occurrences(s, first_day, end_day, tz, changed.get((s.calendar_id, s.google_event_id), set()))
    return events


def items_for_day(events: list[Event], d: date, tz: ZoneInfo) -> list[DayItem]:
    day_start, day_end = day_bounds(d, tz)
    items = []
    for e in events:
        if e.all_day:
            if e.start_date <= d < e.end_date:
                items.append(DayItem(e, "All day", "All day", True, (0, 0, e.title.lower())))
            continue

        start, end = e.starts_at.astimezone(tz), e.ends_at.astimezone(tz)
        if not (start < day_end and end > day_start):
            continue
        before, after = start < day_start, end > day_end
        if before and after:
            items.append(DayItem(e, "All day", "All day", True, (0, 0, e.title.lower())))
        elif before:
            label = f"until {fmt_time(end)}"
            items.append(DayItem(e, label, label, False, (1, 0, e.title.lower())))
        else:
            minutes = start.hour * 60 + start.minute
            detail = f"from {fmt_time(start)}" if after else fmt_range(start, end)
            items.append(DayItem(e, fmt_time(start), detail, False, (1, minutes, e.title.lower())))
    return sorted(items, key=lambda i: i.sort_key)


def is_for(event: Event, member: Member) -> bool:
    """The event names this person, or (naming nobody) is on a Google calendar that's theirs."""
    if event.members:
        return any(m.id == member.id for m in event.members)
    return event.calendar is not None and event.calendar.member_id == member.id


def is_for_everyone(event: Event) -> bool:
    """Names nobody and isn't on anyone's own calendar: a whole-family event."""
    return not event.members and (event.calendar is None or event.calendar.member_id is None)


def agenda_for(db: Session, member: Member, first: date, days: int, tz: ZoneInfo) -> list[dict]:
    """A person's upcoming days (only days with something on), their events plus family events."""
    today = datetime.now(tz).date()
    end = first + timedelta(days=days)
    events = [e for e in events_between(db, first, end, tz) if is_for(e, member) or is_for_everyone(e)]
    out = []
    for i in range(days):
        d = first + timedelta(days=i)
        items = items_for_day(events, d, tz)
        if items or d == today:
            out.append({"date": d, "is_today": d == today, "is_tomorrow": d == today + timedelta(days=1), "items": items})
    return out


def sunday_of(d: date) -> date:
    """The Sunday that starts d's week (weeks run Sunday to Saturday)."""
    return d - timedelta(days=(d.weekday() + 1) % 7)


def week_of(start: date, tz: ZoneInfo, db: Session) -> list[dict]:
    today = datetime.now(tz).date()
    days = [start + timedelta(days=i) for i in range(7)]
    events = events_between(db, days[0], days[-1] + timedelta(days=1), tz)
    return [
        {
            "date": d,
            "weekday": d.strftime("%A"),
            "is_past": d < today,
            "day": d.day,
            "is_today": d == today,
            "items": items_for_day(events, d, tz),
        }
        for d in days
    ]


def week_title(start: date) -> str:
    """Dec 11 – 17, Dec 28 – Jan 3."""
    end = start + timedelta(days=6)
    if start.month == end.month:
        return f"{start.strftime('%B')} {start.day} – {end.day}"
    return f"{start.strftime('%b')} {start.day} – {end.strftime('%b')} {end.day}"


# ---------- The add/edit form ----------


def _parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _parse_time(value: str) -> time | None:
    try:
        return time.fromisoformat(value.strip())
    except ValueError:
        return None


def form_values_for(event: Event, tz: ZoneInfo) -> dict:
    """Turn a stored event into the strings the form shows."""
    values = {
        "title": event.title,
        "location": event.location or "",
        "notes": event.notes or "",
        "all_day": event.all_day,
        "member_ids": [m.id for m in event.members],
        "icon": event.icon or "",
        **form_choice(event.rrule, tz),
    }
    if event.all_day:
        values.update(
            start_date=event.start_date.isoformat(),
            end_date=(event.end_date - timedelta(days=1)).isoformat(),
            start_time="",
            end_time="",
        )
    else:
        start, end = event.starts_at.astimezone(tz), event.ends_at.astimezone(tz)
        values.update(
            start_date=start.date().isoformat(),
            start_time=start.strftime("%H:%M"),
            end_date=end.date().isoformat(),
            end_time=end.strftime("%H:%M"),
        )
    return values


def blank_form_values(d: date, tz: ZoneInfo) -> dict:
    """A new event on day d, starting at the next whole hour if d is today, else 9 AM."""
    now = datetime.now(tz)
    if d == now.date() and now.hour < 22:
        start = time(now.hour + 1)
    else:
        start = time(9)
    end = time(start.hour + 1)
    return {
        "title": "",
        "location": "",
        "notes": "",
        "all_day": False,
        "start_date": d.isoformat(),
        "start_time": start.strftime("%H:%M"),
        "end_date": d.isoformat(),
        "end_time": end.strftime("%H:%M"),
        "member_ids": [],
        "icon": "",
        **form_choice(None),
    }


def parse_event_form(raw: dict, tz: ZoneInfo, members: list[Member],
                     current_rule: str | None = None) -> tuple[dict, dict, dict]:
    """Validate the form. current_rule is the event's repeat rule, kept if "custom" stays picked.

    Returns (values to redisplay, errors, fields to save on the Event).
    """
    valid_ids = {m.id for m in members}
    member_ids = []
    for v in raw.get("member_ids", []):
        if str(v).isdigit() and int(v) in valid_ids:
            member_ids.append(int(v))

    values = {
        "title": raw.get("title", "").strip(),
        "location": raw.get("location", "").strip(),
        "notes": raw.get("notes", "").strip(),
        "all_day": bool(raw.get("all_day")),
        "start_date": raw.get("start_date", "").strip(),
        "start_time": raw.get("start_time", "").strip(),
        "end_date": raw.get("end_date", "").strip(),
        "end_time": raw.get("end_time", "").strip(),
        "member_ids": member_ids,
        "icon": raw.get("icon", "").strip()[:16],
        "repeat": raw.get("repeat", "none"),
        "repeat_days": [d for d in raw.get("repeat_days", []) if d in ("MO", "TU", "WE", "TH", "FR", "SA", "SU")],
        "ends": raw.get("ends", "never"),
        "until": raw.get("until", "").strip(),
        "count": raw.get("count", "").strip(),
    }
    errors: dict[str, str] = {}

    if not 1 <= len(values["title"]) <= 200:
        errors["title"] = "Give the event a name."
    if len(values["location"]) > 200:
        errors["location"] = "Keep the location under 200 characters."
    if len(values["notes"]) > 2000:
        errors["notes"] = "Keep notes under 2000 characters."

    start_date = _parse_date(values["start_date"])
    end_date = _parse_date(values["end_date"]) if values["end_date"] else start_date
    if start_date is None:
        errors["start"] = "Pick a start date."
    if end_date is None:
        errors["end"] = "Pick a valid end date."

    fields: dict = {
        "title": values["title"],
        "location": values["location"] or None,
        "notes": values["notes"] or None,
        "all_day": values["all_day"],
        "icon": values["icon"],
    }

    if start_date and end_date and values["all_day"]:
        if end_date < start_date:
            errors["end"] = "The end date can't be before the start date."
        fields.update(
            start_date=start_date, end_date=end_date + timedelta(days=1), starts_at=None, ends_at=None
        )
    elif start_date and end_date:
        start_time = _parse_time(values["start_time"])
        if start_time is None:
            errors["start"] = "Pick a start time, or tick All day."
        else:
            starts_at = datetime.combine(start_date, start_time, tzinfo=tz)
            if values["end_time"]:
                end_time = _parse_time(values["end_time"])
                if end_time is None:
                    errors["end"] = "Pick a valid end time."
                    ends_at = None
                else:
                    ends_at = datetime.combine(end_date, end_time, tzinfo=tz)
            else:
                ends_at = starts_at + DEFAULT_DURATION
            if ends_at is not None and ends_at <= starts_at:
                errors["end"] = "The end has to be after the start."
            fields.update(starts_at=starts_at, ends_at=ends_at, start_date=None, end_date=None)

    until = _parse_date(values["until"]) if values["until"] else None
    count = int(values["count"]) if values["count"].isdigit() else None
    if values["repeat"] == "custom" and current_rule:
        fields["rrule"] = current_rule
    elif values["repeat"] in ("none", "custom"):
        fields["rrule"] = None
    else:
        if values["ends"] == "on" and (until is None or (start_date and until < start_date)):
            errors["repeat"] = "Pick the last day it repeats (on or after the start)."
        elif values["ends"] == "after" and not (count and 1 <= count <= MAX_COUNT):
            errors["repeat"] = f"Pick how many times, from 1 to {MAX_COUNT}."
        fields["rrule"] = build_rule(values["repeat"], values["repeat_days"], values["ends"], until, count,
                                     start_date or date.today(), values["all_day"], tz)
    return values, errors, fields
