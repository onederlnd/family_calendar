"""A kid's own page: their day as a path of stickers from morning to bedtime, what's next,
their pet, jobs up for grabs, and the week ahead."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.agenda import agenda_for, items_for_day, events_between, is_for, is_for_everyone
from app.chores import chores_for_day
from app.models import BEDTIME, MORNING, Household, Member
from app.routines import current_period, custom_routines, routines_for
from app.school import days_off_between, school_hours

AFTER_SCHOOL = 15 * 60 + 30  # chores sit on the path after school (they have no time of their own)
WEEK_AHEAD = 7


@dataclass
class Stop:
    """One sticker on the path."""

    kind: str  # "routine", "event" or "chore"
    title: str
    icon: str
    minutes: int  # when in the day, for the order (all-day events first)
    time: str = ""  # "4:30 PM", "All day", ""
    sub: str = ""
    done: bool = False
    now: bool = False
    next: bool = False
    starts: datetime | None = None  # for "Next up" (timed things only)
    href: str = ""  # events open their page
    chore: object = None  # a chore instance: the sticker ticks it off
    routine: dict | None = None
    period: str = ""
    extra: dict = field(default_factory=dict)


def _hhmm(text: str) -> int:
    h, m = text.split(":")
    return int(h) * 60 + int(m)


def _clock(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{(h % 12) or 12}{':%02d' % m if m else ''} {'AM' if h < 12 else 'PM'}"


EVENT_ICONS = [
    ("⚽", ("soccer", "football")), ("🏀", ("basketball",)), ("⚾", ("baseball", "softball", "t-ball")),
    ("🏊", ("swim", "swimming", "pool")), ("🩰", ("dance", "ballet")), ("🎹", ("piano",)),
    ("🎵", ("music", "choir", "band", "guitar", "violin")), ("🥋", ("karate", "taekwondo", "martial")),
    ("🤸", ("gym", "gymnastics", "tumbling")), ("🎂", ("birthday", "party")), ("🦷", ("dentist",)),
    ("🩺", ("doctor", "checkup", "appointment")), ("✂️", ("haircut",)), ("⛪", ("church",)),
    ("📚", ("library", "reading", "homework", "tutor")), ("🏫", ("school", "class")),
    ("🍕", ("pizza", "dinner", "lunch", "breakfast")), ("👵", ("grandma", "grandpa", "nana", "papa")),
    ("🎬", ("movie", "cinema")), ("🏕️", ("camp", "camping")), ("✈️", ("flight", "trip", "airport")),
    ("🏒", ("hockey", "skating")), ("🎾", ("tennis",)), ("🏐", ("volleyball",)), ("🎨", ("art", "craft", "paint")),
    ("⚜️", ("scout",)), ("🧸", ("playdate", "play date")), ("🐾", ("vet",)), ("🛒", ("grocery", "shopping")),
    ("🎲", ("game night",)), ("🎄", ("christmas",)), ("🎃", ("halloween",)), ("💼", ("work",)),
]

# The pictures offered on the event form, besides the one picked from the title.
ICON_CHOICES = ["📅", "⚽", "🏀", "⚾", "🏊", "🩰", "🎹", "🎵", "🥋", "🤸", "🏒", "🎾", "🎂", "🎉", "🦷", "🩺",
                "✂️", "⛪", "📚", "🏫", "🍕", "👵", "🎬", "🏕️", "✈️", "🚗", "🎨", "⚜️", "🧸", "🐾", "🛒", "🎲",
                "🎄", "🎃", "💼", "🏠", "⭐", "❤️"]


def icon_of(event) -> str:
    """An event's picture: the one chosen for it, else one picked from its title."""
    return getattr(event, "icon", "") or event_icon(event.title)


def event_icon(title: str) -> str:
    words = title.lower()
    for icon, keys in EVENT_ICONS:
        if any(k in words for k in keys):
            return icon
    return "📅"


