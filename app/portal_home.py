"""What the parent portal's home page shows: what needs a parent now, and a one-line
summary for each section's tile."""

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.backup import backup_dir, list_backups
from app.backup import status as backup_status
from app.house import upcoming
from app.chores import balances, fmt_money, pending_approvals
from app.models import Alarm, Chore, FamilyList, GoogleAccount, GoogleCalendar, RoutineStep, SchoolCalendar, SchoolDayOff, Store
from app.services import active_members, get_household
from app.stars import jar
from app.timeutil import utcnow


def plural(n: int, word: str, many: str | None = None) -> str:
    return f"{n} {word if n == 1 else (many or word + 's')}"


def ago(when: datetime | None, now: datetime) -> str:
    """"just now", "5 min ago", "3 hours ago", "2 days ago"."""
    if when is None:
        return "never"
    seconds = max(0, (now - when).total_seconds())
    if seconds < 90:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return plural(int(seconds // 3600), "hour") + " ago"
    return plural(int(seconds // 86400), "day") + " ago"


def needs_you(db: Session) -> dict:
    accounts = list(db.scalars(select(GoogleAccount)))
    household = get_household(db)
    kids = [m for m in active_members(db) if not m.is_parent]
    family_jar = jar(db, household, kids) if household.stars_on and kids else None
    return {
        "approvals": pending_approvals(db),
        "reconnect": [a for a in accounts if a.status == "reconnect"],
        "jar": family_jar if family_jar and family_jar["full"] else None,
    }


def tiles(db: Session, settings, approvals: int) -> list[dict]:
    household = get_household(db)
    members = active_members(db)
    kids = [m for m in members if not m.is_parent]
    parents = [m for m in members if m.is_parent]
    now = utcnow()
    local_today = datetime.now(ZoneInfo(household.timezone)).date()

    chores = db.scalar(select(func.count()).select_from(Chore).where(Chore.active.is_(True))) or 0
    steps = db.scalar(select(func.count()).select_from(RoutineStep)) or 0
    totals = balances(db)
    owed = sum(v for m, v in ((m, totals.get(m.id, 0)) for m in members) if v > 0)

    accounts = list(db.scalars(select(GoogleAccount)))
    shown = db.scalar(select(func.count()).select_from(GoogleCalendar).where(GoogleCalendar.enabled.is_(True))) or 0
    last_sync = max((a.last_synced_at for a in accounts if a.last_synced_at), default=None)
    if not accounts:
        calendars = "Not connected yet"
    else:
        calendars = f"{plural(shown, 'calendar')} · synced {ago(last_sync, now)}"

    lists = [l.name for l in db.scalars(select(FamilyList).order_by(FamilyList.sort_order, FamilyList.id))]
    stores = len(db.scalars(select(Store)).all())
    backups = list_backups(backup_dir(settings))
    if backups:
        latest = backups[0].created  # local time of the machine that made it
        days = (datetime.now().date() - latest.date()).days
        when = "today" if days == 0 else "yesterday" if days == 1 else latest.strftime("%b ") + str(latest.day)
        app_line = f"Last backup {when}"
    else:
        app_line = "Backups and updates"
    # A new calendar makes its first backup tonight, so only an old backup is worth a badge.
    stale = bool(backups) and backup_status(settings, usb_on=False)["stale"]
    if stale:
        app_line = "No backup for 2 days"

    soon = upcoming(db, local_today)
    if soon:
        p, day = soon[0]
        days = (day - local_today).days
        house_line = (f"{p.name} pickup today" if days == 0 else f"{p.name} goes out tonight" if days == 1
                      else f"Next: {p.name} on {day.strftime('%A')}")
    else:
        house_line = "Trash night, Wi-Fi, babysitter"

    schools = list(db.scalars(select(SchoolCalendar)))
    next_off = db.scalar(select(func.min(SchoolDayOff.day)).where(SchoolDayOff.day >= local_today))
    if not schools:
        school_line = "Days off from the school calendar"
    elif any(c.failed for c in schools):
        school_line = "Couldn't load the school calendar"
    elif next_off:
        school_line = f"No school {'today' if next_off == local_today else next_off.strftime('%a %b ') + str(next_off.day)}"
    else:
        school_line = plural(len(schools), "school calendar")

    alarms = list(db.scalars(select(Alarm).where(Alarm.enabled.is_(True))))
    alarm_line = plural(len(alarms), "alarm") + " on" if alarms else "Wake-ups and bedtimes on the wall"

    screen = [
        f"Weather for {household.weather_place.split(',')[0]}" if household.weather_place else "Weather off",
        "night mode on" if household.night_enabled else "night mode off",
    ]

    return [
        {"href": "/portal/family", "icon": "👨‍👩‍👧", "name": "Family",
         "line": f"{plural(len(kids), 'kid')} · {plural(len(parents), 'parent')}"},
        {"href": "/portal/chores", "icon": "🧹", "name": "Chores", "badge": approvals,
         "line": plural(chores, "chore") + (f" · {approvals} to approve" if approvals else "")},
        {"href": "/portal/routines", "icon": "🌅", "name": "Routines",
         "line": plural(steps, "step") if steps else "Morning and bedtime checklists"},
        {"href": "/portal/school", "icon": "🏫", "name": "School", "line": school_line},
        {"href": "/portal/alarms?next=/portal", "icon": "⏰", "name": "Alarms", "line": alarm_line},
        {"href": "/portal/money", "icon": "🪙", "name": "Money",
         "line": f"{fmt_money(owed)} saved up in total" if owed else "Balances, payouts, goals"},
        {"href": "/portal/google", "icon": "📅", "name": "Calendars", "line": calendars,
         "warn": any(a.status == "reconnect" for a in accounts)},
        {"href": "/portal/lists", "icon": "📝", "name": "Lists & Stores",
         "line": " · ".join([", ".join(lists[:2]) or "No lists yet",
                             plural(stores, "store") if stores else "add stores for aisles"])},
        {"href": "/portal/house", "icon": "🏠", "name": "House", "line": house_line},
        {"href": "/portal/screen", "icon": "🖼️", "name": "Wall Screen", "line": " · ".join(screen)},
        {"href": "/portal/app", "icon": "⚙️", "name": "App", "line": app_line, "warn": stale, "badge": "!" if stale else 0},
    ]
