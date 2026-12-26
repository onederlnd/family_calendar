"""School days off, read from each school's iCal (.ics) link.

A day is "no school" when an event on it has words like "No school", "Winter break" or
"Teacher work day" (NO_SCHOOL_WORDS). Weekends never count. The days are kept in the
database, so the wall never waits on the school's server and keeps working when it's down.
Repeating events (RRULE) are read only at their first date.
"""

import asyncio
import logging
import re
import threading
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx2
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Member, SchoolCalendar, SchoolDayOff
from app.services import bump_version, get_household
from app.timeutil import utcnow

log = logging.getLogger(__name__)

# Words in an event's name that mean the kids are off. Matched as whole words, any case.
# These say so plainly, whatever else the name says.
CLOSED_WORDS = [
    "no school", "no classes", "school closed", "schools closed", "closed", "closure",
    "teacher work day", "teacher workday", "teacher work days", "professional development",
    "pd day", "in-service", "inservice", "staff development", "snow day",
]
# These usually mean a day off, but not when the name is about something happening that day
# ("Holiday concert", "Thanksgiving feast", "Winter break begins after school").
OFF_WORDS = [
    "holiday", "holidays", "break", "recess", "conference", "conferences",
    # Holidays schools close for, whose names don't say "holiday"
    "labor day", "martin luther king", "memorial day", "presidents day", "president's day",
    "presidents' day", "thanksgiving", "good friday", "veterans day", "juneteenth", "independence day",
    "new year's day", "christmas", "mlk", "columbus day", "indigenous peoples", "indigenous peoples'",
]
# Things that happen at school, so a name with one of these isn't a day off unless it also
# says so plainly (CLOSED_WORDS).
EVENT_WORDS = [
    "concert", "party", "parties", "program", "programs", "assembly", "performance", "show",
    "sing", "sing-along", "singalong", "choir", "band", "recital", "play", "musical",
    "celebration", "feast", "lunch", "luncheon", "breakfast", "dinner", "potluck", "social",
    "parade", "dance", "fair", "festival", "carnival", "market", "bazaar", "shop", "store",
    "sale", "fundraiser", "drive", "spirit", "dress", "sweater", "pajama", "pajamas", "pj",
    "movie", "bingo", "game", "games", "tournament", "contest", "meeting", "rehearsal",
    "auditions", "club", "practice", "workshop", "field trip", "night", "evening", "begins after school",
    "starts after school", "after school",
]
# School days that a calendar marks, never days off, whatever else their names say.
SCHOOL_DAY_WORDS = ["first day of school", "last day of school", "half day", "early release",
                    "early dismissal", "minimum day", "noon dismissal"]
NO_SCHOOL_WORDS = CLOSED_WORDS + OFF_WORDS  # every word that can mean a day off


def _words(words: list[str]) -> re.Pattern:
    return re.compile(r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b", re.IGNORECASE)


_CLOSED, _OFF, _EVENT, _SCHOOL_DAY = (_words(w) for w in (CLOSED_WORDS, OFF_WORDS, EVENT_WORDS, SCHOOL_DAY_WORDS))

KEEP_BEFORE_DAYS = 7  # days off kept from the past week
KEEP_AHEAD_DAYS = 400  # and up to about a school year ahead
MAX_DAYS_PER_EVENT = 60  # a longer "event" is probably "school year", not a break
REFRESH_SECONDS = 6 * 3600  # read every calendar four times a day
FETCH_TIMEOUT = 15
MAX_BYTES = 5_000_000


def means_no_school(summary: str) -> bool:
    """Whether an event's name means the kids are off that day (a parent can still untick a
    day the school calendar got wrong, on the School page)."""
    summary = summary or ""
    if _SCHOOL_DAY.search(summary):
        return False
    if _CLOSED.search(summary):
        return True
    return bool(_OFF.search(summary)) and not _EVENT.search(summary)


# ---------- Reading .ics ----------


def _unfold(text: str) -> list[str]:
    """iCal wraps long lines with a leading space on the next one."""
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)
    return lines


