"""Set up more: optional extras after the first-run setup, in the same big touch-friendly style.

A hub of tiles (school days off, two homes, starter chores, stars and pets, another parent),
each a short step that comes back to the hub when saved or skipped. A tile gets a tick once
it's done (household.setup_extras). Open from the All set screen, or later from Parents.
"""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import get_db, redirect, render, require_parent
from app.models import (
    ALT_WEEKENDS, COLORS, DAILY, HOME_PATTERNS, KID, PARENT, TWO_TWO_THREE, WEEK_ON_OFF, Chore, HomePlan, Member,
    SchoolCalendar,
)
from app.routes.portal import _clean_member_fields, _next_sort_order
from app.routes.school import _clean as clean_school, _load as load_school
from app.security import PasscodeError, set_passcode, validate_passcode
from app.services import active_members, bump_version, get_household

router = APIRouter()

TILES = [
    ("school", "🏫", "School days off", "Hide school routines on days off"),
    ("homes", "🏡", "Two homes", "Who's where, and pickups"),
    ("chores", "🧹", "Starter chores", "Jobs that earn stars or money"),
    ("stars", "⭐", "Stars and pets", "The family star jar"),
    ("parent", "👤", "Another parent", "Their own passcode"),
]

# Common chores to start with: (picture, name)
STARTER_CHORES = [
    ("🍽️", "Set the table"),
    ("🧽", "Clear the table"),
    ("🧺", "Put away laundry"),
    ("🧸", "Tidy your room"),
    ("🐾", "Feed the pet"),
    ("🌱", "Water the plants"),
    ("🗑️", "Take out the trash"),
    ("🎒", "Unpack your backpack"),
]
MONEY_CHOICES = ["0.25", "0.50", "1.00"]  # per chore, when chores also pay
JAR_GOALS = [50, 100, 200]

# Week on/off and 2-2-3 count their days from the start of the pattern; asking a parent
# "when do they next go to the second home?" is easier, so the start is worked back from it.
DAYS_BEFORE_FIRST_SWITCH = {WEEK_ON_OFF: 7, TWO_TWO_THREE: 2, ALT_WEEKENDS: 0}
SETUP_PATTERNS = {k: HOME_PATTERNS[k] for k in DAYS_BEFORE_FIRST_SWITCH}
HANDOFF_TIMES = [f"{h:02d}:{m:02d}" for h in range(6, 22) for m in (0, 30)]


def _kids(db: Session) -> list[Member]:
    return [m for m in active_members(db) if m.role == KID]


def _done(db: Session) -> set[str]:
    """Tiles finished here, plus anything already set up in Parents."""
    done = {t for t in get_household(db).setup_extras.split(",") if t}
    if db.scalar(select(SchoolCalendar.id).limit(1)):
        done.add("school")
    if db.scalar(select(HomePlan.member_id).where(HomePlan.enabled.is_(True)).limit(1)):
        done.add("homes")
    if db.scalar(select(Chore.id).where(Chore.active.is_(True)).limit(1)):
        done.add("chores")
    if sum(m.role == PARENT for m in active_members(db)) > 1:
        done.add("parent")
    return done


def _mark(db: Session, tile: str) -> None:
    household = get_household(db)
    household.setup_extras = ",".join(sorted({t for t in household.setup_extras.split(",") if t} | {tile}))


def _page(request, template: str, db: Session, status_code: int = 200, **context):
    household = get_household(db)
    return render(
        request,
        f"setup/{template}.html",
        {"step": "done", "step_no": 6, "steps": ["welcome", "family", "you", "kids", "routines", "weather", "done"],
         "household": household, "more": True, **context},
        status_code=status_code,
    )


def _clock(hhmm: str) -> str:
    h, m = map(int, hhmm.split(":"))
    return f"{(h - 1) % 12 + 1}:{m:02d} {'AM' if h < 12 else 'PM'}"


# ---------- The hub ----------


