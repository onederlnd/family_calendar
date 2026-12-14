"""The wall's Today board: a family column on the left (Right Now, Up Next, Later Today: see
family_panels) and one card per person on the right: the routine that's on now, their chores as a
tap-to-check list, their events, then the other routines folded to a line each.
Under a kid's name: which home they're at (two-home schedules) and "No school today/tomorrow". With stars on,
each kid's card also has their pet, today's stars and a streak. With nothing on today, a card
peeks at the person's next event this week."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app import pet_shop as shop
from app import stars as st
from app.agenda import events_between, fmt_time, is_for, is_for_everyone, items_for_day
from app.birthdays import is_birthday
from app.chores import chores_for_day
from app.homes import lines_for
from app.models import APPROVED, BEDTIME, DONE, MORNING, Event, Household, Member
from app.routines import BUILT_IN_ICONS, PERIOD_NAMES, current_period, routine_by_key, routines_for
from app.school import card_line, days_off_between

PEEK_DAYS = 7  # how far ahead "Nothing planned" looks for the next thing


def today_board(db: Session, household: Household, members: list[Member], now: datetime) -> dict:
    tz = now.tzinfo
    today = now.date()
    events = events_between(db, today, today + timedelta(days=1), tz)
    chores = chores_for_day(db, today)
    period = current_period(household, now, db)
    morning = routines_for(db, MORNING, today, members)
    bedtime = routines_for(db, BEDTIME, today, members)
    # A routine the family added shows as its own section while it's on.
    extra = routines_for(db, period, today, members) if period and period not in BUILT_IN_ICONS else {}
    ahead = events_between(db, today + timedelta(days=1), today + timedelta(days=PEEK_DAYS + 1), tz)
    ahead_days = [(today + timedelta(days=n), items_for_day(ahead, today + timedelta(days=n), tz))
                  for n in range(1, PEEK_DAYS + 1)]
    game = household.stars_on
    kids = [m for m in members if not m.is_parent]
    totals = st.totals(db) if game else {}
    today_stars = st.earned_today(db, now) if game else {}
    homes = lines_for(db, members, now)
    off = days_off_between(db, today, today + timedelta(days=1))

    cards = []
    for m in members:
        if not m.show_today:
            continue
        mine = [c for c in chores if c.member_id == m.id and c.day <= today]
        done = sum(1 for c in mine if c.status in (DONE, APPROVED))
        card = {
            "member": m,
            "items": items_for_day([e for e in events if is_for(e, m)], today, tz),
            "chores": mine,
            "chores_done": done,
            "chores_left": len(mine) - done,
            "birthday": is_birthday(m, today),
            "game": game and not m.is_parent,
            "home": homes.get(m.id),  # "At Mom's · Dad picks up Fri 5 PM"
            "school": card_line(m.id, today, off),  # "No school today"
        }
        day_routine, night_routine = morning.get(m.id), bedtime.get(m.id)
        card["day"] = _section(0, 0, day_routine)  # routines only; chores have their own list
        card["night"] = _section(0, 0, night_routine)
        card["extra"] = _section(0, 0, extra.get(m.id))
        # Between routines none is open: the sections fold to one line each.
        card["open"] = {MORNING: "day", BEDTIME: "night"}.get(period, "extra" if extra.get(m.id) else None)
        # The ring by a kid's name: the routine that's on now plus today's chores, done of total.
        open_sec = card.get(card["open"]) if card["open"] else None
        ring_total = len(mine) + (open_sec["total"] if open_sec else 0)
        ring_done = done + (open_sec["done"] if open_sec else 0)
        card["ring"] = ({"done": ring_done, "total": ring_total, "pct": round(100 * ring_done / ring_total)}
                        if ring_total and not m.is_parent else None)
        card["next_step"] = _next_step(open_sec, mine)
        if not card["items"]:
            card["next"] = _next_up(m, ahead_days, today)
        if card["game"]:
            card["pet"] = st.pet_status(m, totals.get(m.id, 0))
            card["gift"] = shop.gift_waiting(db, household, m, card["pet"]["level"], now)
            card["stars_today"] = today_stars.get(m.id, 0)
            card["streak"] = st.best_streak(st.streaks(db, m, today))
        cards.append(card)
    ctx = FamilyDay(db=db, household=household, members=members, now=now, period=period,
                    today_events=events, ahead_events=ahead, cards=cards)
    return {
        "period": period,
        "today": today,
        "cards": cards,
        "panels": family_panels(ctx),
        "family": items_for_day([e for e in events if is_for_everyone(e)], today, tz),
        "open_jobs": sum(1 for c in chores if c.member_id is None and c.status not in (DONE, APPROVED)),
        "jar": st.jar(db, household, kids) if game and kids else None,
    }


def _section(chores_total: int, chores_done: int, routine: dict | None) -> dict:
    """One of a card's two sections: how many things to tap, and how many are done."""
    total = chores_total + (routine["total"] if routine else 0)
    done = chores_done + (routine["done"] if routine else 0)
    return {"routine": routine, "total": total, "done": done, "finished": total > 0 and done == total}


def _next_step(open_sec: dict | None, chores: list) -> str | None:
    """What a small tile says is next: the first step of the routine that's on, else the first chore."""
    routine = open_sec["routine"] if open_sec else None
    for step, done in (routine["steps"] if routine else []):
        if not done:
            return step.title
    for inst in chores:
        if inst.status == "todo":
            return inst.chore.title
    return "All done!" if (routine and routine["steps"]) or chores else None


