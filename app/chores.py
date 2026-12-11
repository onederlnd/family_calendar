"""Chores and money: schedules, the day's chore list, approvals, balances.

Money is kept in whole cents (integers) to avoid rounding errors.
"""

from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    APPROVED,
    DAILY,
    DONE,
    EARNED,
    ONCE,
    TODO,
    WEEKLY,
    Chore,
    ChoreInstance,
    LedgerEntry,
    Member,
)
from app.timeutil import utcnow

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MAX_CENTS = 100_000  # $1,000 per entry is plenty for a family


# ---------- Money ----------


def parse_money(text: str, allow_zero: bool = False) -> int:
    """'$2.50', '2.5', '2' -> 250 cents. Raises ValueError with a friendly message."""
    cleaned = (text or "").strip().replace("$", "").replace(",", "")
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError("Enter an amount like 2.50.")
    if not amount.is_finite():  # "inf", "nan"
        raise ValueError("Enter an amount like 2.50.")
    if amount != amount.quantize(Decimal("0.01")):
        raise ValueError("Use at most two decimal places.")
    cents = int(amount * 100)
    if cents < 0 or (cents == 0 and not allow_zero):
        raise ValueError("Enter an amount more than $0." if not allow_zero else "The amount can't be negative.")
    if cents > MAX_CENTS:
        raise ValueError("That's more than $1,000. Enter a smaller amount.")
    return cents


def fmt_money(cents: int | None) -> str:
    cents = cents or 0
    sign = "-" if cents < 0 else ""
    dollars, rem = divmod(abs(cents), 100)
    return f"{sign}${dollars:,}.{rem:02d}"


def fmt_coin(cents: int | None) -> str:
    """Short and friendly, for chore rewards: 50¢, $1, $1.50."""
    cents = cents or 0
    if 0 < cents < 100:
        return f"{cents}¢"
    dollars, rem = divmod(cents, 100)
    return f"${dollars:,}" if rem == 0 else f"${dollars:,}.{rem:02d}"


def balance(db: Session, member_id: int) -> int:
    return db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount_cents), 0)).where(LedgerEntry.member_id == member_id))


def balances(db: Session) -> dict[int, int]:
    rows = db.execute(select(LedgerEntry.member_id, func.sum(LedgerEntry.amount_cents)).group_by(LedgerEntry.member_id))
    return {member_id: total for member_id, total in rows}


# ---------- Schedules ----------


def is_due(chore: Chore, day: date) -> bool:
    if not chore.active:
        return False
    if chore.schedule == ONCE:
        return chore.due_date == day
    if chore.schedule == DAILY:
        return True
    if chore.schedule == WEEKLY:
        return str(day.weekday()) in chore.weekdays
    return False


def schedule_text(chore: Chore) -> str:
    if chore.schedule == ONCE:
        return f"Once, {chore.due_date.strftime('%a %b')} {chore.due_date.day}" if chore.due_date else "Once"
    if chore.schedule == DAILY:
        return "Every day"
    days = [WEEKDAYS[int(d)] for d in sorted(chore.weekdays)]
    if days == WEEKDAYS[:5]:
        return "Weekdays"
    if days == WEEKDAYS[5:]:
        return "Weekends"
    return "Every " + ", ".join(days)


def ensure_instances(db: Session, day: date) -> None:
    """Create the day's ChoreInstance rows for chores due that day: one per person the chore
    is for, or one open job. Safe to call repeatedly."""
    chores = db.scalars(select(Chore).where(Chore.active.is_(True)))
    existing = set(db.execute(select(ChoreInstance.chore_id, ChoreInstance.member_id).where(ChoreInstance.day == day)))
    started_once = set(
        db.execute(select(ChoreInstance.chore_id, ChoreInstance.member_id).join(Chore).where(Chore.schedule == ONCE))
    )
    added = False
    for chore in chores:
        people = [m.id for m in chore.assignees if m.active] if chore.assignees else [None]
        for member_id in people:
            key = (chore.id, member_id)
            if chore.schedule == ONCE:
                # A one-time chore gets its row on (or after) its day, even if nobody looked that day.
                if key in started_once or chore.due_date is None or chore.due_date > day:
                    continue
                when = chore.due_date
            else:
                if key in existing or not is_due(chore, day):
                    continue
                when = day
            db.add(ChoreInstance(chore_id=chore.id, day=when, member_id=member_id, reward_cents=chore.reward_cents,
                                         stars=chore.stars))
            added = True
    if added:
        db.commit()


def chores_for_day(db: Session, day: date) -> list[ChoreInstance]:
    """The day's chores, plus one-time chores from earlier days that still aren't approved."""
    ensure_instances(db, day)
    query = (
        select(ChoreInstance)
        .join(Chore)
        .where(
            Chore.active.is_(True),
            (ChoreInstance.day == day)
            | ((Chore.schedule == ONCE) & (ChoreInstance.day < day) & (ChoreInstance.status != APPROVED)),
        )
        .order_by(ChoreInstance.status == APPROVED, Chore.title)
    )
    return list(db.scalars(query).unique())


def board(db: Session, day: date, members: list[Member], also: set[int] = frozenset()) -> tuple[list[dict], list[ChoreInstance]]:
    """Columns for the wall: one per kid (and any parent with chores today, or in `also`), plus open jobs."""
    instances = chores_for_day(db, day)
    by_member: dict[int, list[ChoreInstance]] = {}
    open_jobs = []
    for inst in instances:
        if inst.member_id is None:
            open_jobs.append(inst)
        else:
            by_member.setdefault(inst.member_id, []).append(inst)
    totals = balances(db)
    columns = [
        {"member": m, "chores": by_member.get(m.id, []), "balance": totals.get(m.id, 0)}
        for m in members
        if not m.is_parent or m.id in by_member or m.id in also
    ]
    return columns, open_jobs


# ---------- Doing and approving ----------


def mark_done(inst: ChoreInstance, member: Member) -> None:
    inst.status = DONE
    inst.done_by_id = member.id
    inst.done_at = utcnow()


def undo_done(inst: ChoreInstance) -> None:
    if inst.status == DONE:
        inst.status = TODO
        inst.done_by_id = None
        inst.done_at = None


def approve(db: Session, inst: ChoreInstance, parent: Member) -> None:
    if inst.status != DONE:
        return
    inst.status = APPROVED
    inst.reviewed_by_id = parent.id
    inst.reviewed_at = utcnow()
    if inst.reward_cents > 0 and inst.done_by_id:
        db.add(
            LedgerEntry(
                member_id=inst.done_by_id,
                amount_cents=inst.reward_cents,
                kind=EARNED,
                note=inst.chore.title,
                chore_instance_id=inst.id,
                recorded_by_id=parent.id,
            )
        )


def send_back(inst: ChoreInstance) -> None:
    """Parent says it isn't done yet: back on the list."""
    undo_done(inst)


def pending_approvals(db: Session) -> list[ChoreInstance]:
    query = select(ChoreInstance).where(ChoreInstance.status == DONE).order_by(ChoreInstance.done_at)
    return list(db.scalars(query).unique())