@router.get("/setup/more")
def hub(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    done = _done(db)
    tiles = [{"key": k, "icon": i, "name": n, "line": l, "done": k in done} for k, i, n, l in TILES]
    return _page(request, "more", db, tiles=tiles, kids=_kids(db))


# ---------- School days off ----------


@router.get("/setup/more/school")
def school_form(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    kids = _kids(db)
    return _page(request, "more_school", db, kids=kids,
                 values={"name": "", "url": "", "member_ids": [str(k.id) for k in kids]}, errors={})


@router.post("/setup/more/school")
async def school_save(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    values, errors, people = clean_school(db, await request.form())
    if errors:
        return _page(request, "more_school", db, kids=_kids(db), values=values, errors=errors, status_code=400)
    cal = SchoolCalendar(household_id=parent.household_id, name=values["name"], url=values["url"], members=people)
    db.add(cal)
    db.flush()
    load_school(request, db, cal)  # read it now, so a bad link shows up in Parents → School
    _mark(db, "school")
    bump_version(db)
    db.commit()
    return redirect("/setup/more")


# ---------- Two homes ----------


def _homes(request, db, values=None, errors=None, status_code=200):
    kids = _kids(db)
    if values is None:
        friday = date.today() + timedelta(days=(4 - date.today().weekday()) % 7 or 7)
        values = {"member_ids": [], "home1": "", "home2": "", "pattern": WEEK_ON_OFF,
                  "next_switch": friday.isoformat(), "handoff": "17:00"}
    return _page(request, "more_homes", db, status_code=status_code, kids=kids, values=values, errors=errors or {},
                 patterns=SETUP_PATTERNS, times=[(t, _clock(t)) for t in HANDOFF_TIMES])


@router.get("/setup/more/homes")
def homes_form(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    return _homes(request, db)


@router.post("/setup/more/homes")
async def homes_save(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    form = await request.form()
    values = {
        "member_ids": form.getlist("member_ids"),
        "home1": (form.get("home1") or "").strip(),
        "home2": (form.get("home2") or "").strip(),
        "pattern": form.get("pattern") or "",
        "next_switch": (form.get("next_switch") or "").strip(),
        "handoff": form.get("handoff") or "",
    }
    errors = {}
    kids = {str(k.id): k for k in _kids(db)}
    people = [kids[i] for i in values["member_ids"] if i in kids]
    if not people:
        errors["member_ids"] = "Pick who switches homes."
    for key in ("home1", "home2"):
        if not values[key]:
            errors[key] = "Name the home, like Mom's."
        elif len(values[key]) > 20:
            errors[key] = "Up to 20 characters."
    if values["pattern"] not in SETUP_PATTERNS:
        errors["pattern"] = "Pick how they switch."
    try:
        next_switch = date.fromisoformat(values["next_switch"])
    except ValueError:
        next_switch = None
        errors["next_switch"] = "Pick a date."
    if values["handoff"] not in HANDOFF_TIMES:
        errors["handoff"] = "Pick a time."
    if errors:
        return _homes(request, db, values, errors, status_code=400)

    start = next_switch - timedelta(days=DAYS_BEFORE_FIRST_SWITCH[values["pattern"]])
    for kid in people:
        plan = db.get(HomePlan, kid.id) or HomePlan(member_id=kid.id)
        plan.enabled = True
        plan.home1, plan.home2, plan.pattern = values["home1"], values["home2"], values["pattern"]
        plan.start, plan.handoff, plan.custom = start, values["handoff"], ""
        db.add(plan)
    _mark(db, "homes")
    bump_version(db)
    db.commit()
    return redirect("/setup/more")


# ---------- Starter chores ----------


@router.get("/setup/more/chores")
def chores_form(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    kids = _kids(db)
    if not kids:
        return redirect("/setup/more")
    have = {c.title for c in db.scalars(select(Chore).where(Chore.active.is_(True)))}
    chores = [{"key": str(i), "icon": icon, "title": title, "have": title in have}
              for i, (icon, title) in enumerate(STARTER_CHORES)]
    return _page(request, "more_chores", db, kids=kids, chores=chores, money=MONEY_CHOICES)


@router.post("/setup/more/chores")
async def chores_save(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    """Each ticked chore, every day, for every kid (each does their own). 1 star, plus money if picked."""
    form = await request.form()
    picked = set(form.getlist("chores"))
    pay = form.get("pay") or ""
    cents = round(float(pay) * 100) if pay in MONEY_CHOICES else 0
    kids = _kids(db)
    have = {c.title for c in db.scalars(select(Chore).where(Chore.active.is_(True)))}
    added = 0
    for i, (icon, title) in enumerate(STARTER_CHORES):
        if str(i) in picked and title not in have and kids:
            db.add(Chore(household_id=parent.household_id, title=title, reward_cents=cents, stars=1,
                         schedule=DAILY, weekdays="", due_date=None, assignees=list(kids)))
            added += 1
    if added:
        _mark(db, "chores")
        bump_version(db)
    db.commit()
    return redirect("/setup/more")


# ---------- Stars and pets ----------


@router.get("/setup/more/stars")
def stars_form(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    h = get_household(db)
    kids = _kids(db)
    return _page(request, "more_stars", db, kids=kids, goals=JAR_GOALS, errors={},
                 values={"stars_on": h.stars_on, "jar_goal": h.jar_goal if h.jar_goal in JAR_GOALS else JAR_GOALS[1],
                         "jar_reward": h.jar_reward, "kid_ids": [k.id for k in kids if k.show_chores]})


@router.post("/setup/more/stars")
async def stars_save(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    form = await request.form()
    stars_on, jar_goal, jar_reward = form.get("stars_on") or "", form.get("jar_goal") or "", form.get("jar_reward") or ""
    kids = _kids(db)
    kid_ids = {int(v) for v in form.getlist("kid_ids") if v.isdigit()}
    h = get_household(db)
    on = stars_on == "1"
    goal = int(jar_goal) if jar_goal.isdigit() else 0
    reward = jar_reward.strip()
    errors = {}
    if on and goal not in JAR_GOALS:
        errors["jar_goal"] = "Pick how many stars fill the jar."
    if on and not 1 <= len(reward) <= 60:
        errors["jar_reward"] = "Say what the family gets (up to 60 characters)."
    if errors:
        return _page(request, "more_stars", db, kids=kids, goals=JAR_GOALS, status_code=400,
                     values={"stars_on": on, "jar_goal": goal, "jar_reward": reward, "kid_ids": kid_ids}, errors=errors)
    h.stars_on = on
    if on:
        for kid in kids:
            kid.show_chores = kid.id in kid_ids
    if on:
        h.jar_goal, h.jar_reward = goal, reward
    _mark(db, "stars")
    bump_version(db)
    db.commit()
    return redirect("/setup/more")


# ---------- Another parent ----------


@router.get("/setup/more/parent")
def parent_form(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    taken = {m.color for m in active_members(db)}
    color = next((c for c, _ in COLORS if c not in taken), COLORS[0][0])
    return _page(request, "you", db, colors=COLORS, values={"color": color}, errors={})


@router.post("/setup/more/parent")
def parent_next(request: Request, name: str = Form(""), color: str = Form(""),
                parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    values, errors = _clean_member_fields(name, color)
    if errors:
        return _page(request, "you", db, colors=COLORS, values=values, errors=errors, status_code=400)
    return _page(request, "passcode", db, values=values, message=None)


@router.post("/setup/more/parent/save")
def parent_save(request: Request, name: str = Form(""), color: str = Form(""), passcode: str = Form(""),
                passcode_confirm: str = Form(""), parent: Member = Depends(require_parent),
                db: Session = Depends(get_db)):
    values, errors = _clean_member_fields(name, color)
    if errors:
        return _page(request, "you", db, colors=COLORS, values=values, errors=errors, status_code=400)
    try:
        code = validate_passcode(passcode, passcode_confirm)
    except PasscodeError as e:
        return _page(request, "passcode", db, values=values, message=str(e), status_code=400)
    other = Member(household_id=parent.household_id, name=values["name"], color=values["color"], role=PARENT,
                   sort_order=_next_sort_order(db))
    set_passcode(other, code)
    db.add(other)
    _mark(db, "parent")
    bump_version(db)
    db.commit()
    return redirect("/setup/more")
