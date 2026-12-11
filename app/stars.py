"""Stars for kids: earned by doing chores and ticking routine steps, they grow each kid's pet
and fill the family jar. Nothing is stored but the work itself, so undoing a chore or unticking
a step takes its stars back, and stars never go down any other way."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import APPROVED, DONE, PETS, BEDTIME, MORNING, ChoreInstance, Household, Member, RoutineCheck
from app.routines import all_steps, periods_of

# Stars needed to reach each level: level 2 at 10, 3 at 25, ... then every 40 more.
LEVELS = [0, 10, 25, 45, 70, 100]
LEVEL_STEP_AFTER = 40

# What a pet gets at each level (any pet); from level 7 on, another sparkle each level.
UNLOCKS = {2: "a scarf", 3: "a ball", 4: "a cozy bed", 5: "a party hat", 6: "a crown"}
FISH_UNLOCKS = {2: "a bow", 3: "a bubble ball", 4: "a castle"}


def stars_for_level(level: int) -> int:
    if level <= len(LEVELS):
        return LEVELS[level - 1]
    return LEVELS[-1] + (level - len(LEVELS)) * LEVEL_STEP_AFTER


def level_for(stars: int) -> int:
    level = 1
    while stars >= stars_for_level(level + 1):
        level += 1
    return level


def unlock_at(kind: str | None, level: int) -> str:
    if kind == "fish" and level in FISH_UNLOCKS:
        return FISH_UNLOCKS[level]
    return UNLOCKS.get(level, "a sparkle")


def pet_name(member: Member) -> str:
    return member.pet_name or (PETS[member.pet_kind][1] if member.pet_kind in PETS else "")


def _chore_stars(db: Session, since: datetime | None = None) -> dict[int, int]:
    query = select(ChoreInstance.done_by_id, func.sum(ChoreInstance.stars)).where(
        ChoreInstance.status.in_((DONE, APPROVED)), ChoreInstance.done_by_id.is_not(None)
    )
    if since is not None:
        query = query.where(ChoreInstance.done_at >= since)
    return {mid: int(n or 0) for mid, n in db.execute(query.group_by(ChoreInstance.done_by_id))}


def _routine_stars(db: Session, day: date | None = None) -> dict[int, int]:
    query = select(RoutineCheck.member_id, func.count())
    if day is not None:
        query = query.where(RoutineCheck.day == day)
    return {mid: int(n) for mid, n in db.execute(query.group_by(RoutineCheck.member_id))}


def totals(db: Session) -> dict[int, int]:
    """Every star each person has earned, ever."""
    out = _chore_stars(db)
    for mid, n in _routine_stars(db).items():
        out[mid] = out.get(mid, 0) + n
    return out


def earned_today(db: Session, now: datetime) -> dict[int, int]:
    tz = now.tzinfo
    start = datetime.combine(now.date(), time(0), tzinfo=tz).astimezone(ZoneInfo("UTC"))
    out = _chore_stars(db, since=start)
    for mid, n in _routine_stars(db, day=now.date()).items():
        out[mid] = out.get(mid, 0) + n
    return out


def family_total(db: Session, kids: list[Member]) -> int:
    all_stars = totals(db)
    return sum(all_stars.get(k.id, 0) for k in kids)


def jar(db: Session, household: Household, kids: list[Member]) -> dict:
    filled = max(0, family_total(db, kids) - household.jar_base)
    goal = max(1, household.jar_goal)
    return {"filled": min(filled, goal), "goal": goal, "reward": household.jar_reward,
            "pct": min(100, filled * 100 // goal), "full": filled >= goal}


def start_new_jar(db: Session, household: Household, kids: list[Member]) -> None:
    household.jar_base = family_total(db, kids)


def pet_status(member: Member, stars: int) -> dict:
    level = level_for(stars)
    floor, ceiling = stars_for_level(level), stars_for_level(level + 1)
    return {
        "kind": member.pet_kind if member.pet_kind in PETS else None,
        "name": pet_name(member),
        "level": level,
        "stars": stars,
        "to_next": ceiling - stars,
        "pct": (stars - floor) * 100 // (ceiling - floor),
        "next_unlock": unlock_at(member.pet_kind, level + 1),
    }


STREAK_DAYS = 60


def streaks(db: Session, member: Member, today: date) -> dict[str, int]:
    """Days in a row each routine (morning, bedtime) was fully done. Today counts once it's done;
    until then the streak runs to yesterday, so it isn't broken before the day is over."""
    mine = [s for s in all_steps(db) if any(m.id == member.id for m in s.members)]
    out = {}
    for period in (MORNING, BEDTIME):
        needed = {s.id for s in mine if period in periods_of(s)}
        if not needed:
            continue
        rows = db.execute(
            select(RoutineCheck.day, RoutineCheck.step_id).where(
                RoutineCheck.member_id == member.id,
                RoutineCheck.period == period,
                RoutineCheck.day > today - timedelta(days=STREAK_DAYS),
            )
        )
        ticked: dict[date, set[int]] = {}
        for day, step_id in rows:
            ticked.setdefault(day, set()).add(step_id)
        day = today if needed <= ticked.get(today, set()) else today - timedelta(days=1)
        count = 0
        while needed <= ticked.get(day, set()):
            count += 1
            day -= timedelta(days=1)
        out[period] = count
    return out


def best_streak(found: dict[str, int]) -> tuple[str, int] | None:
    """The longer streak, if it's at least 2 days."""
    if not found:
        return None
    period, n = max(found.items(), key=lambda kv: (kv[1], kv[0] == BEDTIME))
    return (period, n) if n >= 2 else None
