"""Morning and bedtime routines: small daily checklists, reset every day, never paid."""

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BEDTIME, MORNING, Household, Member, RoutineCheck, RoutineStep

PERIOD_NAMES = {MORNING: "Morning", BEDTIME: "Bedtime"}


def current_period(household: Household, now: datetime) -> str | None:
    """Morning until morning_until, bedtime from bedtime_from, nothing in between."""
    hhmm = now.strftime("%H:%M")
    if hhmm < household.morning_until:
        return MORNING
    if hhmm >= household.bedtime_from:
        return BEDTIME
    return None


def all_steps(db: Session) -> list[RoutineStep]:
    return list(db.scalars(select(RoutineStep).order_by(RoutineStep.period.desc(), RoutineStep.sort_order, RoutineStep.id)))


def routines_for(db: Session, period: str | None, day: date, members: list[Member]) -> dict[int, dict]:
    """Each person's steps for this period today: {member_id: {"steps": [(step, done)], "done": n, "total": n}}."""
    if period is None:
        return {}
    steps = [s for s in all_steps(db) if s.period == period]
    if not steps:
        return {}
    ticked = set(
        db.execute(
            select(RoutineCheck.step_id, RoutineCheck.member_id).where(
                RoutineCheck.day == day, RoutineCheck.step_id.in_([s.id for s in steps])
            )
        )
    )
    out = {}
    for m in members:
        mine = [(s, (s.id, m.id) in ticked) for s in steps if any(x.id == m.id for x in s.members)]
        if mine:
            out[m.id] = {"period": period, "name": PERIOD_NAMES[period], "steps": mine,
                         "done": sum(1 for _, d in mine if d), "total": len(mine)}
    return out


def toggle(db: Session, step: RoutineStep, member: Member, day: date) -> bool:
    """Tick or untick a step for someone today. Returns whether it's now ticked. Caller commits."""
    check = db.get(RoutineCheck, (step.id, member.id, day))
    if check is not None:
        db.delete(check)
        return False
    db.add(RoutineCheck(step_id=step.id, member_id=member.id, day=day))
    return True