def _unescape(value: str) -> str:
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), value).strip()


def _when(params: str, value: str, tz: ZoneInfo) -> tuple[date, bool]:
    """(local date, is_all_day) for a DTSTART/DTEND value."""
    value = value.strip()
    if "VALUE=DATE" in params.upper() and "VALUE=DATE-TIME" not in params.upper() or len(value) == 8:
        return datetime.strptime(value[:8], "%Y%m%d").date(), True
    stamp = datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        return stamp.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz).date(), False
    m = re.search(r"TZID=([^;:]+)", params)
    if m:
        try:
            return stamp.replace(tzinfo=ZoneInfo(m.group(1).strip('"'))).astimezone(tz).date(), False
        except (KeyError, ValueError):
            pass
    return stamp.date(), False  # floating time: already local


def _end_is_midnight(value: str) -> bool:
    return len(value.strip()) >= 15 and value.strip()[9:15] == "000000"


def parse_ics(text: str, tz: ZoneInfo) -> list[tuple[date, str]]:
    """Every (day, summary) an event covers. All-day events end the day before DTEND;
    a timed one covers its start date through its end date."""
    out: list[tuple[date, str]] = []
    event: dict | None = None
    for line in _unfold(text):
        name, _, value = line.partition(":")
        key, _, params = name.partition(";")
        key = key.upper()
        if key == "BEGIN" and value.strip().upper() == "VEVENT":
            event = {}
        elif key == "END" and value.strip().upper() == "VEVENT" and event is not None:
            out.extend(_days_of(event, tz))
            event = None
        elif event is not None and key in ("SUMMARY", "DTSTART", "DTEND"):
            event[key] = (params, value)
    return out


def _days_of(event: dict, tz: ZoneInfo) -> list[tuple[date, str]]:
    if "DTSTART" not in event:
        return []
    summary = _unescape(event.get("SUMMARY", ("", ""))[1])
    try:
        first, all_day = _when(*event["DTSTART"], tz)
        if "DTEND" in event:
            last, _ = _when(*event["DTEND"], tz)
            if all_day or _end_is_midnight(event["DTEND"][1]):
                last -= timedelta(days=1)  # the end is exclusive
        else:
            last = first
    except ValueError:
        return []
    last = max(first, last)
    if (last - first).days >= MAX_DAYS_PER_EVENT:
        return []
    return [(first + timedelta(days=n), summary) for n in range((last - first).days + 1)]


def days_off(text: str, tz: ZoneInfo) -> dict[date, str]:
    """{weekday: why} for the days a calendar says there's no school."""
    out: dict[date, str] = {}
    for day, summary in parse_ics(text, tz):
        if day.weekday() < 5 and means_no_school(summary):
            out.setdefault(day, summary[:120])
    return out


# ---------- Loading and keeping ----------


def fetch(http: httpx2.Client, url: str) -> str:
    url = url.strip()
    if url.lower().startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    # Read it in pieces and stop past MAX_BYTES, so a huge (or endless) file can't fill memory.
    with http.stream("GET", url, timeout=FETCH_TIMEOUT, follow_redirects=True) as resp:
        resp.raise_for_status()
        if int(resp.headers.get("content-length") or 0) > MAX_BYTES:
            raise ValueError("calendar too big")
        body = bytearray()
        for chunk in resp.iter_bytes():
            body += chunk
            if len(body) > MAX_BYTES:
                raise ValueError("calendar too big")
        text = bytes(body).decode(resp.encoding or "utf-8", errors="replace")
    if "BEGIN:VCALENDAR" not in text.upper():
        raise ValueError("not an iCal calendar")
    return text


