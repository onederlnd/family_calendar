"""Routines (Morning, Bedtime and any the family adds): ticking steps on the wall, and setting them up in the portal."""

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import after_add, get_db, redirect, render, require_parent, safe_next
from app.models import BEDTIME, BOTH, MORNING, Member, Routine, RoutineStep
from app.routines import (BUILT_IN_ICONS, DAY_CHOICES, ICON_CHOICES, PERIOD_NAMES, ROUTINE_ICONS, ROUTINE_PICTURES,
                          WEEKDAYS, all_steps, custom_routines, days_text, periods_of, routine_by_key, suggest_icon,
                          toggle)
from app.services import active_members, bump_version, get_active_member, get_household

router = APIRouter()

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
NOTICES = {"saved": ("Saved.", "ok"), "added": ("Step added.", "ok"), "removed": ("Step removed.", "ok"),
           "routine_added": ("Routine added.", "ok"), "routine_removed": ("Routine removed.", "ok")}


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


def _clock(hhmm: str) -> str:
    h, m = map(int, hhmm.split(":"))
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def routine_list(db: Session) -> list[dict]:
    """Every routine for the portal, built-in first: key, name, icon, when it shows, its steps."""
    h = get_household(db)
    steps = all_steps(db)
    out = [
        {"key": MORNING, "name": "Morning", "icon": BUILT_IN_ICONS[MORNING], "built_in": True,
         "when": f"{_clock(h.morning_from)} to {_clock(h.morning_until)}"},
        {"key": BEDTIME, "name": "Bedtime", "icon": BUILT_IN_ICONS[BEDTIME], "built_in": True,
         "when": f"From {_clock(h.bedtime_from)}"},
    ]
    for r in custom_routines(db):
        out.append({"key": r.key, "name": r.name, "icon": r.icon or "✅", "built_in": False, "routine": r,
                    "when": f"{_clock(r.from_time)} to {_clock(r.until_time)} · {days_text(r.days)}"})
    for r in out:
        r["steps"] = [s for s in steps if r["key"] in periods_of(s)]
    return out


def _new_routine_values(members) -> dict:
    return {"name": "", "icon": ROUTINE_PICTURES[0], "start": "empty", "from_time": "15:30", "until_time": "17:30",
            "days": "school", "picked_days": [], "member_ids": [str(m.id) for m in members if not m.is_parent]}


def _page(request, db, parent, *, routine_values=None, routine_errors=None, notice=None, status_code=200):
    members = active_members(db)
    routines = routine_list(db)
    for r in routines:
        # Columns of the grid: the kids, plus any grown-up who has a step in this routine.
        r["cols"] = [m for m in members if not m.is_parent or any(m in s.members for s in r["steps"])] or members
    return render(
        request,
        "portal/routines.html",
        _ctx(
            request, parent,
            members=members,
            routines=routines,
            values=routine_values or _new_routine_values(members),
            errors=routine_errors or {},
            pictures=ROUTINE_PICTURES,
            day_choices=DAY_CHOICES,
            weekdays=WEEKDAYS,
            notice=NOTICES.get(notice or ""),
        ),
        status_code=status_code,
    )


def _routine_keys(db: Session) -> list[str]:
    return [MORNING, BEDTIME] + [r.key for r in custom_routines(db)]


def _clean_step(
    db: Session, title: str, periods: list[str], member_ids: list[str], icon: str = "", icon_auto: str = "1",
    school_days_only: str = "",
) -> tuple[dict, dict, list[Member]]:
    """Returns values for the form, errors, and the people. values["period"] and values["icon"] are what to save.
    icon_auto is "1" until a parent picks a picture by hand: then the picture follows the step's name."""
    chosen = [p for p in _routine_keys(db) if p in periods]
    if chosen == [MORNING, BEDTIME]:
        period = BOTH
    else:
        period = chosen[0] if len(chosen) == 1 else None
    values = {"title": title.strip(), "periods": chosen, "member_ids": [v for v in member_ids if v],
              "period": period,
              "icon": suggest_icon(title) if icon_auto == "1" else icon, "icon_auto": icon_auto,
              "school_days_only": bool(school_days_only) and chosen != [BEDTIME]}
    errors = {}
    if not 1 <= len(values["title"]) <= 60:
        errors["title"] = "Enter the step (up to 60 characters)."
    if values["icon"] and values["icon"] not in ICON_CHOICES:
        errors["icon"] = "Pick a picture from the list."
    if not chosen:
        errors["period"] = "Pick morning, bedtime or both." if len(_routine_keys(db)) == 2 else "Pick a routine."
    elif period is None:
        errors["period"] = "A step can be in Morning and Bedtime together, or in one routine."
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


def _step_page(request, db, parent, *, step=None, values, errors, status_code=200):
    return render(request, "portal/routine_form.html",
                  _ctx(request, parent, step=step, values=values, errors=errors, members=active_members(db),
                       routines=routine_list(db), icons=ROUTINE_ICONS),
                  status_code=status_code)


