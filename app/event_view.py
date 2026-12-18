"""What an event's page shows, worked out ahead so the template stays simple: when it is in
words, a friendly countdown for the kids, a Maps link for the place and the repeat in words."""

from datetime import date, datetime, timedelta
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

from app.agenda import fmt_time
from app.kid_day import icon_of
from app.repeats import describe

MAPS = "https://www.google.com/maps/search/?api=1&query="


def _day(d: date) -> str:
    return f"{d.strftime('%a %b')} {d.day}"  # "Tue Dec 22"


def when_text(e, tz: ZoneInfo) -> str:
    """ "Tue Dec 22 · 5 PM – 6:30 PM", "Sat Dec 26 · All Day", "Dec 22 – Dec 24 · All Day" """
    if e.all_day:
        last = e.end_date - timedelta(days=1)
        days = _day(e.start_date) if last == e.start_date else f"{_day(e.start_date)} – {_day(last)}"
        return f"{days} · All Day"
    start, end = e.starts_at.astimezone(tz), e.ends_at.astimezone(tz)
    if start.date() == end.date():
        return f"{_day(start.date())} · {fmt_time(start)} – {fmt_time(end)}"
    return f"{_day(start.date())} {fmt_time(start)} – {_day(end.date())} {fmt_time(end)}"


def countdown_text(e, now: datetime) -> str:
    """For the kids: "Happening now 🎉", "Today at 5 PM!", "Tomorrow!", "In 3 days!", "Yesterday"."""
    tz = now.tzinfo
    today = now.date()
    if e.all_day:
        first, last = e.start_date, e.end_date - timedelta(days=1)
        if first <= today <= last:
            return "Today! 🎉"
        start_day, start = first, None
        over = last < today
    else:
        start, end = e.starts_at.astimezone(tz), e.ends_at.astimezone(tz)
        if start <= now < end:
            return "Happening now 🎉"
        start_day = start.date()
        over = end <= now
    if over:
        ago = (today - (e.end_date - timedelta(days=1) if e.all_day else e.ends_at.astimezone(tz).date())).days
        return "Earlier today" if ago == 0 else "Yesterday" if ago == 1 else f"{ago} days ago"
    days = (start_day - today).days
    if days == 0:
        return f"Today at {fmt_time(start)}!" if start else "Today! 🎉"
    if days == 1:
        return "Tomorrow!"
    if days < 7:
        return f"In {days} days!"
    weeks = days // 7
    return f"In {weeks} week{'s' if weeks > 1 else ''}!" if days < 60 else f"In {days} days"


def maps_url(location: str | None) -> str | None:
    return MAPS + quote_plus(location) if location and location.strip() else None


def is_birthday_event(e) -> bool:
    return "birthday" in e.title.lower() or (getattr(e, "icon", "") == "🎂")


def view_data(e, tz: ZoneInfo, now: datetime) -> dict:
    """Everything the event page needs besides the event itself (e may be one time of a
    repeating event)."""
    first = e.members[0] if e.members else None
    return {
        "icon": icon_of(e),
        "when": when_text(e, tz),
        "countdown": countdown_text(e, now),
        "repeat": describe(e.rrule, tz),
        "maps": maps_url(e.location),
        "color": first.color if first else (e.calendar.color if e.calendar else None),
        "birthday": is_birthday_event(e),
    }
