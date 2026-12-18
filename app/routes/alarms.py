"""Alarms and quick timers: the ⏰ circle on the wall, its pop-up, ringing, and the alarm form.

Anyone at the wall can start or stop a quick timer and answer a ringing alarm. Setting alarms is
for parents (behind the Parents passcode)."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import alarms as al
from app.deps import get_db, redirect, render, require_parent, safe_next
from app.models import Alarm, AlarmTimer, Member
from app.security import SESSION_COOKIE, get_active_session
from app.services import active_members, get_household

router = APIRouter()


def _now(db: Session) -> datetime:
    return datetime.now(ZoneInfo(get_household(db).timezone))


def _is_parent(request: Request, db: Session) -> bool:
    return get_active_session(db, request.cookies.get(SESSION_COOKIE)) is not None


def _ring_key(r: dict) -> str:
    """The same ring has the same key on every check, so the wall never rings it twice."""
    return f"{r['kind']}-{r['id']}-{r['started'].isoformat()}"  # a snooze rings anew


@router.get("/api/alarms")
def alarms_now(request: Request, db: Session = Depends(get_db)):
    """What the ⏰ circle shows, and what's ringing (with the takeover's HTML). The wall asks
    every few seconds."""
    now = _now(db)
    p = al.plan(db, now)
    if p.ringing:
        circle = {"state": "ring", "text": "Now!"}
    elif p.timers:
        circle = {"state": "timer", "text": "", "ends": int(p.timers[0].ends_at.timestamp() * 1000)}
    elif p.next_alarm:
        circle = {"state": "next", "text": al.clock(p.next_alarm[0].strftime("%H:%M"))[:-3]}
    else:
        circle = {"state": "off", "text": "Off"}
    ring = None
    if p.ringing:
        r = p.ringing[0]
        html = request.app.state.templates.get_template("alarms/_ring.html").render(
            r=r, now=now, time=al.clock(r["at"].strftime("%H:%M"))[:-3], words=al.ring_words(r["alarm"]) if r["kind"] == "alarm" else "⏱ Time's up!",
            pet=al.pet_line(r["alarm"]) if r["kind"] == "alarm" else "")
        sound = r["alarm"].sound if r["kind"] == "alarm" else "bells"
        ring = {"key": _ring_key(r), "kind": r["kind"], "id": r["id"], "sound": sound, "html": html,
                "until": int((r["started"] + al.RING_FOR).timestamp() * 1000)}
    return {"circle": circle, "ring": ring}


@router.get("/alarms/panel")
def alarms_panel(request: Request, db: Session = Depends(get_db)):
    """The inside of the alarm pop-up: every alarm, the running timers, and quick timers."""
    now = _now(db)
    p = al.plan(db, now)
    rows = []
    for a in db.query(Alarm).order_by(Alarm.at, Alarm.id):
        sub = al.days_text(a)
        if a.enabled and a.skip_on and a.skip_on >= now.date():
            sub += " · skipping " + ("today" if a.skip_on == now.date() else a.skip_on.strftime("%a"))
        rows.append({"alarm": a, "time": al.clock(a.at), "sub": sub})
    return render(request, "alarms/_panel.html", {
        "rows": rows, "timers": [{"t": t, "ends": int(t.ends_at.timestamp() * 1000)} for t in p.timers],
        "quick": al.QUICK_MINUTES, "parent": _is_parent(request, db),
    })


@router.get("/portal/alarms")
def alarms_page(request: Request, next: str = "/", parent: Member = Depends(require_parent),
                db: Session = Depends(get_db)):
    """Parents → Alarms: the same list as the pop-up, as a page (where a locked wall is sent)."""
    return render(request, "alarms/page.html", {"household": get_household(db), "next": safe_next(next)})


# ---------- Anyone at the wall ----------

@router.post("/alarms/timer")
async def start_timer(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    try:
        minutes = int(form.get("minutes") or 0)
    except ValueError:
        minutes = 0
    if not 1 <= minutes <= 120:
        raise HTTPException(400, "Pick a timer from 1 to 120 minutes.")
    now = _now(db)
    db.add(AlarmTimer(minutes=minutes, ends_at=now + timedelta(minutes=minutes)))
    db.commit()
    return JSONResponse({"ok": True})


@router.post("/alarms/timer/{timer_id}/stop")
def stop_timer(timer_id: int, db: Session = Depends(get_db)):
    timer = db.get(AlarmTimer, timer_id)
    if timer is None:
        raise HTTPException(404, "No such timer")
    timer.stopped = True
    db.commit()
    return JSONResponse({"ok": True})


@router.post("/alarms/{alarm_id}/up")
def im_up(alarm_id: int, db: Session = Depends(get_db)):
    """ "I'm Up!": the alarm is done for today. With one kid, their page opens next."""
    alarm = _alarm_or_404(db, alarm_id)
    al.handle(alarm, _now(db))
    db.commit()
    kids = [m for m in alarm.members if not m.is_parent]
    return JSONResponse({"ok": True, "go": f"/people/{kids[0].id}" if len(kids) == 1 else ""})


@router.post("/alarms/{alarm_id}/snooze")
def snooze(alarm_id: int, db: Session = Depends(get_db)):
    alarm = _alarm_or_404(db, alarm_id)
    al.snooze(alarm, _now(db))
    db.commit()
    return JSONResponse({"ok": True})


# ---------- Parents ----------

def _alarm_or_404(db: Session, alarm_id: int) -> Alarm:
    alarm = db.get(Alarm, alarm_id)
    if alarm is None:
        raise HTTPException(404, "No such alarm")
    return alarm


@router.post("/portal/alarms/{alarm_id}/toggle")
async def toggle(request: Request, alarm_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    alarm = _alarm_or_404(db, alarm_id)
    alarm.enabled = not alarm.enabled
    alarm.skip_on = None
    db.commit()
    return JSONResponse({"ok": True, "enabled": alarm.enabled})


@router.post("/portal/alarms/{alarm_id}/skip")
async def skip_next(request: Request, alarm_id: int, parent: Member = Depends(require_parent),
                    db: Session = Depends(get_db)):
    """Skip the next time it rings (tap again to undo)."""
    alarm = _alarm_or_404(db, alarm_id)
    now = _now(db)
    if alarm.skip_on and alarm.skip_on >= now.date():
        alarm.skip_on = None
    else:
        alarm.skip_on = None
        nxt = [t for t in al.occurrences(db, alarm, now.date(), al.LOOK_AHEAD, now.tzinfo) if t > now]
        alarm.skip_on = nxt[0].date() if nxt else None
    db.commit()
    form = await request.form()
    if form.get("next"):
        return redirect(safe_next(form.get("next")))
    return JSONResponse({"ok": True, "skip_on": alarm.skip_on.isoformat() if alarm.skip_on else ""})


def _form_page(request: Request, db: Session, alarm: Alarm | None, values: dict, errors: dict, next_url: str,
               status: int = 200):
    kids_first = sorted(active_members(db), key=lambda m: (m.is_parent, m.sort_order, m.id))
    return render(request, "alarms/form.html", {
        "household": get_household(db), "alarm": alarm, "v": values, "errors": errors, "people": kids_first,
        "names": al.NAMES, "days": al.DAYS, "weekdays": al.WEEKDAYS, "sounds": al.SOUNDS, "next": next_url,
    }, status_code=status)


def _values(alarm: Alarm | None, today: date) -> dict:
    if alarm is None:
        return {"hour": 6, "minute": 45, "pm": False, "icon": "☀️", "name": "Wake Up!", "days": "school",
                "picked": [], "once_on": today + timedelta(days=1), "member_ids": [], "sound": "rooster"}
    h, m = map(int, alarm.at.split(":"))
    custom = alarm.days not in dict(al.DAYS)
    return {"hour": (h % 12) or 12, "minute": m, "pm": h >= 12, "icon": alarm.icon, "name": alarm.name,
            "days": "custom" if custom else alarm.days, "picked": alarm.days.split(",") if custom else [],
            "once_on": alarm.once_on or today + timedelta(days=1), "member_ids": [x.id for x in alarm.members],
            "sound": alarm.sound}


@router.get("/portal/alarms/new")
def new_alarm(request: Request, next: str = "/", parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    return _form_page(request, db, None, _values(None, _now(db).date()), {}, safe_next(next))


@router.get("/portal/alarms/{alarm_id}/edit")
def edit_alarm(request: Request, alarm_id: int, next: str = "/", parent: Member = Depends(require_parent),
               db: Session = Depends(get_db)):
    alarm = _alarm_or_404(db, alarm_id)
    return _form_page(request, db, alarm, _values(alarm, _now(db).date()), {}, safe_next(next))


def _read(form, db: Session, today: date) -> tuple[dict, dict]:
    v, errors = {}, {}
    try:
        hour, minute = int(form.get("hour") or 0), int(form.get("minute") or 0)
    except ValueError:
        hour, minute = 0, -1
    if not (1 <= hour <= 12 and 0 <= minute <= 59):
        errors["time"] = "Pick a time."
    v.update(hour=hour, minute=minute, pm=form.get("ampm") == "pm")
    pick = form.get("pick") or "other"
    if pick != "other" and "|" in pick and tuple(pick.split("|", 1)) in al.NAMES:
        v["icon"], v["name"] = pick.split("|", 1)
    else:
        v["icon"], v["name"] = "⏰", (form.get("other") or "").strip()[:60]
    if not v["name"]:
        errors["name"] = "Give the alarm a name."
    v["days"] = form.get("days") or "every"
    v["picked"] = [d for d in form.getlist("weekday") if d in {str(i) for i in range(7)}]
    v["once_on"] = today + timedelta(days=1)
    if v["days"] == "once":
        try:
            v["once_on"] = date.fromisoformat(form.get("once_on") or "")
        except ValueError:
            errors["days"] = "Pick the day."
    elif v["days"] == "custom" and not v["picked"]:
        errors["days"] = "Pick at least one day."
    elif v["days"] not in {"custom"} | set(dict(al.DAYS)):
        errors["days"] = "Pick the days."
    people = {str(m.id): m for m in active_members(db)}
    v["member_ids"] = [int(i) for i in form.getlist("member_ids") if i in people]
    v["sound"] = form.get("sound") if form.get("sound") in al.SOUND_KEYS else "rooster"
    return v, errors


def _save(alarm: Alarm, v: dict, db: Session) -> None:
    h = v["hour"] % 12 + (12 if v["pm"] else 0)
    alarm.at = f"{h:02d}:{v['minute']:02d}"
    alarm.icon, alarm.name, alarm.sound = v["icon"], v["name"], v["sound"]
    alarm.days = ",".join(sorted(v["picked"])) if v["days"] == "custom" else v["days"]
    alarm.once_on = v["once_on"] if v["days"] == "once" else None
    alarm.members = [db.get(Member, i) for i in v["member_ids"]]
    alarm.enabled = True
    alarm.handled_on = None
    alarm.snooze_until = None


@router.post("/portal/alarms/new")
async def create_alarm(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    form = await request.form()
    v, errors = _read(form, db, _now(db).date())
    next_url = safe_next(form.get("next"))
    if errors:
        return _form_page(request, db, None, v, errors, next_url, status=400)
    alarm = Alarm(at="00:00", name="")
    _save(alarm, v, db)
    db.add(alarm)
    db.commit()
    return redirect(next_url)


@router.post("/portal/alarms/{alarm_id}/edit")
async def update_alarm(request: Request, alarm_id: int, parent: Member = Depends(require_parent),
                       db: Session = Depends(get_db)):
    alarm = _alarm_or_404(db, alarm_id)
    form = await request.form()
    v, errors = _read(form, db, _now(db).date())
    next_url = safe_next(form.get("next"))
    if errors:
        return _form_page(request, db, alarm, v, errors, next_url, status=400)
    _save(alarm, v, db)
    db.commit()
    return redirect(next_url)


@router.post("/portal/alarms/{alarm_id}/delete")
async def delete_alarm(request: Request, alarm_id: int, parent: Member = Depends(require_parent),
                       db: Session = Depends(get_db)):
    alarm = _alarm_or_404(db, alarm_id)
    form = await request.form()
    db.delete(alarm)
    db.commit()
    return redirect(safe_next(form.get("next")))