@router.get("/portal/routines")
def routines_page(request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    return _page(request, db, parent, notice=notice)


@router.get("/portal/routines/new")
def step_new_form(request: Request, routine: str = MORNING, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    members = active_members(db)
    key = routine if routine in _routine_keys(db) else MORNING
    values = {"title": "", "periods": [key], "icon": "", "icon_auto": "1",
              "member_ids": [str(m.id) for m in members if not m.is_parent]}
    return _step_page(request, db, parent, values=values, errors={})


@router.post("/portal/routines/new")
async def step_create(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    form = await request.form()
    values, errors, people = _clean_form(db, form)
    if errors:
        return _step_page(request, db, parent, values=values, errors=errors, status_code=400)
    last = max((s.sort_order for s in all_steps(db)), default=-1)
    db.add(RoutineStep(household_id=parent.household_id, title=values["title"], period=values["period"],
                       icon=values["icon"], school_days_only=values["school_days_only"],
                       sort_order=last + 1, members=people))
    bump_version(db)
    db.commit()
    first = values["period"] if values["period"] != BOTH else MORNING
    return after_add(request, f"/portal/routines?notice=added#{first}")


# --- Routines themselves: Morning and Bedtime's times, and the ones the family adds.


def _clean_days(days: str, picked: list[str]) -> str:
    if days in ("school", "every", "weekends"):
        return days
    return "".join(sorted({d for d in picked if d in "0123456" and len(d) == 1}))


def _clean_routine(db: Session, form) -> tuple[dict, dict]:
    values = {"name": form.get("name", "").strip(), "icon": form.get("icon", ""), "start": form.get("start", "empty"),
              "from_time": form.get("from_time", "").strip(), "until_time": form.get("until_time", "").strip(),
              "days": form.get("days", "every"), "picked_days": form.getlist("picked_days"),
              "member_ids": [v for v in form.getlist("member_ids") if v]}
    errors = {}
    if not 1 <= len(values["name"]) <= 30:
        errors["name"] = "Give it a name (up to 30 characters)."
    elif values["name"].lower() in ("morning", "bedtime"):
        errors["name"] = "Morning and Bedtime are already here. Pick another name."
    if values["icon"] not in ROUTINE_PICTURES:
        errors["icon"] = "Pick a picture."
    for k in ("from_time", "until_time"):
        if not TIME_RE.match(values[k]):
            errors[k] = "Pick a time."
    if "from_time" not in errors and "until_time" not in errors and values["from_time"] >= values["until_time"]:
        errors["until_time"] = "It has to end after it starts."
    values["days_value"] = _clean_days(values["days"], values["picked_days"])
    if not values["days_value"]:
        errors["days"] = "Pick at least one day."
    return values, errors


@router.post("/portal/routines/add-routine")
async def routine_create(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    form = await request.form()
    values, errors = _clean_routine(db, form)
    people = [m for m in active_members(db) if str(m.id) in values["member_ids"]]
    if errors:
        return _page(request, db, parent, routine_values=values, routine_errors=errors, status_code=400)
    last = max((r.sort_order for r in custom_routines(db)), default=-1)
    routine = Routine(household_id=parent.household_id, name=values["name"], icon=values["icon"],
                      from_time=values["from_time"], until_time=values["until_time"], days=values["days_value"],
                      sort_order=last + 1)
    db.add(routine)
    db.flush()
    if values["start"] in (MORNING, BEDTIME) and people:
        order = max((s.sort_order for s in all_steps(db)), default=-1)
        for s in all_steps(db):
            if values["start"] in periods_of(s):
                order += 1
                db.add(RoutineStep(household_id=parent.household_id, title=s.title, period=routine.key, icon=s.icon,
                                   sort_order=order, members=[m for m in people if m in s.members] or list(people)))
    bump_version(db)
    db.commit()
    return redirect(f"/portal/routines?notice=routine_added#{routine.key}")


def _settings_page(request, db, parent, key, *, values=None, errors=None, status_code=200):
    h = get_household(db)
    routine = routine_by_key(db, key)
    if key not in (MORNING, BEDTIME) and routine is None:
        raise HTTPException(404, "Not found")
    if values is None:
        if routine is not None:
            days = routine.days
            values = {"name": routine.name, "icon": routine.icon, "from_time": routine.from_time,
                      "until_time": routine.until_time,
                      "days": days if days in ("school", "every", "weekends") else "pick",
                      "picked_days": list(days) if days not in ("school", "every", "weekends") else []}
        else:
            values = {"morning_from": h.morning_from, "morning_until": h.morning_until, "bedtime_from": h.bedtime_from}
    return render(request, "portal/routine_settings.html",
                  _ctx(request, parent, key=key, routine=routine, name=PERIOD_NAMES.get(key) or routine.name,
                       values=values, errors=errors or {}, pictures=ROUTINE_PICTURES, day_choices=DAY_CHOICES,
                       weekdays=WEEKDAYS, steps=sum(1 for s in all_steps(db) if key in periods_of(s))),
                  status_code=status_code)


@router.get("/portal/routines/settings/{key}")
def routine_settings(request: Request, key: str, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    return _settings_page(request, db, parent, key)


@router.post("/portal/routines/settings/{key}")
async def routine_settings_save(request: Request, key: str, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    routine = routine_by_key(db, key)
    if routine is None:
        raise HTTPException(404, "Not found")
    form = await request.form()
    values, errors = _clean_routine(db, form)
    if errors:
        return _settings_page(request, db, parent, key, values=values, errors=errors, status_code=400)
    routine.name, routine.icon = values["name"], values["icon"]
    routine.from_time, routine.until_time, routine.days = values["from_time"], values["until_time"], values["days_value"]
    bump_version(db)
    db.commit()
    return redirect(f"/portal/routines?notice=saved#{key}")


@router.post("/portal/routines/settings/{key}/remove")
def routine_remove(key: str, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    routine = routine_by_key(db, key)
    if routine is None:
        raise HTTPException(404, "Not found")
    for s in db.scalars(select(RoutineStep).where(RoutineStep.period == key)):
        db.delete(s)
    db.delete(routine)
    bump_version(db)
    db.commit()
    return redirect("/portal/routines?notice=routine_removed")


@router.post("/portal/routines/times")
def times_save(
    request: Request,
    morning_from: str = Form("00:00"),
    morning_until: str = Form(""),
    bedtime_from: str = Form(""),
    back: str = Form(""),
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
    key = back if back in (MORNING, BEDTIME) else MORNING
    if errors:
        return _settings_page(request, db, parent, key, values=times, errors=errors, status_code=400)
    household = get_household(db)
    household.morning_from = times["morning_from"]
    household.morning_until = times["morning_until"]
    household.bedtime_from = times["bedtime_from"]
    bump_version(db)
    db.commit()
    return redirect(f"/portal/routines?notice=saved#{key}")


# --- The who-does-what grid: tap a box to give a step to a kid or take it away; drag to reorder.


@router.post("/portal/routines/order")
async def steps_reorder(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    form = await request.form()
    ids = [int(v) for v in form.get("ids", "").split(",") if v.strip().isdigit()]
    steps = {s.id: s for s in all_steps(db)}
    picked = [steps[i] for i in ids if i in steps]
    # The steps moved take the places they held, in their new order; the rest keep theirs.
    slots = sorted(s.sort_order for s in picked)
    if len(set(slots)) < len(slots):  # old steps can share an order number: spread everything out first
        for n, s in enumerate(all_steps(db)):
            s.sort_order = n * 10
        slots = sorted(s.sort_order for s in picked)
    for s, slot in zip(picked, slots):
        s.sort_order = slot
    bump_version(db)
    db.commit()
    if "json" in request.headers.get("accept", ""):
        return JSONResponse({"ok": True})
    return redirect("/portal/routines?notice=saved")


def _step_or_404(db: Session, step_id: int) -> RoutineStep:
    step = db.get(RoutineStep, step_id)
    if step is None:
        raise HTTPException(404, "Not found")
    return step


@router.post("/portal/routines/{step_id}/who")
def step_who(request: Request, step_id: int, member_id: str = Form(""), back: str = Form(""),
             parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    step = _step_or_404(db, step_id)
    member = get_active_member(db, int(member_id)) if member_id.isdigit() else None
    if member is None:
        raise HTTPException(400, "Pick someone")
    on = member not in step.members
    step.members = [*step.members, member] if on else [m for m in step.members if m.id != member.id]
    bump_version(db)
    db.commit()
    if "json" in request.headers.get("accept", ""):
        return JSONResponse({"on": on, "count": len(step.members)})
    return redirect(f"/portal/routines#{back}" if back else "/portal/routines")


@router.get("/portal/routines/{step_id}")
def step_edit_form(request: Request, step_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    step = _step_or_404(db, step_id)
    values = {"title": step.title, "periods": periods_of(step), "member_ids": [str(m.id) for m in step.members],
              "icon": step.icon, "icon_auto": "0", "school_days_only": step.school_days_only}
    return _step_page(request, db, parent, step=step, values=values, errors={})


@router.post("/portal/routines/{step_id}")
async def step_update(request: Request, step_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    step = _step_or_404(db, step_id)
    form = await request.form()
    values, errors, people = _clean_form(db, form)
    if errors:
        return _step_page(request, db, parent, step=step, values=values, errors=errors, status_code=400)
    step.title, step.period, step.icon, step.members = values["title"], values["period"], values["icon"], people
    step.school_days_only = values["school_days_only"]
    bump_version(db)
    db.commit()
    first = step.period if step.period != BOTH else MORNING
    return redirect(f"/portal/routines?notice=saved#{first}")


@router.post("/portal/routines/{step_id}/remove")
def step_remove(step_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    step = _step_or_404(db, step_id)
    first = step.period if step.period != BOTH else MORNING
    db.delete(step)
    bump_version(db)
    db.commit()
    return redirect(f"/portal/routines?notice=removed#{first}")
