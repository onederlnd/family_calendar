"""Morning and bedtime routines: ticking steps on the wall, and setting them up in the portal."""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy.orm import Session

from app.deps import after_add, get_db, redirect, render, require_parent, safe_next
from app.models import BEDTIME, BOTH, MORNING, Member, RoutineStep
from app.routines import ICON_CHOICES, PERIOD_NAMES, ROUTINE_ICONS, all_steps, periods_of, suggest_icon, toggle
from app.services import active_members, bump_version, get_active_member, get_household

router = APIRouter()

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
NOTICES = {"saved": ("Saved.", "ok"), "added": ("Step added.", "ok"), "removed": ("Step removed.", "ok")}


# ---------- On the wall: anyone can tick (no passcode) ----------


@router.post("/routines/{step_id}/toggle")
def tick(
    step_id: int, member_id: str = Form(""), period: str = Form(""), next: str = Form(""), db: Session = Depends(get_db)
):
    back = safe_next(next, "/chores")
    step = db.get(RoutineStep, step_id)
    member = get_active_member(db, int(member_id)) if member_id.isdigit() else None
    if step is None or member is None or member not in step.members or period not in periods_of(step):
        return redirect(back)
    today = datetime.now(ZoneInfo(get_household(db).timezone)).date()
    toggle(db, step, member, today, period)
    bump_version(db)
    db.commit()
    return redirect(back)


# ---------- Parent portal ----------


def _ctx(request: Request, parent: Member, **extra) -> dict:
    return {"parent": parent, "idle_seconds": request.state.idle_seconds, **extra}


def _page(request, db, parent, *, form_values=None, errors=None, times=None, time_errors=None, notice=None, status_code=200):
    household = get_household(db)
    members = active_members(db)
    steps = all_steps(db)
    return render(
        request,
        "portal/routines.html",
        _ctx(
            request, parent,
            members=members,
            groups=[(p, PERIOD_NAMES[p], [s for s in steps if p in periods_of(s)]) for p in (MORNING, BEDTIME)],
            values=form_values or {"title": "", "periods": [MORNING], "icon": "", "icon_auto": "1",
                                   "member_ids": [str(m.id) for m in members if not m.is_parent]},
            icons=ROUTINE_ICONS,
            errors=errors or {},
            times=times or {"morning_from": household.morning_from, "morning_until": household.morning_until,
                            "bedtime_from": household.bedtime_from},
            time_errors=time_errors or {},
            notice=NOTICES.get(notice or ""),
        ),
        status_code=status_code,
    )


def _clean_step(
    db: Session, title: str, periods: list[str], member_ids: list[str], icon: str = "", icon_auto: str = "1",
    school_days_only: str = "",
) -> tuple[dict, dict, list[Member]]:
    """Returns values for the form, errors, and the people. values["period"] and values["icon"] are what to save.
    icon_auto is "1" until a parent picks a picture by hand: then the picture follows the step's name."""
    chosen = [p for p in (MORNING, BEDTIME) if p in periods]
    values = {"title": title.strip(), "periods": chosen, "member_ids": [v for v in member_ids if v],
              "period": BOTH if len(chosen) == 2 else (chosen[0] if chosen else None),
              "icon": suggest_icon(title) if icon_auto == "1" else icon, "icon_auto": icon_auto,
              "school_days_only": bool(school_days_only) and MORNING in chosen}
    errors = {}
    if not 1 <= len(values["title"]) <= 60:
        errors["title"] = "Enter the step (up to 60 characters)."
    if values["icon"] and values["icon"] not in ICON_CHOICES:
        errors["icon"] = "Pick a picture from the list."
    if not chosen:
        errors["period"] = "Pick morning, bedtime or both."
    people = []
    for v in values["member_ids"]:
        m = get_active_member(db, int(v)) if v.isdigit() else None
        if m is None:
            errors["member_ids"] = "Pick people from the list."
        elif m not in people:
            people.append(m)
    if not people and "member_ids" not in errors:
        errors["member_ids"] = "Pick who does this step."
    return values, errors, people


def _clean_form(db: Session, form) -> tuple[dict, dict, list[Member]]:
    return _clean_step(db, form.get("title", ""), form.getlist("periods"), form.getlist("member_ids"),
                       form.get("icon", ""), form.get("icon_auto", "1"), form.get("school_days_only", ""))


@router.get("/portal/routines")
def routines_page(request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    return _page(request, db, parent, notice=notice)


@router.post("/portal/routines/new")
async def step_create(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    form = await request.form()
    values, errors, people = _clean_form(db, form)
    if errors:
        return _page(request, db, parent, form_values=values, errors=errors, status_code=400)
    last = max((s.sort_order for s in all_steps(db)), default=-1)
    db.add(RoutineStep(household_id=parent.household_id, title=values["title"], period=values["period"],
                       icon=values["icon"], school_days_only=values["school_days_only"],
                       sort_order=last + 1, members=people))
    bump_version(db)
    db.commit()
    return after_add(request, "/portal/routines?notice=added")


@router.post("/portal/routines/times")
def times_save(
    request: Request,
    morning_from: str = Form("00:00"),
    morning_until: str = Form(""),
    bedtime_from: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    times = {"morning_from": morning_from.strip(), "morning_until": morning_until.strip(),
             "bedtime_from": bedtime_from.strip()}
    errors = {k: "Pick a time." for k, v in times.items() if not TIME_RE.match(v)}
    if not errors and times["morning_from"] >= times["morning_until"]:
        errors["morning_until"] = "Morning has to end after it starts."
    if not errors and times["morning_until"] >= times["bedtime_from"]:
        errors["bedtime_from"] = "Bedtime has to start after the morning ends."
    if errors:
        return _page(request, db, parent, times=times, time_errors=errors, status_code=400)
    household = get_household(db)
    household.morning_from = times["morning_from"]
    household.morning_until = times["morning_until"]
    household.bedtime_from = times["bedtime_from"]
    bump_version(db)
    db.commit()
    return redirect("/portal/routines?notice=saved")


def _step_or_404(db: Session, step_id: int) -> RoutineStep:
    step = db.get(RoutineStep, step_id)
    if step is None:
        raise HTTPException(404, "Not found")
    return step


@router.get("/portal/routines/{step_id}")
def step_edit_form(request: Request, step_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    step = _step_or_404(db, step_id)
    values = {"title": step.title, "periods": periods_of(step), "member_ids": [str(m.id) for m in step.members],
              "icon": step.icon, "icon_auto": "0", "school_days_only": step.school_days_only}
    return render(request, "portal/routine_form.html",
                  _ctx(request, parent, step=step, values=values, errors={}, members=active_members(db),
                       periods=PERIOD_NAMES, icons=ROUTINE_ICONS))


@router.post("/portal/routines/{step_id}")
async def step_update(request: Request, step_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    step = _step_or_404(db, step_id)
    form = await request.form()
    values, errors, people = _clean_form(db, form)
    if errors:
        return render(request, "portal/routine_form.html",
                      _ctx(request, parent, step=step, values=values, errors=errors, members=active_members(db),
                           periods=PERIOD_NAMES, icons=ROUTINE_ICONS),
                      status_code=400)
    step.title, step.period, step.icon, step.members = values["title"], values["period"], values["icon"], people
    step.school_days_only = values["school_days_only"]
    bump_version(db)
    db.commit()
    return redirect("/portal/routines?notice=saved")


@router.post("/portal/routines/{step_id}/remove")
def step_remove(step_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    db.delete(_step_or_404(db, step_id))
    bump_version(db)
    db.commit()
    return redirect("/portal/routines?notice=removed")
