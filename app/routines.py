"""Routines: small daily checklists (Morning, Bedtime and any the family adds), reset every day, never paid."""

import re
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BEDTIME, BOTH, MORNING, Household, Member, Routine, RoutineCheck, RoutineStep
from app.school import days_off_between, is_school_day

PERIOD_NAMES = {MORNING: "Morning", BEDTIME: "Bedtime"}
BUILT_IN_ICONS = {MORNING: "🌅", BEDTIME: "🌙"}

# Pictures for a routine the family adds.
ROUTINE_PICTURES = ["🎒", "📚", "🏠", "⚽", "🎹", "🧹", "🍽️", "🛁", "🐶", "🌳", "☀️", "⭐"]

# Which days a routine shows: (value, label). Any other value is weekday digits, Monday = 0.
DAY_CHOICES = [("school", "School Days"), ("every", "Every Day"), ("weekends", "Weekends"), ("pick", "Pick Days")]
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# Pictures for routine steps, so kids who can't read yet know what each one is.
# (picture, name for screen readers, words in a step's name that pick it)
ROUTINE_ICONS = [
    ("🪥", "Toothbrush", ("teeth", "tooth", "floss")),
    ("🛁", "Bath", ("bath", "tub")),
    ("🚿", "Shower", ("shower",)),
    ("🧼", "Wash", ("wash", "soap", "hands", "face")),
    ("🚽", "Potty", ("potty", "toilet", "bathroom", "pee")),
    ("👕", "Get dressed", ("dressed", "dress", "clothes", "shirt", "uniform")),
    ("🩳", "Pajamas", ("pajamas", "pyjamas", "pjs", "jammies")),
    ("👟", "Shoes", ("shoes", "socks", "boots")),
    ("🧥", "Coat", ("coat", "jacket")),
    ("🎒", "Backpack", ("bag", "backpack", "homework")),
    ("🥣", "Breakfast", ("breakfast", "cereal", "eat")),
    ("💧", "Drink water", ("water", "drink")),
    ("💊", "Medicine", ("medicine", "vitamin", "vitamins", "pill")),
    ("💇", "Hair", ("hair", "comb")),
    ("🛏️", "Make bed", ("make bed", "make the bed", "make your bed")),
    ("📖", "Read", ("read", "reading", "book", "story")),
    ("🧸", "Tidy up", ("tidy", "toys", "clean up", "pick up", "room")),
    ("🐶", "Pet", ("dog", "cat", "pet", "fish")),
    ("🌙", "Lights out", ("lights", "sleep", "bed")),
    ("🤗", "Hug", ("hug", "goodnight", "kiss")),
]
ICON_CHOICES = {icon for icon, _, _ in ROUTINE_ICONS}


def suggest_icon(title: str) -> str:
    """The picture that fits a step's name ("Brush teeth" -> 🪥), or "" if none does.
    The longest matching word wins, so "Make bed" is 🛏️ rather than 🌙."""
    text = title.lower()
    best, best_len = "", 0
    for icon, _, words in ROUTINE_ICONS:
        for w in words:
            if len(w) > best_len and re.search(rf"\b{re.escape(w)}\b", text):
                best, best_len = icon, len(w)
    return best


def periods_of(step: RoutineStep) -> list[str]:
    """Which routines a step is in: [MORNING], [BEDTIME], both, or [a custom routine's key]."""
    return [MORNING, BEDTIME] if step.period == BOTH else [step.period]


def custom_routines(db: Session) -> list[Routine]:
    return list(db.scalars(select(Routine).order_by(Routine.sort_order, Routine.id)))


def routine_by_key(db: Session, key: str) -> Routine | None:
    if not (key.startswith("r") and key[1:].isdigit()):
        return None
    return db.get(Routine, int(key[1:]))


def period_name(db: Session, key: str) -> str:
    if key in PERIOD_NAMES:
        return PERIOD_NAMES[key]
    r = routine_by_key(db, key)
    return r.name if r else "Routine"


def days_text(days: str) -> str:
    """"School days", "Every day", "Weekends", "Mon, Wed, Fri"."""
    named = {"school": "School days", "every": "Every day", "weekends": "Weekends"}
    if days in named:
        return named[days]
    return ", ".join(WEEKDAYS[int(d)] for d in days if d.isdigit() and int(d) < 7) or "No days"


def runs_on(routine: Routine, day: date, member: Member | None = None, off: dict | None = None) -> bool:
    """Whether a routine shows on a day (for a kid with school days off, if given)."""
    if routine.days == "every":
        return True
    if routine.days == "weekends":
        return day.weekday() >= 5
    if routine.days == "school":
        return is_school_day(day, member, off or {}) if member is not None else day.weekday() < 5
    return str(day.weekday()) in routine.days


def current_period(household: Household, now: datetime, db: Session | None = None) -> str | None:
    """The routine on the wall right now: one the family added, during its hours on its days;
    else Morning from morning_from until morning_until, Bedtime from bedtime_from until
    midnight; nothing otherwise."""
    hhmm = now.strftime("%H:%M")
    if db is not None:
        for r in custom_routines(db):
            if r.from_time <= hhmm < r.until_time and runs_on(r, now.date()):
                return r.key
    if household.morning_from <= hhmm < household.morning_until:
        return MORNING
    if hhmm >= household.bedtime_from:
        return BEDTIME
    return None


def all_steps(db: Session) -> list[RoutineStep]:
    return list(db.scalars(select(RoutineStep).order_by(RoutineStep.sort_order, RoutineStep.id)))


def routines_for(db: Session, period: str | None, day: date, members: list[Member]) -> dict[int, dict]:
    """Each person's steps for this period today: {member_id: {"steps": [(step, done)], "done": n, "total": n}}."""
    if period is None:
        return {}
    steps = [s for s in all_steps(db) if period in periods_of(s)]
    if not steps:
        return {}
    ticked = set(
        db.execute(
            select(RoutineCheck.step_id, RoutineCheck.member_id).where(
                RoutineCheck.day == day,
                RoutineCheck.period == period,
                RoutineCheck.step_id.in_([s.id for s in steps]),
            )
        )
    )
    custom = routine_by_key(db, period)
    if period not in PERIOD_NAMES and custom is None:
        return {}
    off = days_off_between(db, day, day) if any(s.school_days_only for s in steps) or (custom and custom.days == "school") else {}
    name = PERIOD_NAMES.get(period) or custom.name
    icon = BUILT_IN_ICONS.get(period) or (custom.icon if custom else "")
    out = {}
    for m in members:
        if custom is not None and not runs_on(custom, day, m, off):
            continue
        school_day = is_school_day(day, m, off)
        mine = [(s, (s.id, m.id) in ticked) for s in steps if any(x.id == m.id for x in s.members)
                and not (s.school_days_only and period != BEDTIME and not school_day)]
        if mine:
            out[m.id] = {"period": period, "name": name, "icon": icon, "steps": mine,
                         "done": sum(1 for _, d in mine if d), "total": len(mine)}
    return out


def toggle(db: Session, step: RoutineStep, member: Member, day: date, period: str) -> bool:
    """Tick or untick a step for someone today, this morning or this bedtime.
    Returns whether it's now ticked. Caller commits."""
    check = db.get(RoutineCheck, (step.id, member.id, day, period))
    if check is not None:
        db.delete(check)
        return False
    db.add(RoutineCheck(step_id=step.id, member_id=member.id, day=day, period=period))
    return True
