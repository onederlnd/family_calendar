"""First-run setup: a few big, touch-friendly steps that walk a parent through setting up the family.

Welcome -> Family name -> You (name, color, passcode) -> Kids -> Routines -> Google -> School ->
Backups -> Weather -> All set. Google, School and Backups (app/routes/setup_steps.py) can be skipped.

Before the first parent exists anyone at the screen may run the first steps (it's a brand-new
box). Creating the parent unlocks the portal, and the later steps need that unlock. Every step
saves as it goes; household.setup_done stays False until "All set", so a power cut part way
through brings the family back to where they were.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.orm import Session

from app import clock_zone
from app.deps import get_db, is_https, redirect, render, require_parent
from app.models import AVATAR_IMAGES, AVATARS, BEDTIME, COLORS, KID, MORNING, PARENT, Member, RoutineStep
from app.routes.portal import _clean_member_fields, _login, _next_sort_order
from app.routines import all_steps
from app.security import SESSION_COOKIE, PasscodeError, end_session, set_passcode, start_session, validate_passcode
from app.services import active_members, active_parents, bump_version, get_household
from app.weather import WeatherError

router = APIRouter()

STEPS = ["welcome", "family", "you", "kids", "routines", "google", "school", "backups", "weather", "done"]
SETUP_IDLE_MINUTES = 20  # long enough to fetch the kids' birthdays from the other room

# Ready-made routine steps: (period, picture, name, ticked to start with, school days only)
STARTER_STEPS = [
    (MORNING, "🪥", "Brush teeth", True, False),
    (MORNING, "👕", "Get dressed", True, False),
    (MORNING, "🛏️", "Make bed", True, False),
    (MORNING, "🥣", "Eat breakfast", False, False),
    (MORNING, "🎒", "Pack backpack", False, True),
    (BEDTIME, "🛁", "Bath", False, False),
    (BEDTIME, "🩳", "Pajamas on", True, False),
    (BEDTIME, "🪥", "Brush teeth", True, False),
    (BEDTIME, "📖", "Read a story", True, False),
    (BEDTIME, "🌙", "Lights out", False, False),
]

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


def _page(request: Request, template: str, step: str, status_code: int = 200, **context):
    return render(
        request,
        f"setup/{template}.html",
        {"step": step, "step_no": STEPS.index(step), "steps": STEPS, "household": context.pop("household", None),
         **context},
        status_code=status_code,
    )


def _kids(db: Session) -> list[Member]:
    return [m for m in active_members(db) if m.role == KID]


def _started(db: Session):
    """Where to send someone who opens a first-run page after the first parent exists."""
    return redirect("/portal" if get_household(db).setup_done else "/setup/kids")


# ---------- Before there is a parent ----------


@router.get("/setup")
def welcome(request: Request, wifi: str = "", db: Session = Depends(get_db)):
    if active_parents(db):
        return _started(db)
    from app.routes import wifi as wifi_step  # (it builds on this module's _page)

    if not wifi and wifi_step.needs_wifi(request):
        return redirect("/setup/wifi")
    return _page(request, "welcome", "welcome", wifi_page=wifi_step.enabled(request))


@router.get("/setup/family")
def family_form(request: Request, db: Session = Depends(get_db)):
    if active_parents(db):
        return _started(db)
    household = get_household(db)
    # The name a new box starts with ("Our Family") is a placeholder, not an answer.
    name = "" if household.name == request.app.state.settings.household_name else household.name
    return _page(request, "family", "family", household=household, values={"household_name": name}, errors={},
                 clock=datetime.now(ZoneInfo(household.timezone)))


@router.post("/setup/family")
def family_save(request: Request, household_name: str = Form(""), db: Session = Depends(get_db)):
    if active_parents(db):
        return _started(db)
    household = get_household(db)
    name = household_name.strip()
    if not 1 <= len(name) <= 100:
        return _page(request, "family", "family", household=household, values={"household_name": name},
                     errors={"household_name": "Enter a family name."}, clock=datetime.now(ZoneInfo(household.timezone)),
                     status_code=400)
    household.name = name
    db.commit()
    return redirect("/setup/you")


def _you(request, db, values=None, errors=None, status_code=200):
    return _page(request, "you", "you", household=get_household(db), colors=COLORS,
                 values=values or {"color": COLORS[0][0]}, errors=errors or {}, status_code=status_code)


def _passcode(request, db, values, message=None, status_code=200):
    return _page(request, "passcode", "you", household=get_household(db), values=values, message=message,
                 status_code=status_code)


@router.get("/setup/you")
def you_form(request: Request, db: Session = Depends(get_db)):
    if active_parents(db):
        return _started(db)
    return _you(request, db)


@router.post("/setup/you")
def you_next(request: Request, name: str = Form(""), color: str = Form(""), db: Session = Depends(get_db)):
    """Name and color are fine: on to the passcode keypad (nothing is saved until the passcode is)."""
    if active_parents(db):
        return _started(db)
    values, errors = _clean_member_fields(name, color)
    if errors:
        return _you(request, db, values, errors, status_code=400)
    return _passcode(request, db, values)


@router.post("/setup")
def create_first_parent(
    request: Request,
    household_name: str = Form(""),
    name: str = Form(""),
    color: str = Form(""),
    passcode: str = Form(""),
    passcode_confirm: str = Form(""),
    wizard: str = Form(""),
    db: Session = Depends(get_db),
):
    """Creates the first parent and unlocks the portal. The setup steps send wizard=1 and go on to
    the kids; without it (scripts, older pages) this is the whole setup and lands in the portal."""
    if active_parents(db):
        return redirect("/portal")
    household = get_household(db)
    values, errors = _clean_member_fields(name, color)
    household_name = household_name.strip() or (household.name if wizard else "")
    if not 1 <= len(household_name) <= 100:
        errors["household_name"] = "Enter a family name."
    if errors:
        if "household_name" in errors:
            return _page(request, "family", "family", household=household, values={"household_name": household_name},
                         errors=errors, clock=datetime.now(ZoneInfo(household.timezone)), status_code=400)
        return _you(request, db, values, errors, status_code=400)
    try:
        code = validate_passcode(passcode, passcode_confirm)
    except PasscodeError as e:
        return _passcode(request, db, values, str(e), status_code=400)

    household.name = household_name
    parent = Member(household_id=household.id, name=values["name"], color=values["color"], role=PARENT, sort_order=0,
                    parents_intro_seen=True)  # they just set everything up
    set_passcode(parent, code)
    db.add(parent)
    if wizard:
        household.setup_done = False
    bump_version(db)
    db.commit()

    if not wizard:
        return _login(request, db, parent, "/portal?notice=welcome")
    token = start_session(db, parent, SETUP_IDLE_MINUTES)
    response = redirect("/setup/kids")
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict", secure=is_https(request))
    return response


# ---------- Kids ----------


def _kids_page(request, db, values=None, errors=None, status_code=200):
    this_year = date.today().year
    return _page(
        request, "kids", "kids", household=get_household(db), kids=_kids(db), colors=COLORS, avatars=AVATARS,
        avatar_images=AVATAR_IMAGES, months=MONTHS, years=list(range(this_year, this_year - 26, -1)),
        values=values or {"color": _free_color(db)}, errors=errors or {}, status_code=status_code,
    )


def _free_color(db: Session) -> str:
    """A color nobody has yet, so each kid starts with their own."""
    taken = {m.color for m in active_members(db)}
    return next((hex_ for hex_, _ in COLORS if hex_ not in taken), COLORS[0][0])


@router.get("/setup/kids")
def kids_page(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    return _kids_page(request, db)


@router.post("/setup/kids")
def kid_add(
    request: Request,
    name: str = Form(""),
    color: str = Form(""),
    avatar: str = Form(""),
    month: str = Form(""),
    day: str = Form(""),
    year: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    birthday, birthday_error = "", None
    if month or day or year:
        try:
            birthday = date(int(year), int(month), int(day)).isoformat()
        except ValueError:
            birthday_error = "Pick a month, day and year, or leave all three blank."
    values, errors = _clean_member_fields(name, color, avatar, birthday)
    values.update(month=month, day=day, year=year)
    if birthday_error:
        errors["birthday"] = birthday_error
    if errors:
        return _kids_page(request, db, values, errors, status_code=400)
    db.add(Member(
        household_id=parent.household_id, name=values["name"], color=values["color"], role=KID,
        sort_order=_next_sort_order(db), avatar=values["avatar"] or None,
        birthday=date.fromisoformat(birthday) if birthday else None,
    ))
    bump_version(db)
    db.commit()
    return redirect("/setup/kids")


@router.post("/setup/kids/{member_id}/remove")
def kid_remove(member_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    """Added by mistake during setup: nothing hangs off them yet, so they go completely."""
    kid = db.get(Member, member_id)
    if kid is not None and kid.role == KID and not get_household(db).setup_done:
        db.delete(kid)
        bump_version(db)
        db.commit()
    return redirect("/setup/kids")


# ---------- Routines ----------


@router.get("/setup/routines")
def routines_page(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    kids = _kids(db)
    if not kids:
        return redirect("/setup/google")
    existing = {(s.period, s.title) for s in all_steps(db)}
    starters = [
        {"key": f"{i}", "period": p, "icon": icon, "title": title,
         "on": (p, title) in existing or (on and not existing), "school": school}
        for i, (p, icon, title, on, school) in enumerate(STARTER_STEPS)
    ]
    return _page(request, "routines", "routines", household=get_household(db), kids=kids,
                 morning=[s for s in starters if s["period"] == MORNING],
                 bedtime=[s for s in starters if s["period"] == BEDTIME])


@router.post("/setup/routines")
async def routines_save(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    """Adds the ticked steps for every kid. Steps already there (from going Back) aren't doubled."""
    picked = set((await request.form()).getlist("steps"))
    kids = _kids(db)
    steps = all_steps(db)
    existing = {(s.period, s.title) for s in steps}
    order = max((s.sort_order for s in steps), default=-1)
    for i, (period, icon, title, _on, school) in enumerate(STARTER_STEPS):
        if str(i) in picked and (period, title) not in existing and kids:
            order += 1
            db.add(RoutineStep(household_id=parent.household_id, title=title, period=period, icon=icon,
                               school_days_only=school, sort_order=order, members=kids))
    bump_version(db)
    db.commit()
    return redirect("/setup/google")