def _from_now(start: datetime, now: datetime) -> str:
    """ "in 1 hr 20 min", "in 5 min", "now" """
    mins = int((start - now).total_seconds() // 60)
    if mins <= 0:
        return "now"
    h, m = divmod(mins, 60)
    if h and m:
        return f"in {h} hr {m} min"
    return f"in {h} hr" if h else f"in {m} min"


def path_for(db: Session, household: Household, member: Member, now: datetime) -> list[Stop]:
    """Today's stickers in order: morning routine, events, chores, bedtime routine."""
    tz = ZoneInfo(household.timezone)
    today = now.date()
    minute_now = now.hour * 60 + now.minute
    stops: list[Stop] = []

    routines = [(MORNING, household.morning_from, household.morning_until, "🌅"),
                (BEDTIME, household.bedtime_from, None, "🌙")]
    routines += [(r.key, r.from_time, r.until_time, r.icon or "✅") for r in custom_routines(db)]
    for period, start, until, icon in routines:
        r = routines_for(db, period, today, [member]).get(member.id)
        if not r:
            continue
        begins = min(_hhmm(start), 23 * 60 + 59) if start != "00:00" else 6 * 60
        over = until is not None and minute_now >= _hhmm(until)
        stops.append(Stop(
            kind="routine", title=f"{r['name']} routine", icon=icon, minutes=begins, time=_clock(begins),
            sub="All done!" if r["done"] == r["total"] else f"{r['done']} of {r['total']}",
            done=r["done"] == r["total"] or over, routine=r, period=period,
            starts=now.replace(hour=begins // 60, minute=begins % 60, second=0, microsecond=0),
        ))

    events = [e for e in events_between(db, today, today + timedelta(days=1), tz) if is_for(e, member) or is_for_everyone(e)]
    for item in items_for_day(events, today, tz):
        e = item.event
        if item.whole_day:
            stops.append(Stop(kind="event", title=e.title, icon=icon_of(e), minutes=-1, time="All day",
                              href=f"/events/{e.id}"))
            continue
        start, end = e.starts_at.astimezone(tz), e.ends_at.astimezone(tz)
        minutes = item.sort_key[1] if start.date() == today else 0
        stops.append(Stop(kind="event", title=e.title, icon=icon_of(e), minutes=minutes, time=item.label,
                          done=end <= now, now=start <= now < end, starts=start if start > now else None,
                          href=f"/events/{e.id}"))

    # School, from the school's hours on Parents → School (not an event anyone typed in).
    hours = school_hours(db, today, days_off_between(db, today, today)).get(member.id)
    if hours:
        begins, ends = _hhmm(hours[0]), _hhmm(hours[1])
        start = now.replace(hour=begins // 60, minute=begins % 60, second=0, microsecond=0)
        stops.append(Stop(kind="event", title="School", icon="🏫", minutes=begins, time=_clock(begins),
                          sub=f"until {_clock(ends)}", done=minute_now >= ends, now=begins <= minute_now < ends,
                          starts=start if start > now else None, extra={"school": True}))

    for inst in chores_for_day(db, today):
        if inst.member_id != member.id:
            continue
        stops.append(Stop(kind="chore", title=inst.chore.title, icon="🧹", minutes=AFTER_SCHOOL,
                          sub=f"+{inst.stars} ⭐" if household.stars_on and inst.stars else "",
                          done=inst.status in ("done", "approved"), chore=inst))

    stops.sort(key=lambda s: (s.minutes, {"routine": 0, "event": 1, "chore": 2}[s.kind]))

    # Where the pet stands: the routine of right now, else what's happening, else the next thing to do.
    for s in stops:
        if s.kind == "routine" and not s.done and s.routine and s.period == current_period(household, now, db):
            s.now = True
            for other in stops:  # a routine running late outranks school as the thing to do now
                if other.extra.get("school"):
                    other.now = False
    if not any(s.now for s in stops):
        later = [s for s in stops if not s.done and (s.minutes >= minute_now or s.kind == "chore")]
        if later:
            later[0].next = True
    return stops



def next_up(stops: list[Stop], now: datetime) -> dict | None:
    """The next timed thing today, with a countdown."""
    timed = [s for s in stops if s.starts and s.starts > now and not s.done]
    if not timed:
        return None
    s = min(timed, key=lambda s: s.starts)
    return {"stop": s, "in": _from_now(s.starts, now), "at": s.starts.isoformat()}


def pet_says(stops: list[Stop], pet_name: str) -> str:
    left = [s for s in stops if not s.done and s.kind != "event"]
    now_stop = next((s for s in stops if s.now), None)
    if now_stop and now_stop.kind == "routine":
        return f"{now_stop.title} time! I'll wait right here."
    if now_stop:
        return f"Have fun at {now_stop.title}!"
    if not stops:
        return "A free day! Want to play?"
    if not left:
        return "All done! Come play with me!"
    return f"{len(left)} thing{'s' if len(left) != 1 else ''} left. You can do it!"


def week_ahead(db: Session, member: Member, today: date, tz: ZoneInfo, off: dict[date, str], switch: dict | None) -> list[dict]:
    """The next 7 days as small stickers: first things on, no school, handoffs."""
    days = []
    agenda = {d["date"]: d["items"] for d in agenda_for(db, member, today + timedelta(days=1), WEEK_AHEAD, tz)}
    for i in range(1, WEEK_AHEAD + 1):
        d = today + timedelta(days=i)
        items = agenda.get(d, [])
        flags = []
        if d in off:
            flags.append({"kind": "off", "text": "No school"})
        if switch and switch["day"] == d:
            flags.append({"kind": "switch", "text": switch["text"]})
        days.append({
            "date": d, "name": "Tomorrow" if i == 1 else d.strftime("%a"),
            "things": [{"icon": icon_of(it.event), "title": it.event.title, "time": it.label} for it in items[:2]],
            "more": max(0, len(items) - 2), "flags": flags,
        })
    return days
