"""Two-home schedules (shared custody): which home a kid is at, and when they switch.

Every pattern is answered one day at a time: `_home_from(plan, day)` is the home a kid is
at from the handoff on `day` until the handoff the next day. A switch happens at the
handoff time on a day whose answer differs from the day before.

- Week on, week off: the first home for 7 days from the start date, then the second.
- 2-2-3: over 14 days from the start date, 2 days first home, 2 second, 3 first, then
  2 second, 2 first, 3 second (so each home gets every other weekend).
- Every other weekend: the second home from Friday's handoff to Sunday's, on the weekend
  of the start date and every other one after it; the first home the rest of the time.
- Custom dates: the second home from the handoff on a range's first date to the handoff on
  its last date; the first home otherwise.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select

from app.models import ALT_WEEKENDS, CUSTOM_DATES, TWO_TWO_THREE, WEEK_ON_OFF, HomePlan

LOOK_AHEAD_DAYS = 400  # how far ahead to look for the next switch
_223 = (1, 1, 2, 2, 1, 1, 1, 2, 2, 1, 1, 2, 2, 2)
_RANGE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})\s*(?:to|-|–|—)?\s*(\d{4}-\d{2}-\d{2})?\s*$")


class RangeError(ValueError):
    """A custom date range a parent typed that doesn't read."""


def parse_ranges(text: str) -> list[tuple[date, date]]:
    """Lines like "2026-12-20 to 2026-12-27" (or one date, for a single night) -> [(first, last)]."""
    out = []
    for n, line in enumerate((text or "").splitlines(), start=1):
        if not line.strip():
            continue
        m = _RANGE.match(line)
        try:
            first = date.fromisoformat(m.group(1)) if m else None
            last = date.fromisoformat(m.group(2)) if m and m.group(2) else (first + timedelta(days=1) if first else None)
        except ValueError:
            first = None
        if first is None or last is None:
            raise RangeError(f"Line {n} should look like 2026-12-20 to 2026-12-27.")
        if last <= first:
            raise RangeError(f"Line {n}: the last date has to come after the first.")
        out.append((first, last))
    return out


def _home_from(plan: HomePlan, day: date, ranges: list[tuple[date, date]]) -> int:
    """1 or 2: the home from the handoff on `day` until the handoff the next day."""
    days = (day - plan.start).days
    if plan.pattern == WEEK_ON_OFF:
        return 1 if (days // 7) % 2 == 0 else 2
    if plan.pattern == TWO_TWO_THREE:
        return _223[days % 14]
    if plan.pattern == ALT_WEEKENDS:
        friday = plan.start + timedelta(days=(4 - plan.start.weekday()) % 7)  # the start date's weekend
        if plan.start.weekday() in (5, 6):  # started on the Saturday or Sunday itself
            friday -= timedelta(days=7)
        return 2 if (day - friday).days % 14 in (0, 1) else 1
    if plan.pattern == CUSTOM_DATES:
        return 2 if any(first <= day < last for first, last in ranges) else 1
    return 1


@dataclass
class Whereabouts:
    home: str  # where they are now ("Dad's")
    next_home: str | None  # where they go next
    switch_at: datetime | None  # when (None: no switch coming up)

    def line(self, now: datetime) -> str:
        """For the wall: "At Mom's · Dad picks up Fri 5 PM". When the next home isn't named
        for a person ("Lake house"), "At Mom's · switches Fri 5 PM"."""
        if self.switch_at is None:
            return f"At {self.home}"
        who = picker(self.next_home)
        return f"At {self.home} · {self.handoff(now)}"

    def handoff(self, now: datetime) -> str | None:
        """"Dad picks up at 5", "switches Fri 5 PM"; None with no switch coming up."""
        if self.switch_at is None:
            return None
        who = picker(self.next_home)
        return f"{who + ' picks up' if who else 'switches'} {when(self.switch_at, now)}"


def picker(home: str | None) -> str | None:
    """Who picks a kid up for a home: "Dad's" -> "Dad". None if the name isn't someone's."""
    for ending in ("'s", "’s"):
        if home and home.endswith(ending) and len(home) > len(ending):
            return home[: -len(ending)]
    return None


def where(plan: HomePlan, now: datetime) -> Whereabouts | None:
    """Which home a kid is at `now` (local time) and when the next handoff is."""
    if plan is None or not plan.enabled or plan.start is None:
        return None
    try:
        ranges = parse_ranges(plan.custom) if plan.pattern == CUSTOM_DATES else []
    except RangeError:
        ranges = []
    names = {1: plan.home1 or "Home 1", 2: plan.home2 or "Home 2"}
    h, m = (int(x) for x in (plan.handoff or "17:00").split(":"))
    handoff = time(h, m)
    today = now.date()
    current = _home_from(plan, today if now.time() >= handoff else today - timedelta(days=1), ranges)
    # The next day whose answer differs from the day before, at its handoff, after now.
    for n in range(0, LOOK_AHEAD_DAYS):
        day = today + timedelta(days=n)
        at = datetime.combine(day, handoff, tzinfo=now.tzinfo)
        if at <= now:
            continue
        if _home_from(plan, day, ranges) != _home_from(plan, day - timedelta(days=1), ranges):
            return Whereabouts(names[current], names[3 - current], at)
    return Whereabouts(names[current], None, None)


def _clock(t: datetime) -> str:
    """5 PM, 5:30 PM."""
    return f"{(t.hour % 12) or 12}{':%02d' % t.minute if t.minute else ''} {'AM' if t.hour < 12 else 'PM'}"


def when(at: datetime, now: datetime) -> str:
    """Short enough for one line on a card: "at 5" (today, afternoon or evening), "at 8 AM",
    "tomorrow 5 PM", "Fri 5 PM", "Dec 27"."""
    days = (at.date() - now.date()).days
    if days == 0:
        return f"at {_clock(at).removesuffix(' PM')}"
    if days == 1:
        return f"tomorrow {_clock(at)}"
    if days < 7:
        return f"{at.strftime('%a')} {_clock(at)}"
    return f"{at.strftime('%b')} {at.day}"


def lines_for(db, members, now: datetime) -> dict[int, str]:
    """{member_id: "At Mom's · Dad picks up Fri 5 PM"} for everyone with a two-home schedule on."""
    plans = {p.member_id: p for p in db.scalars(select(HomePlan).where(HomePlan.enabled.is_(True)))}
    out = {}
    for m in members:
        w = where(plans.get(m.id), now)
        if w:
            out[m.id] = w.line(now)
    return out


def tile_lines_for(db, members, now: datetime) -> dict[int, tuple[str, str | None]]:
    """{member_id: ("At Mom's", "Dad picks up at 5")} for the Today tiles: where they are, and
    the handoff only when it's today."""
    plans = {p.member_id: p for p in db.scalars(select(HomePlan).where(HomePlan.enabled.is_(True)))}
    out = {}
    for m in members:
        w = where(plans.get(m.id), now)
        if w:
            today = w.switch_at is not None and w.switch_at.date() == now.date()
            out[m.id] = (f"At {w.home}", w.handoff(now) if today else None)
    return out

