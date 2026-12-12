"""Morning and bedtime routines: small daily checklists, reset every day, never paid."""

import re
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BEDTIME, BOTH, MORNING, Household, Member, RoutineCheck, RoutineStep
from app.school import days_off_between, is_school_day

PERIOD_NAMES = {MORNING: "Morning", BEDTIME: "Bedtime"}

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
    """When a step shows: [MORNING], [BEDTIME] or both."""
    return [MORNING, BEDTIME] if step.period == BOTH else [step.period]


def current_period(household: Household, now: datetime) -> str | None:
    """Morning from morning_from until morning_until, bedtime from bedtime_from until
    midnight, nothing otherwise."""
    hhmm = now.strftime("%H:%M")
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
    off = days_off_between(db, day, day) if any(s.school_days_only for s in steps) else {}
    out = {}
    for m in members:
        school_day = is_school_day(day, m, off)
        mine = [(s, (s.id, m.id) in ticked) for s in steps if any(x.id == m.id for x in s.members)
                and not (s.school_days_only and period == MORNING and not school_day)]
        if mine:
            out[m.id] = {"period": period, "name": PERIOD_NAMES[period], "steps": mine,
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
