"""School calendars in the parent portal: add a school's iCal link, pick its kids, and check
the days off it found."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import get_db, redirect, render, require_parent
from app.models import Member, SchoolCalendar, SchoolPickedOff, SchoolSkippedDay
from app.school import refresh
from app.routes.events import _months
from app.services import active_members, bump_version, get_household

router = APIRouter()

UPCOMING_DAYS = 14
MONTHS = 12  # how far ahead the Days Off calendar goes
NOTICES = {
    "added": ("School calendar added.", "ok"),
    "saved": ("Saved.", "ok"),
    "saved_unread": ("Saved, but the school calendar didn't load. Check the link (it should end in .ics), "
                     "or try Read Again later.", "error"),
    "added_unread": ("School added, but its calendar didn't load. Check the link (it should end in .ics), "
                     "or try Read Again later.", "error"),
    "unread": ("The school calendar didn't load. Check the link, or try again later.", "error"),
    "removed": ("School calendar removed.", "ok"),
    "refreshed": ("Read the school calendar again.", "ok"),
}


def _runs(cal: SchoolCalendar, today: date) -> list[dict]:
    """The days off the school's calendar found from today on, for a parent to check: one row
    per break ("Dec 21 – Jan 1 · Winter break"), weekends in between joining a run."""
    skipped = {d.day for d in cal.skipped}
    runs: list[dict] = []
    for o in cal.days_off:
        if o.day < today:
            continue
        last = runs[-1] if runs else None
        gap = (o.day - last["last"]).days if last else None
        if last and last["reason"] == o.reason and (gap == 1 or (gap <= 3 and o.day.weekday() == 0)):
            last["last"] = o.day
            last["days"].append(o.day)
        else:
            runs.append({"first": o.day, "last": o.day, "reason": o.reason, "days": [o.day]})
    for r in runs:
        r["value"] = f"{r['first'].isoformat()}..{r['last'].isoformat()}"
        r["kept"] = not any(d in skipped for d in r["days"])
    return runs


def _range(value: str) -> tuple[date, date] | None:
    first, _, last = (value or "").partition("..")
    a, b = _day(first), _day(last or first)
    return (a, b) if isinstance(a, date) and isinstance(b, date) and a <= b else None


def _apply_review(cal: SchoolCalendar, form) -> None:
    """The ticks on the list of days the school calendar found: an unticked row's days are
    skipped (there's school), a ticked one's are used. Rows not on the page stay as they were."""
    feed = {o.day for o in cal.days_off}
    shown = [r for r in (_range(v) for v in form.getlist("feed_shown")) if r]
    kept = [r for r in (_range(v) for v in form.getlist("feed_keep")) if r]
    if not shown:
        return

    def inside(d: date, ranges) -> bool:
        return any(a <= d <= b for a, b in ranges)

    skipped = {s.day for s in cal.skipped}
    for d in feed:
        if inside(d, shown):
            if inside(d, kept):
                skipped.discard(d)
            else:
                skipped.add(d)
    if skipped != {s.day for s in cal.skipped}:
        cal.skipped = [SchoolSkippedDay(day=d) for d in sorted(skipped)]


def _now(db: Session) -> datetime:
    return datetime.now(ZoneInfo(get_household(db).timezone))


def _page(request, db, parent, *, values=None, errors=None, notice=None, status_code=200):
    kids = [m for m in active_members(db) if not m.is_parent]
    today = _now(db).date()
    calendars = []
    months = _months(today.replace(day=1), MONTHS)
    for cal in db.scalars(select(SchoolCalendar).order_by(SchoolCalendar.id)):
        days = [o for o in cal.days_off if today <= o.day <= today + timedelta(days=UPCOMING_DAYS)]
        later = next((o for o in cal.days_off if o.day > today + timedelta(days=UPCOMING_DAYS)), None)
        picked: dict[str, set[str]] = {"all": set()}
        for p in cal.picked_off:
            picked.setdefault(str(p.member_id) if p.member_id else "all", set()).add(p.day.isoformat())
        calendars.append({"cal": cal, "days": days, "later": later, "ids": [str(m.id) for m in cal.members],
                          "feed": {o.day.isoformat(): o.reason for o in cal.days_off},
                          "skipped": {d.day.isoformat() for d in cal.skipped},
                          "runs": _runs(cal, today),
                          "picked": picked,
                          "found": sum(1 for o in cal.days_off if o.day >= today)})
    pick_from = today.replace(day=1)
    end = pick_from
    for _ in range(MONTHS):
        end = (end + timedelta(days=32)).replace(day=1)
    pick_to = end - timedelta(days=1)
    return render(
        request,
        "portal/school.html",
        {
            "parent": parent,
            "idle_seconds": request.state.idle_seconds,
            "kids": kids,
            "calendars": calendars,
            "months": months,
            "today": today,
            "pick_from": pick_from,
            "pick_to": pick_to,
            "values": values or {"name": "", "url": "", "member_ids": [str(k.id) for k in kids]},
            "errors": errors or {},
            "notice": NOTICES.get(notice or ""),
        },
        status_code=status_code,
    )


def _clean(db: Session, form) -> tuple[dict, dict, list[Member]]:
    values = {"name": (form.get("name") or "").strip(), "url": (form.get("url") or "").strip(),
              "member_ids": form.getlist("member_ids")}
    errors = {}
    if not values["name"]:
        errors["name"] = "Name the school."
    elif len(values["name"]) > 60:
        errors["name"] = "Up to 60 characters."
    url = values["url"]
    if url and not url.lower().startswith(("https://", "http://", "webcal://")):
        errors["url"] = "Paste the calendar's link. It starts with https:// or webcal://"
    elif len(url) > 500:
        errors["url"] = "That link is too long."
    kids = {str(m.id): m for m in active_members(db) if not m.is_parent}
    people = [kids[i] for i in values["member_ids"] if i in kids]
    if not people:
        errors["member_ids"] = "Pick who goes to this school."
    _year_and_hours(form, values, errors)
    return values, errors, people


def _hhmm(value: str) -> str | None:
    try:
        return time.fromisoformat(value.strip()).strftime("%H:%M") if value and value.strip() else ""
    except ValueError:
        return None


def _day(value: str) -> date | str | None:
    try:
        return date.fromisoformat(value.strip()) if value and value.strip() else ""
    except ValueError:
        return None


def _year_and_hours(form, values: dict, errors: dict) -> None:
    """School hours and the school year, all optional."""
    for key in ("day_from", "day_until"):
        values[key] = _hhmm(form.get(key) or "")
        if values[key] is None:
            errors["hours"] = "Pick a valid time."
    if bool(values.get("day_from")) != bool(values.get("day_until")) and "hours" not in errors:
        errors["hours"] = "Pick when school starts and when it ends."
    elif values.get("day_from") and values.get("day_until") and values["day_from"] >= values["day_until"]:
        errors["hours"] = "School has to end after it starts."
    for key in ("first_day", "last_day"):
        values[key] = _day(form.get(key) or "")
        if values[key] is None:
            errors["year"] = "Pick a valid date."
    if values.get("first_day") and values.get("last_day") and values["first_day"] > values["last_day"]:
        errors["year"] = "The last day has to be after the first."


def _apply_year_and_hours(cal: SchoolCalendar, values: dict) -> None:
    cal.day_from, cal.day_until = values["day_from"] or "", values["day_until"] or ""
    cal.first_day, cal.last_day = values["first_day"] or None, values["last_day"] or None


def _load(request: Request, db: Session, cal: SchoolCalendar) -> bool:
    now = _now(db)
    return refresh(db, request.app.state.school_http, cal, now.tzinfo, now.date())


def _relink(request: Request, db: Session, cal: SchoolCalendar, url: str) -> bool:
    """Saving reads the link again (new, changed, or the same one: the school may have added
    days, or it didn't load before). A new or cleared link drops the days the old one brought,
    and the ones unticked from it; days tapped by hand stay. Returns False when the link didn't load."""
    if url != cal.url:
        cal.url = url
        cal.days_off = []
        cal.skipped = []
        cal.failed = False
        cal.fetched_at = None
    return _load(request, db, cal) if url else True


@router.get("/portal/school")
def school_page(request: Request, notice: str | None = None, parent: Member = Depends(require_parent),
                db: Session = Depends(get_db)):
    return _page(request, db, parent, notice=notice)


@router.post("/portal/school/new")
async def school_add(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    values, errors, people = _clean(db, await request.form())
    if errors:
        return _page(request, db, parent, values=values, errors=errors, status_code=400)
    cal = SchoolCalendar(household_id=parent.household_id, name=values["name"], url=values["url"], members=people)
    _apply_year_and_hours(cal, values)
    db.add(cal)
    db.flush()
    loaded = _load(request, db, cal) if cal.url else True  # read it now, so the parent sees whether it worked
    bump_version(db)
    db.commit()
    return redirect("/portal/school?notice=" + ("added" if loaded else "added_unread"))


def _cal_or_404(db: Session, cal_id: int) -> SchoolCalendar:
    cal = db.get(SchoolCalendar, cal_id)
    if cal is None:
        raise HTTPException(404, "Not found")
    return cal


@router.post("/portal/school/{cal_id}/kids")
async def school_kids(request: Request, cal_id: int, parent: Member = Depends(require_parent),
                      db: Session = Depends(get_db)):
    cal = _cal_or_404(db, cal_id)
    form = await request.form()
    kids = {str(m.id): m for m in active_members(db) if not m.is_parent}
    people = [kids[i] for i in form.getlist("member_ids") if i in kids]
    if people:
        cal.members = people
        bump_version(db)
        db.commit()
    return redirect("/portal/school?notice=saved")


@router.post("/portal/school/{cal_id}/settings")
async def school_settings(request: Request, cal_id: int, parent: Member = Depends(require_parent),
                          db: Session = Depends(get_db)):
    """Hours, the school year, and the calendar link (which may be left empty)."""
    cal = _cal_or_404(db, cal_id)
    form = await request.form()
    values, errors = {}, {}
    _year_and_hours(form, values, errors)
    url = (form.get("url") or "").strip() if "url" in form else cal.url
    if url and (not url.lower().startswith(("https://", "http://", "webcal://")) or len(url) > 500):
        errors["url"] = "Paste the calendar's link. It starts with https:// or webcal://"
    if errors:
        return _page(request, db, parent, errors=errors, status_code=400)
    _apply_year_and_hours(cal, values)
    _apply_review(cal, form)
    loaded = _relink(request, db, cal, url)
    bump_version(db)
    db.commit()
    return redirect("/portal/school?notice=" + ("saved" if loaded else "saved_unread"))


@router.post("/portal/school/{cal_id}/save")
async def school_save(request: Request, cal_id: int, parent: Member = Depends(require_parent),
                      db: Session = Depends(get_db)):
    """The whole School page for one school: kids, hours, the year, the link, and the days
    off picked by hand on the calendar (for everyone at the school, or one kid)."""
    cal = _cal_or_404(db, cal_id)
    form = await request.form()
    values, errors = {}, {}
    _year_and_hours(form, values, errors)
    kids = {str(m.id): m for m in active_members(db) if not m.is_parent}
    people = [kids[i] for i in form.getlist("member_ids") if i in kids]
    if not people:
        errors["member_ids"] = "Pick who goes to this school."
    url = (form.get("url") or "").strip() if form.get("use_link") else ""
    if url and (not url.lower().startswith(("https://", "http://", "webcal://")) or len(url) > 500):
        errors["url"] = "Paste the calendar's link. It starts with https:// or webcal://"
    elif form.get("use_link") and not url:
        errors["url"] = "Paste the calendar's link, or turn the link off."
    if errors:
        return _page(request, db, parent, errors={**errors, "cal_id": cal.id}, status_code=400)
    cal.members = people
    _apply_year_and_hours(cal, values)

    # Days off by hand: the calendar sends every day it shows (window) and the ticked ones,
    # per kid ("off_3") and for everyone ("off_all").
    window = sorted(d for d in (_day(v) for v in form.getlist("window")) if isinstance(d, date))
    if window:
        lo, hi = window[0], window[-1]
        ids = {m.id for m in people}
        keep = [p for p in cal.picked_off if not (lo <= p.day <= hi) or (p.member_id and p.member_id not in ids)]
        reasons = {(p.member_id, p.day): p.reason for p in cal.picked_off}
        for target in ["all"] + [str(i) for i in sorted(ids)]:
            member_id = None if target == "all" else int(target)
            for d in sorted({d for d in (_day(v) for v in form.getlist(f"off_{target}")) if isinstance(d, date)}):
                if lo <= d <= hi:
                    keep.append(SchoolPickedOff(day=d, member_id=member_id, reason=reasons.get((member_id, d), "")))
        cal.picked_off = keep

    _apply_review(cal, form)
    loaded = _relink(request, db, cal, url)
    bump_version(db)
    db.commit()
    return redirect(f"/portal/school?notice={'saved' if loaded else 'saved_unread'}#school-{cal.id}")


@router.post("/portal/school/{cal_id}/days-off")
async def school_days_off(request: Request, cal_id: int, parent: Member = Depends(require_parent),
                          db: Session = Depends(get_db)):
    """Days off picked by hand: the days ticked become the days off (for the whole school, or
    for one kid with member_id); days not ticked in the months shown are cleared."""
    cal = _cal_or_404(db, cal_id)
    form = await request.form()
    kid_ids = {m.id for m in cal.members}
    raw_member = form.get("member_id") or ""
    member_id = int(raw_member) if raw_member.isdigit() and int(raw_member) in kid_ids else None
    reason = (form.get("reason") or "").strip()[:120]
    picked = {d for d in (_day(v) for v in form.getlist("dates")) if isinstance(d, date)}
    shown = sorted(d for d in (_day(v) for v in form.getlist("shown")) if isinstance(d, date))
    lo, hi = (shown[0], shown[-1]) if shown else (min(picked, default=None), max(picked, default=None))
    keep = [p for p in cal.picked_off
            if p.member_id != member_id or lo is None or not (lo <= p.day <= hi) or p.day in picked]
    have = {p.day for p in keep if p.member_id == member_id}
    keep += [SchoolPickedOff(day=d, member_id=member_id, reason=reason) for d in sorted(picked - have)]
    cal.picked_off = keep
    bump_version(db)
    db.commit()
    return redirect("/portal/school?notice=saved")


@router.post("/portal/school/{cal_id}/refresh")
def school_refresh(request: Request, cal_id: int, parent: Member = Depends(require_parent),
                   db: Session = Depends(get_db)):
    cal = _cal_or_404(db, cal_id)
    loaded = _load(request, db, cal) if cal.url else True
    db.commit()
    return redirect("/portal/school?notice=" + ("refreshed" if loaded else "unread"))


@router.post("/portal/school/{cal_id}/remove")
def school_remove(cal_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    db.delete(_cal_or_404(db, cal_id))
    bump_version(db)
    db.commit()
    return redirect("/portal/school?notice=removed")