def refresh(db: Session, http: httpx2.Client, cal: SchoolCalendar, tz: ZoneInfo, today: date) -> bool:
    """Read one calendar again and keep its days off. On failure keep the old days and
    mark it, so the portal can say so. Caller commits. Returns whether it loaded."""
    try:
        found = days_off(fetch(http, cal.url), tz)
    except (httpx2.HTTPError, ValueError, UnicodeDecodeError) as e:
        log.info("School calendar %s didn't load: %s", cal.id, e)
        cal.failed = True
        return False
    lo, hi = today - timedelta(days=KEEP_BEFORE_DAYS), today + timedelta(days=KEEP_AHEAD_DAYS)
    keep = {d: why for d, why in found.items() if lo <= d <= hi}
    if {(o.day, o.reason) for o in cal.days_off} != set(keep.items()):
        cal.days_off = [SchoolDayOff(day=d, reason=why) for d, why in sorted(keep.items())]
        bump_version(db)  # the wall shows the change
    cal.fetched_at = utcnow()
    cal.failed = False
    return True


def refresh_all(db: Session, http: httpx2.Client) -> None:
    household = get_household(db)
    if household is None:
        return
    tz = ZoneInfo(household.timezone)
    today = datetime.now(tz).date()
    for cal in db.scalars(select(SchoolCalendar)):
        if cal.url:
            refresh(db, http, cal, tz, today)
    db.commit()


SUMMER = "Summer break"


def days_off_between(db: Session, first: date, last: date) -> dict[int, dict[date, str]]:
    """{member_id: {day: why}} for kids with no school on weekdays from first to last: days
    the school's calendar marks, days a parent picked by hand, and (when the school year is set)
    weekdays before its first day or after its last."""
    out: dict[int, dict[date, str]] = {}
    for cal in db.scalars(select(SchoolCalendar)):
        ids = [m.id for m in cal.members]
        skipped = {s.day for s in cal.skipped}  # a parent said there's school after all
        for o in cal.days_off:
            if first <= o.day <= last and o.day not in skipped:
                for mid in ids:
                    out.setdefault(mid, {}).setdefault(o.day, o.reason)
        for p in cal.picked_off:
            if first <= p.day <= last:
                for mid in ([p.member_id] if p.member_id else ids):
                    out.setdefault(mid, {}).setdefault(p.day, p.reason or "Day off")
        if cal.first_day or cal.last_day:
            d = first
            while d <= last:
                if d.weekday() < 5 and ((cal.first_day and d < cal.first_day) or (cal.last_day and d > cal.last_day)):
                    for mid in ids:
                        out.setdefault(mid, {}).setdefault(d, SUMMER)
                d += timedelta(days=1)
    return out


def school_kids(db: Session) -> set[int]:
    """Everyone on a school calendar."""
    return {m.id for cal in db.scalars(select(SchoolCalendar)) for m in cal.members}


def is_school_day(day: date, member: Member, off: dict[int, dict[date, str]]) -> bool:
    return day.weekday() < 5 and day not in off.get(member.id, {})


def school_hours(db: Session, day: date, off: dict[int, dict[date, str]]) -> dict[int, tuple[str, str]]:
    """{member_id: ("08:10", "15:00")} for kids with school on this day at a school whose hours
    are set."""
    out = {}
    if day.weekday() >= 5:
        return out
    for cal in db.scalars(select(SchoolCalendar)):
        if cal.day_from and cal.day_until:
            for m in cal.members:
                if m.active and day not in off.get(m.id, {}):
                    out.setdefault(m.id, (cal.day_from, cal.day_until))
    return out