# ---------- Weather ----------


def _weather(request, db, query="", places=None, error=None, status_code=200):
    return _page(request, "weather", "weather", household=get_household(db), query=query, places=places,
                 error=error, status_code=status_code)


@router.get("/setup/weather")
def weather_page(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    return _weather(request, db)


@router.post("/setup/weather/search")
def weather_search(request: Request, q: str = Form(""), parent: Member = Depends(require_parent),
                   db: Session = Depends(get_db)):
    q = q.strip()[:80]
    if len(q) < 2:
        return _weather(request, db, q, error="Type your town or city.", status_code=400)
    try:
        places = request.app.state.weather.search(q)
    except WeatherError as e:
        return _weather(request, db, q, error=str(e), status_code=502)
    if not places:
        return _weather(request, db, q, places=[], error=f"No places called \"{q}\". Try a nearby city.")
    return _weather(request, db, q, places=places)


@router.post("/setup/weather")
def weather_save(request: Request, place: str = Form(""), units: str = Form("F"),
                 parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    h = get_household(db)
    try:
        label, lat, lon, zone = clock_zone.parse_place(place)
    except ValueError:
        return _weather(request, db, error="Pick your town from the list.", status_code=400)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or not label.strip():
        return _weather(request, db, error="Pick your town from the list.", status_code=400)
    h.weather_place, h.weather_lat, h.weather_lon = label.strip()[:120], lat, lon
    h.weather_units = "C" if units == "C" else "F"
    clock_zone.from_town(request.app.state.settings, h, zone)
    bump_version(db)
    db.commit()
    return redirect("/setup/done")


# ---------- All set ----------


@router.get("/setup/done")
def done_page(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    return _page(request, "done", "done", household=get_household(db), parent=parent, kids=_kids(db),
                 steps_count=len(all_steps(db)))


@router.post("/setup/done")
def finish(request: Request, more: str = Form(""), parent: Member = Depends(require_parent),
           db: Session = Depends(get_db)):
    """The basics are done. Either go on to the optional extras (still unlocked), or lock the
    portal (the wall is for everyone) and show the wall."""
    household = get_household(db)
    household.setup_done = True
    bump_version(db)
    if more:
        db.commit()
        return redirect("/setup/more")
    end_session(db, request.cookies.get(SESSION_COOKIE))
    db.commit()
    response = redirect("/")
    response.delete_cookie(SESSION_COOKIE)
    return response
