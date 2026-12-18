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
from app.homes import tile_lines_for
from app.kid_day import icon_of
from app.models import APPROVED, BEDTIME, DONE, MORNING, Event, Household, Member
from app.routines import BUILT_IN_ICONS, PERIOD_NAMES, current_period, routine_by_key, routines_for
from app.school import card_line, days_off_between, off_pill, school_hours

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
    homes = tile_lines_for(db, members, now)
    off = days_off_between(db, today, today + timedelta(days=1))
    hours = school_hours(db, today, off)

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
            "home": homes.get(m.id, (None, None))[0],  # "At Mom's"
            "handoff": homes.get(m.id, (None, None))[1],  # "Dad picks up at 5", on handoff days
            "school": card_line(m.id, today, off),  # "No School Today 🎉"
            "school_line": card_line(m.id, today, off, hours),  # or "School 8:10 to 3:00"
            "school_hours": hours.get(m.id),
            "school_off": off_pill(off.get(m.id, {}).get(today)) if today.weekday() < 5 and today in off.get(m.id, {}) else None,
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
        # The tile's highlights: what's still ahead today, else the next thing coming up.
        card["coming"] = [i for i in card["items"] if i.whole_day or i.event.ends_at.astimezone(tz) > now]
        if not card["coming"]:
            card["next"] = _next_up(m, ahead_days, today)
        card["todo"] = [c.chore.title for c in mine if c.status not in (DONE, APPROVED)]
        card["next_up"] = _next_up_box(card, open_sec, now)
        card["day_line"] = _day_line(db, card, household, now)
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


# ---------- A person tile's "Next Up" box and mini day line ----------
DAY_FROM, DAY_TO = 7 * 60, 21 * 60  # the day line runs 7 AM to 9 PM


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _spot(minutes: int) -> float:
    """Where a time of day sits on the day line, 0-100."""
    return round(max(0, min(100, 100 * (minutes - DAY_FROM) / (DAY_TO - DAY_FROM))), 1)


def _next_up_box(card: dict, open_sec: dict | None, now: datetime) -> dict:
    """The big line on a tile: the next step of the routine that's on, else their next event
    today, else a chore still to do, else their next event this week, else all done. {"icon", "title", "sub"}."""
    routine = open_sec["routine"] if open_sec else None
    if routine and not open_sec["finished"]:
        step = next(s for s, done in routine["steps"] if not done)
        name = routine.get("name") or "Routine"
        return {"kind": "step", "icon": step.icon or routine.get("icon") or "", "title": step.title,
                "sub": f"{name} · {open_sec['done']} of {open_sec['total']} done"}
    timed = [i for i in card["coming"] if not i.whole_day]
    hours = card.get("school_hours")
    if hours and now.strftime("%H:%M") < hours[0]:
        h, mi = map(int, hours[0].split(":"))
        bell = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if not timed or timed[0].event.starts_at.astimezone(now.tzinfo) >= bell:
            return {"kind": "event", "icon": "🏫", "title": "School", "sub": f"Starts {fmt_time(bell)} · {countdown(bell, now)}"}
    if timed:
        item = timed[0]
        start = item.event.starts_at.astimezone(now.tzinfo)
        sub = "Now" if start <= now else f"{item.label} · {countdown(start, now)}"
        return {"kind": "event", "icon": icon_of(item.event), "title": item.event.title, "sub": sub}
    if card["todo"]:
        left = len(card["todo"])
        return {"kind": "chore", "icon": "🧹", "title": card["todo"][0], "sub": f"Chores · {left} left"}
    if card.get("next"):
        item = card["next"]["item"]
        when = card["next"]["when"] + ("" if item.whole_day else f" {item.label}")
        return {"kind": "event", "icon": icon_of(item.event), "title": item.event.title, "sub": when}
    return {"kind": "done", "icon": "✓", "title": "All done", "sub": ""}


