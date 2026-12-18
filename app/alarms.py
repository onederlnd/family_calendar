"""Alarms and quick timers that ring on the wall.

An alarm rings at its time on the days it's set for, for ten minutes at most, until someone taps
"I'm Up!" (or snoozes it for five minutes). "School Days" follows Parents → School: weekdays the
alarm's kids have school (not days off, not summer). Times are the household's own clock, so an
alarm at 6:45 rings at 6:45 on both sides of a clock change.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PETS, Alarm, AlarmTimer
from app.school import days_off_between, school_kids

RING_FOR = timedelta(minutes=10)  # an alarm nobody answers stops by itself
SNOOZE = timedelta(minutes=5)
QUICK_MINUTES = (5, 10, 20)
LOOK_AHEAD = 8  # days searched for the next time an alarm rings

NAMES = [("☀️", "Wake Up!"), ("🚌", "Bus Soon"), ("🌙", "Bedtime"), ("💊", "Medicine")]
DAYS = [("school", "School Days"), ("every", "Every Day"), ("weekdays", "Weekdays"), ("weekends", "Weekends"),
        ("once", "Once")]
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SOUNDS = [("rooster", "🐓", "Rooster"), ("bells", "🔔", "Bells"), ("tune", "🎵", "Happy Tune"), ("pet", "🐶", "Their Pet")]
SOUND_KEYS = {key for key, _, _ in SOUNDS}


def clock(hhmm: str) -> str:
    """ "06:45" -> "6:45 AM" """
    h, m = map(int, hhmm.split(":"))
    return f"{(h % 12) or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def days_text(alarm: Alarm) -> str:
    if alarm.days == "once":
        return f"Once, {alarm.once_on.strftime('%a %b')} {alarm.once_on.day}" if alarm.once_on else "Once"
    named = dict(DAYS)
    if alarm.days in named:
        return named[alarm.days]
    picked = [WEEKDAYS[int(n)] for n in alarm.days.split(",") if n.isdigit() and int(n) < 7]
    return ", ".join(picked) or "No days"


def _rings_on(alarm: Alarm, day: date, off: dict[int, dict[date, str]], at_school: set[int]) -> bool:
    """Whether the alarm is set for this day (before any skip)."""
    kind = alarm.days
    if kind == "once":
        return alarm.once_on == day
    if kind == "every":
        return True
    if kind == "weekdays":
        return day.weekday() < 5
    if kind == "weekends":
        return day.weekday() >= 5
    if kind == "school":
        if day.weekday() >= 5:
            return False
        kids = [m.id for m in alarm.members if m.id in at_school] or sorted(at_school)
        if not kids:  # nobody is on a school: every weekday counts
            return True
        return any(day not in off.get(k, {}) for k in kids)
    return str(day.weekday()) in kind.split(",")


def local_moment(day: date, hhmm: str, tz: ZoneInfo) -> datetime:
    """The alarm's time on a day, on the household's clock (a time skipped by a clock change
    lands just after it)."""
    h, m = map(int, hhmm.split(":"))
    moment = datetime.combine(day, time(h, m), tzinfo=tz)
    return moment.astimezone(ZoneInfo("UTC")).astimezone(tz)  # normalises a skipped time


@dataclass
class Plan:
    """What the alarms look like from one moment: which ring now, and the next one coming."""

    ringing: list[dict]
    next_alarm: tuple[datetime, Alarm] | None
    timers: list[AlarmTimer]


def occurrences(db: Session, alarm: Alarm, first: date, days: int, tz: ZoneInfo) -> list[datetime]:
    off = days_off_between(db, first, first + timedelta(days=days))
    at_school = school_kids(db)
    out = []
    for i in range(days + 1):
        d = first + timedelta(days=i)
        if alarm.skip_on == d or not _rings_on(alarm, d, off, at_school):
            continue
        out.append(local_moment(d, alarm.at, tz))
    return out


def plan(db: Session, now: datetime) -> Plan:
    """`now` is aware, on the household's clock."""
    tz = now.tzinfo
    today = now.date()
    ringing, upcoming = [], []
    for alarm in db.scalars(select(Alarm).where(Alarm.enabled.is_(True)).order_by(Alarm.at, Alarm.id)):
        times = occurrences(db, alarm, today - timedelta(days=1), LOOK_AHEAD, tz)
        for t in times:
            day = t.date()
            started = t
            if alarm.snooze_until and alarm.snooze_until.astimezone(tz).date() == day and alarm.handled_on != day:
                started = alarm.snooze_until.astimezone(tz)
            if started <= now < started + RING_FOR and alarm.handled_on != day:
                ringing.append({"kind": "alarm", "alarm": alarm, "at": t, "started": started, "id": alarm.id})
                break
        later = [t for t in times if t > now and alarm.handled_on != t.date()]
        if alarm.snooze_until and alarm.snooze_until > now and alarm.handled_on != now.date():
            later.insert(0, alarm.snooze_until.astimezone(tz))
        if later:
            upcoming.append((later[0], alarm))
    timers = list(db.scalars(select(AlarmTimer).where(AlarmTimer.stopped.is_(False)).order_by(AlarmTimer.ends_at)))
    live = []
    for timer in timers:
        ends = timer.ends_at.astimezone(tz)
        if ends <= now < ends + RING_FOR:
            ringing.append({"kind": "timer", "timer": timer, "at": ends, "started": ends, "id": timer.id})
            live.append(timer)
        elif now < ends:
            live.append(timer)
    upcoming.sort(key=lambda pair: (pair[0], pair[1].id))
    return Plan(ringing=ringing, next_alarm=upcoming[0] if upcoming else None, timers=live)


def handle(alarm: Alarm, now: datetime) -> None:
    """ "I'm Up!": done for today. A "once" alarm turns itself off."""
    alarm.handled_on = now.date()
    alarm.snooze_until = None
    if alarm.days == "once":
        alarm.enabled = False


def snooze(alarm: Alarm, now: datetime) -> None:
    alarm.snooze_until = now + SNOOZE


def ring_words(alarm: Alarm) -> str:
    """ "☀️ Wake up, Sam and Kim!" """
    kids = [m.name for m in alarm.members]
    name = alarm.name.rstrip("!")
    if not kids:
        return f"{alarm.icon} {name}!"
    who = kids[0] if len(kids) == 1 else ", ".join(kids[:-1]) + " and " + kids[-1]
    words = name[:1] + name[1:].lower() if name.istitle() and " " in name else name
    return f"{alarm.icon} {words}, {who}!"


PET_FACES = {"puppy": "🐶", "kitten": "🐱", "bunny": "🐰", "fish": "🐟", "dragon": "🐉"}


def pet_line(alarm: Alarm) -> str:
    """A cheer from the first kid's pet: '🐰 Clover says: "Rise and shine!"' """
    kid = next((m for m in alarm.members if not m.is_parent and m.pet_kind in PETS), None)
    if kid is None:
        return ""
    words = alarm.name.lower()
    if "wake" in words or "morning" in words:
        cheer = "Rise and shine! Morning routine is next."
    elif "bed" in words or "night" in words:
        cheer = "Time for bed. Sweet dreams!"
    elif "bus" in words or "shoe" in words:
        cheer = "Shoes on, the bus is coming!"
    else:
        cheer = "It's time! You've got this."
    name = kid.pet_name or PETS[kid.pet_kind][1]
    return f'{PET_FACES.get(kid.pet_kind, "🐾")} {name} says: "{cheer}"'