def _next_up(member: Member, ahead_days: list, today) -> dict | None:
    """The first thing on someone's calendar in the coming week, for an empty day."""
    for day, items in ahead_days:
        mine = [i for i in items if is_for(i.event, member)]
        if mine:
            when = "Tomorrow" if day == today + timedelta(days=1) else day.strftime("%A")
            return {"when": when, "item": mine[0]}
    return None


# ---------- The family column ----------
# Each panel is a function that gets the day (FamilyDay) and the panels above it, and returns a
# dict for its template, today_panels/<kind>.html, or None to stay hidden. To add one (a meal plan, say), write the
# function, add it to FAMILY_PANELS in the order it should show, and add its template.


@dataclass
class FamilyDay:
    db: Session
    household: Household
    members: list[Member]
    now: datetime
    period: str | None
    today_events: list[Event]
    ahead_events: list[Event]
    cards: list[dict]


def _clock(dt) -> str:
    return fmt_time(dt)


def _hhmm_clock(hhmm: str) -> str:
    h, m = map(int, hhmm.split(":"))
    return fmt_time(datetime(2000, 1, 1, h % 24, m))


def who_for(event: Event, members: list[Member]) -> list[Member]:
    """The people an event is for; an empty list means everyone."""
    return [m for m in members if is_for(event, m)] if not is_for_everyone(event) else []


def countdown(start: datetime, now: datetime) -> str:
    """"in 25 min", "in 2 hr 10 min", "Tomorrow 8 AM", "Wed 8 AM"."""
    mins = int((start - now).total_seconds() // 60)
    if start.date() == now.date():
        if mins < 1:
            return "now"
        if mins < 60:
            return f"in {mins} min"
        h, m = divmod(mins, 60)
        return f"in {h} hr" + (f" {m} min" if m else "")
    if start.date() == now.date() + timedelta(days=1):
        return f"Tomorrow {_clock(start)}"
    return f"{start.strftime('%a')} {_clock(start)}"


def _timed(events: list[Event], tz) -> list[tuple[datetime, Event]]:
    return sorted(((e.starts_at.astimezone(tz), e) for e in events if not e.all_day and e.starts_at),
                  key=lambda pair: pair[0])


def right_now(day: FamilyDay, above: list[dict]) -> dict | None:
    """The routine that's on (with each kid's count), else an event under way, else free time."""
    tz = day.now.tzinfo
    if day.period:
        routine = routine_by_key(day.db, day.period)
        name = PERIOD_NAMES.get(day.period) or (routine.name if routine else "Routine")
        icon = BUILT_IN_ICONS.get(day.period) or (routine.icon if routine and routine.icon else "✅")
        until = (day.household.morning_until if day.period == MORNING
                 else routine.until_time if routine else None)
        key = {MORNING: "day", BEDTIME: "night"}.get(day.period, "extra")
        kids = []
        for c in day.cards:
            sec = c.get(key)
            if sec and sec["total"]:
                kids.append({"member": c["member"], "done": sec["done"], "total": sec["total"],
                             "finished": sec["finished"]})
        return {"kind": "now", "icon": icon, "title": f"{name} Routine",
                "until": _hhmm_clock(until) if until and until < "24:00" else None, "kids": kids}
    for start, e in _timed(day.today_events, tz):
        end = e.ends_at.astimezone(tz) if e.ends_at else start + timedelta(hours=1)
        if start <= day.now < end:
            return {"kind": "now", "icon": "", "title": e.title, "event": e, "until": _clock(end),
                    "who": who_for(e, day.members), "kids": []}
    later = None
    if day.household.bedtime_from > day.now.strftime("%H:%M") and day.household.bedtime_from < "24:00":
        later = f"Bedtime starts at {_hhmm_clock(day.household.bedtime_from)}"
    return {"kind": "now", "icon": "", "title": "Free Time", "note": later, "kids": []}


def weather(day: FamilyDay, above: list[dict]) -> dict | None:
    """Official warnings and heads-ups ("Wear a Coat!"). The wall's weather script fills it in
    from /api/weather, so the page never waits on the weather services; it stays hidden while
    there's nothing to say."""
    if day.household.weather_lat is None or day.household.weather_lon is None:
        return None
    return {"kind": "weather"}


def up_next(day: FamilyDay, above: list[dict]) -> dict | None:
    """The next timed event from now, in the coming week, with a countdown and who it's for."""
    tz = day.now.tzinfo
    for start, e in _timed(day.today_events + day.ahead_events, tz):
        if start > day.now:
            return {"kind": "next", "event": e, "start": start, "when": countdown(start, day.now),
                    "time": _clock(start), "who": who_for(e, day.members)}
    return None


def later_today(day: FamilyDay, above: list[dict]) -> dict:
    """The rest of today for everyone: all-day things, then what starts later (but not what Up
    Next already shows), then the lists."""
    tz = day.now.tzinfo
    skip = next((p["event"] for p in above if p["kind"] == "next"), None)
    rows = []
    for e in day.today_events:
        if e.all_day:
            rows.append({"time": "All Day", "event": e, "who": who_for(e, day.members)})
    for start, e in _timed(day.today_events, tz):
        if start > day.now and e is not skip and start.date() == day.now.date():
            rows.append({"time": _clock(start), "event": e, "who": who_for(e, day.members)})
    jobs = sum(1 for c in chores_for_day(day.db, day.now.date()) if c.member_id is None and c.status not in (DONE, APPROVED))
    return {"kind": "later", "rows": rows, "open_jobs": jobs}


def family_panels(day: FamilyDay) -> list[dict]:
    panels: list[dict] = []
    for make in FAMILY_PANELS:
        panel = make(day, panels)
        if panel:
            panels.append(panel)
    return panels


FAMILY_PANELS = [right_now, weather, up_next, later_today]