def school_notes(db: Session, first: date, last: date, members: list[Member] | None = None) -> dict[date, list[dict]]:
    """The school notes for each weekday from first to last, a school at a time:
    {"kind": "school", "text": "School 8:10 to 3:00", "members": [...], "cal": cal} on a school
    day, {"kind": "off", "text": "No School! Snow day 🎉", ...} on a weekday off. Weekends and
    summer get none. `members` limits it to those people."""
    wanted = {m.id for m in members} if members is not None else None
    off = days_off_between(db, first, last)
    out: dict[date, list[dict]] = {}
    cals = list(db.scalars(select(SchoolCalendar).order_by(SchoolCalendar.id)))
    d = first
    while d <= last:
        if d.weekday() < 5:
            for cal in cals:
                kids = [m for m in cal.members if m.active and (wanted is None or m.id in wanted)]
                if not kids:
                    continue
                at = [m for m in kids if d not in off.get(m.id, {})]
                if at:
                    hours = (cal.day_from, cal.day_until) if cal.day_from and cal.day_until else None
                    out.setdefault(d, []).append({
                        "kind": "school", "cal": cal, "members": at, "hours": hours,
                        "text": "School " + hours_text(hours) if hours else "School",
                        "short": hours_text(hours).replace(" to ", "–") if hours else "School",  # the 🏫 says school
                    })
                reasons: dict[str, list[Member]] = {}
                for m in kids:
                    why = off.get(m.id, {}).get(d)
                    if why is not None and why != SUMMER:
                        reasons.setdefault(why, []).append(m)
                for why, who in reasons.items():
                    out.setdefault(d, []).append({"kind": "off", "cal": cal, "members": who, "hours": None,
                                                  "why": why, "text": off_pill(why),
                                                  "short": _short_off(why)})
        d += timedelta(days=1)
    return out


def hours_text(hours: tuple[str, str]) -> str:
    """("08:10", "15:00") -> "8:10 to 3:00" (school hours need no AM and PM)."""
    def clock(hhmm: str) -> str:
        h, m = map(int, hhmm.split(":"))
        return f"{(h % 12) or 12}:{m:02d}"
    return f"{clock(hours[0])} to {clock(hours[1])}"


def _short_off(why: str) -> str:
    """The Week's small note for a day off: "No School · Snow day" (the line cuts off what won't fit)."""
    why = (why or "").strip()
    if not why or any(w in why.lower() for w in ("no school", "day off")):
        return "No School"
    return f"No School · {why}"


def off_pill(reason: str | None) -> str:
    """The cheerful note on a kid's tile on a day off: "No School! Snow day 🎉"."""
    why = (reason or "").strip()
    if why == SUMMER:
        return "No School! Summer break 🎉"
    if not why or len(why) > 22 or any(w in why.lower() for w in ("no school", "day off")):
        return "No School! 🎉"
    return f"No School! {why} 🎉"


def card_line(member_id: int, today: date, off: dict[int, dict[date, str]],
              hours: dict[int, tuple[str, str]] | None = None) -> str | None:
    """"No school today" / "No school tomorrow" (or, with hours, "School 8:10 AM – 3 PM") for a
    kid's Today card."""
    mine = off.get(member_id, {})
    if today in mine:
        return f"{SUMMER} 🎉" if mine[today] == SUMMER else "No School Today 🎉"
    if hours and member_id in hours:
        return "School " + hours_text(hours[member_id])
    if today + timedelta(days=1) in mine and not (today.weekday() >= 5 and mine[today + timedelta(days=1)] == SUMMER):
        return "No school tomorrow"
    return None


class SchoolRunner:
    """Reads every school calendar a few times a day, in the background."""

    def __init__(self, session_factory, http: httpx2.Client):
        self.session_factory = session_factory
        self.http = http
        self._lock = threading.Lock()
        self._task: asyncio.Task | None = None

    def refresh_now(self) -> None:
        with self._lock, self.session_factory() as db:
            refresh_all(db, self.http)

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        await asyncio.sleep(30)  # let the app finish starting
        while True:
            try:
                await asyncio.to_thread(self.refresh_now)
            except Exception:  # never let one bad read stop the next ones
                log.exception("School calendars failed to refresh")
            await asyncio.sleep(REFRESH_SECONDS)