def _day_line(db: Session, card: dict, household: Household, now: datetime) -> dict:
    """A thin line of their day, 7 AM to 9 PM: how far along it is, and a mark for each routine
    and timed event. {"now": 0-100, "marks": [{"at", "icon", "label", "past"}]}."""
    here = now.hour * 60 + now.minute
    marks = []
    if card["day"]["total"]:
        marks.append((_minutes(household.morning_from), "☀️", "Morning routine"))
    if card["extra"]["total"] and card["extra"]["routine"]:
        r = card["extra"]["routine"]
        custom = routine_by_key(db, r.get("period", ""))
        if custom:
            marks.append((_minutes(custom.from_time), r.get("icon") or "✅", r.get("name") or "Routine"))
    if card["night"]["total"]:
        marks.append((_minutes(household.bedtime_from), "🌙", "Bedtime routine"))
    for item in card["items"]:
        if not item.whole_day:
            start = item.event.starts_at.astimezone(now.tzinfo)
            if start.date() == now.date():
                marks.append((start.hour * 60 + start.minute, icon_of(item.event),
                              f"{item.label} {item.event.title}"))
    bands = []
    if card.get("school_hours"):
        start, end = (_minutes(t) for t in card["school_hours"])
        bands.append({"from": _spot(start), "to": _spot(end), "label": "School"})
        marks.append(((start + end) // 2, "🏫", "School"))
    marks.sort(key=lambda m: m[0])
    return {"now": _spot(here), "bands": bands,
            "marks": [{"at": _spot(t), "icon": icon, "label": label, "past": t < here} for t, icon, label in marks]}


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
    """A short path down the top of the column: what's on now (the routine, an event under way,
    or free time), then the next two things on anyone's calendar, the first counting down."""
    tz = day.now.tzinfo
    now_step = _now_step(day)
    steps = []
    for start, e in _timed(day.today_events + day.ahead_events, tz):
        if start > day.now:
            same_day = start.date() == day.now.date()
            steps.append({"event": e, "icon": icon_of(e), "start": start,
                          "time": _clock(start) if same_day else countdown(start, day.now),
                          "when": countdown(start, day.now) if same_day and not steps else "",
                          "who": who_for(e, day.members)})
            if len(steps) == 2:
                break
    return {"kind": "now", "now": now_step, "steps": steps, "school": _at_school(day),
            "shown": [s["event"] for s in steps] + ([now_step["event"]] if now_step.get("event") else [])}


def _at_school(day: FamilyDay) -> dict | None:
    """Kids in school right now (from the school's hours), or None."""
    clock = day.now.strftime("%H:%M")
    at_school = [c for c in day.cards if c.get("school_hours") and c["school_hours"][0] <= clock < c["school_hours"][1]]
    if not at_school:
        return None
    end = min(c["school_hours"][1] for c in at_school)
    return {"icon": "🏫", "title": "School", "until": _hhmm_clock(end), "sub": names_of([c["member"] for c in at_school])}


def _now_step(day: FamilyDay) -> dict:
    tz = day.now.tzinfo
    if day.period:
        routine = routine_by_key(day.db, day.period)
        name = PERIOD_NAMES.get(day.period) or (routine.name if routine else "Routine")
        icon = BUILT_IN_ICONS.get(day.period) or (routine.icon if routine and routine.icon else "✅")
        until = (day.household.morning_until if day.period == MORNING
                 else routine.until_time if routine else None)
        key = {MORNING: "day", BEDTIME: "night"}.get(day.period, "extra")
        done = total = 0
        for c in day.cards:
            sec = c.get(key)
            if sec and sec["total"] and not c["member"].is_parent:
                done, total = done + sec["done"], total + sec["total"]
        sub = (f"{done} of {total} steps done" if total and done < total
               else "Everyone's done!" if total else "")
        return {"icon": icon, "title": f"{name} Routine", "sub": sub,
                "until": _hhmm_clock(until) if until and until < "24:00" else None}
    for start, e in _timed(day.today_events, tz):
        end = e.ends_at.astimezone(tz) if e.ends_at else start + timedelta(hours=1)
        if start <= day.now < end:
            return {"icon": icon_of(e), "title": e.title, "event": e, "until": _clock(end),
                    "sub": names_of(who_for(e, day.members))}
    school = _at_school(day)
    if school:
        return school
    later = None
    if day.household.bedtime_from > day.now.strftime("%H:%M") and day.household.bedtime_from < "24:00":
        later = f"Bedtime starts at {_hhmm_clock(day.household.bedtime_from)}"
    return {"icon": "", "title": "Free Time", "sub": later}


def names_of(who: list[Member]) -> str:
    if not who:
        return "Everyone"
    names = [m.name for m in who]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def weather(day: FamilyDay, above: list[dict]) -> dict | None:
    """Official warnings and heads-ups ("Wear a Coat!"). The wall's weather script fills it in
    from /api/weather, so the page never waits on the weather services; it stays hidden while
    there's nothing to say."""
    if day.household.weather_lat is None or day.household.weather_lon is None:
        return None
    return {"kind": "weather"}


def later_today(day: FamilyDay, above: list[dict]) -> dict:
    """The rest of today for everyone: all-day things, then what starts later (but not what
    Right Now already shows), then the lists."""
    tz = day.now.tzinfo
    skip = [e for p in above if p["kind"] == "now" for e in p.get("shown", [])]
    rows = []
    for e in day.today_events:
        if e.all_day:
            rows.append({"time": "All Day", "event": e, "who": who_for(e, day.members)})
    timed = []
    for start, e in _timed(day.today_events, tz):
        if start > day.now and e not in skip and start.date() == day.now.date():
            timed.append((start.strftime("%H:%M"), {"time": _clock(start), "event": e, "who": who_for(e, day.members)}))
    # School, for kids whose school hasn't started yet (no calendar event needed).
    clock = day.now.strftime("%H:%M")
    by_hours: dict[tuple, list] = {}
    for c in day.cards:
        if c.get("school_hours") and c["school_hours"][0] > clock:
            by_hours.setdefault(c["school_hours"], []).append(c["member"])
    for (start, end), kids in by_hours.items():
        timed.append((start, {"time": _hhmm_clock(start), "icon": "🏫", "title": f"School until {_hhmm_clock(end)}",
                              "who": kids}))
    ordered = [r for _, r in sorted(timed, key=lambda pair: pair[0])]
    rows += ordered
    school_rows = [r for r in ordered if "event" not in r]
    jobs = sum(1 for c in chores_for_day(day.db, day.now.date()) if c.member_id is None and c.status not in (DONE, APPROVED))
    return {"kind": "later", "rows": rows, "school_rows": school_rows, "open_jobs": jobs}


def family_panels(day: FamilyDay) -> list[dict]:
    panels: list[dict] = []
    for make in FAMILY_PANELS:
        panel = make(day, panels)
        if panel:
            panels.append(panel)
    return panels


FAMILY_PANELS = [right_now, weather, later_today]
