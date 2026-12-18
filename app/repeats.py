"""Repeating events.

A repeating event is stored once, with an iCalendar RRULE ("FREQ=WEEKLY;BYDAY=MO,WE") – the
same rule Google Calendar uses – and expanded into its times when a page needs them.

Each time of a repeating event has a key: "20261218T150000Z" (its start in UTC) for timed
events, "20261218" for all-day ones. These match Google's EXDATE values and the endings of
Google's ids for single times, so the same key works here and there.
"""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from dateutil.rrule import rrulestr

from app.models import Event

DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]  # date.weekday() order
DAY_NAMES = {"MO": "Mon", "TU": "Tue", "WE": "Wed", "TH": "Thu", "FR": "Fri", "SA": "Sat", "SU": "Sun"}
WEEKDAYS = "MO,TU,WE,TH,FR"
MAX_COUNT = 500
CHOICES = [("none", "Never"), ("daily", "Every Day"), ("weekdays", "Weekdays"), ("weekly", "Weekly"),
           ("biweekly", "Every 2 Weeks"), ("monthly", "Monthly")]


# ---------- Keys ----------


def key_for(start: datetime | date) -> str:
    if isinstance(start, datetime):
        return start.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return start.strftime("%Y%m%d")


def start_of_key(key: str, tz: ZoneInfo) -> datetime | date | None:
    """The start a key stands for: an aware datetime (household time) or a date."""
    try:
        if "T" in key:
            return datetime.strptime(key, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone(tz)
        return datetime.strptime(key, "%Y%m%d").date()
    except ValueError:
        return None


def exdate_keys(event: Event) -> set[str]:
    return {k for k in (event.exdates or "").split(",") if k}


def add_exdate(event: Event, key: str) -> None:
    keys = exdate_keys(event) | {key}
    event.exdates = ",".join(sorted(keys))


# ---------- Rules ----------


def rule_parts(rule: str | None) -> dict[str, str]:
    parts = {}
    for piece in (rule or "").split(";"):
        if "=" in piece:
            k, v = piece.split("=", 1)
            parts[k.strip().upper()] = v.strip()
    return parts


def _join(parts: dict[str, str]) -> str:
    order = ["FREQ", "INTERVAL", "BYDAY", "BYMONTHDAY", "UNTIL", "COUNT"]
    keys = [k for k in order if k in parts] + [k for k in parts if k not in order]
    return ";".join(f"{k}={parts[k]}" for k in keys)


def until_value(last_day: date, all_day: bool, tz: ZoneInfo) -> str:
    """UNTIL for a rule that ends on last_day (that day included)."""
    if all_day:
        return last_day.strftime("%Y%m%d")
    end = datetime.combine(last_day, time(23, 59, 59), tzinfo=tz)
    return end.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def build_rule(choice: str, days: list[str], ends: str, until: date | None, count: int | None,
               first_day: date, all_day: bool, tz: ZoneInfo) -> str | None:
    """A rule from the form's choices, or None for "Never"."""
    if choice == "daily":
        parts = {"FREQ": "DAILY"}
    elif choice == "weekdays":
        parts = {"FREQ": "WEEKLY", "BYDAY": WEEKDAYS}
    elif choice in ("weekly", "biweekly"):
        picked = [d for d in DAYS if d in days] or [DAYS[first_day.weekday()]]
        parts = {"FREQ": "WEEKLY", "BYDAY": ",".join(picked)}
        if choice == "biweekly":
            parts["INTERVAL"] = "2"
    elif choice == "monthly":
        parts = {"FREQ": "MONTHLY"}
    else:
        return None
    if ends == "on" and until:
        parts["UNTIL"] = until_value(until, all_day, tz)
    elif ends == "after" and count:
        parts["COUNT"] = str(count)
    return _join(parts)


def form_choice(rule: str | None, tz: ZoneInfo | None = None) -> dict:
    """The form's choices for a stored rule. A rule the form can't show (made in Google,
    say) is "custom" and is kept as it is unless someone picks something else."""
    p = rule_parts(rule)
    out = {"repeat": "none", "repeat_days": [], "ends": "never", "until": "", "count": ""}
    if not p:
        return out
    freq, interval, byday = p.get("FREQ"), p.get("INTERVAL", "1"), p.get("BYDAY", "")
    days = [d for d in byday.split(",") if d]
    simple_days = all(d in DAYS for d in days)
    extra = set(p) - {"FREQ", "INTERVAL", "BYDAY", "UNTIL", "COUNT", "WKST"}
    if extra or not simple_days:
        out["repeat"] = "custom"
    elif freq == "DAILY" and interval == "1" and not days:
        out["repeat"] = "daily"
    elif freq == "WEEKLY" and interval == "1" and byday == WEEKDAYS:
        out["repeat"] = "weekdays"
    elif freq == "WEEKLY" and interval in ("1", "2"):
        out["repeat"] = "weekly" if interval == "1" else "biweekly"
        out["repeat_days"] = days
    elif freq == "MONTHLY" and interval == "1" and not days:
        out["repeat"] = "monthly"
    else:
        out["repeat"] = "custom"
    if "UNTIL" in p:
        out["ends"] = "on"
        last = _until_date(p["UNTIL"], tz)
        out["until"] = last.isoformat() if last else ""
    elif "COUNT" in p:
        out["ends"] = "after"
        out["count"] = p["COUNT"]
    return out


def _until_date(value: str, tz: ZoneInfo | None = None) -> date | None:
    try:
        if value.endswith("Z"):
            dt = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            return dt.astimezone(tz).date() if tz else dt.date()
        return datetime.strptime(value[:8], "%Y%m%d").date()
    except ValueError:
        return None


def describe(rule: str | None, tz: ZoneInfo | None = None) -> str:
    """ "Every week on Mon, Wed · until Jun 1" """
    p = rule_parts(rule)
    if not p:
        return ""
    freq, n = p.get("FREQ", ""), int(p.get("INTERVAL", "1") or 1) if p.get("INTERVAL", "1").isdigit() else 1
    unit = {"DAILY": "day", "WEEKLY": "week", "MONTHLY": "month", "YEARLY": "year"}.get(freq, "time")
    text = f"Every {unit}" if n == 1 else f"Every {n} {unit}s"
    days = [d[-2:] for d in p.get("BYDAY", "").split(",") if d]
    if p.get("BYDAY") == WEEKDAYS and n == 1:
        text = "Every weekday"
    elif days and all(d in DAY_NAMES for d in days):
        text += " on " + ", ".join(DAY_NAMES[d] for d in days)
    if "UNTIL" in p and (last := _until_date(p["UNTIL"], tz)):
        text += f" · until {last.strftime('%b')} {last.day}"
    elif "COUNT" in p:
        text += f" · {p['COUNT']} times"
    return text


def end_before(rule: str, key: str, all_day: bool, tz: ZoneInfo) -> str:
    """The rule, stopped just before the time with this key ("this and following")."""
    p = rule_parts(rule)
    p.pop("COUNT", None)
    start = start_of_key(key, tz)
    if isinstance(start, datetime):
        p["UNTIL"] = (start - timedelta(seconds=1)).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    elif isinstance(start, date):
        p["UNTIL"] = (start - timedelta(days=1)).strftime("%Y%m%d")
    return _join(p)


def _normalized(rule: str, aware: bool, tz: ZoneInfo) -> str:
    """dateutil wants UNTIL in UTC for timed events and a plain date for all-day ones."""
    p = rule_parts(rule)
    until = p.get("UNTIL")
    if until:
        if aware and not until.endswith("Z"):
            try:
                if "T" in until:
                    local = datetime.strptime(until, "%Y%m%dT%H%M%S").replace(tzinfo=tz)
                else:
                    local = datetime.combine(datetime.strptime(until, "%Y%m%d").date(), time(23, 59, 59), tzinfo=tz)
                p["UNTIL"] = local.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            except ValueError:
                p.pop("UNTIL")
        elif not aware:
            p["UNTIL"] = until[:8]
    return _join(p)


# ---------- Expanding ----------


class Occurrence:
    """One time of a repeating event. Reads like the Event, with this time's start and end."""

    def __init__(self, event: Event, key: str, **times):
        self.event = event
        self.occ = key
        self.starts_at = times.get("starts_at")
        self.ends_at = times.get("ends_at")
        self.start_date = times.get("start_date")
        self.end_date = times.get("end_date")

    def __getattr__(self, name):
        return getattr(self.event, name)

    def link(self, next_url: str = "") -> str:
        return Event.link(self, next_url)

    def __eq__(self, other):
        return isinstance(other, Occurrence) and other.event.id == self.event.id and other.occ == self.occ

    def __hash__(self):
        return hash((self.event.id, self.occ))

    def __repr__(self):
        return f"<Occurrence {self.event.id} {self.occ}>"


def occurrences(event: Event, first_day: date, end_day: date, tz: ZoneInfo, skip: set[str] = frozenset(),
                limit: int = 1000) -> list[Occurrence]:
    """The times of a repeating event that touch any day from first_day up to end_day."""
    skip = set(skip) | exdate_keys(event)
    out = []
    try:
        if event.all_day:
            length = event.end_date - event.start_date
            start = datetime.combine(event.start_date, time.min)
            rule = rrulestr(_normalized(event.rrule, False, tz), dtstart=start)
            after = datetime.combine(first_day - length, time.min)
            before = datetime.combine(end_day, time.min) - timedelta(seconds=1)
            for dt in rule.between(after, before, inc=True)[:limit]:
                d = dt.date()
                key = key_for(d)
                if key not in skip and d + length > first_day:
                    out.append(Occurrence(event, key, start_date=d, end_date=d + length))
        else:
            length = event.ends_at - event.starts_at
            start = event.starts_at.astimezone(tz)
            rule = rrulestr(_normalized(event.rrule, True, tz), dtstart=start)
            window_start = datetime.combine(first_day, time.min, tzinfo=tz)
            window_end = datetime.combine(end_day, time.min, tzinfo=tz)
            for dt in rule.between(window_start - length, window_end, inc=False)[:limit]:
                key = key_for(dt)
                if key not in skip and dt + length > window_start:
                    out.append(Occurrence(event, key, starts_at=dt.astimezone(timezone.utc),
                                          ends_at=(dt + length).astimezone(timezone.utc)))
    except (ValueError, TypeError, OverflowError):
        return []  # a rule we can't read: show nothing rather than break the page
    return out


def occurrence_of(event: Event, key: str | None, tz: ZoneInfo) -> Occurrence | None:
    """The time with this key, if the event has it."""
    if not key or not event.rrule:
        return None
    start = start_of_key(key, tz)
    if start is None:
        return None
    d = start.date() if isinstance(start, datetime) else start
    for o in occurrences(event, d, d + timedelta(days=1), tz):
        if o.occ == key:
            return o
    return None
