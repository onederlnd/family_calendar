"""Parent portal: chores, approvals, balances, payouts and savings goals."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.chores import WEEKDAYS, approve, balance, balances, fmt_money, parse_money, pending_approvals, schedule_text, send_back
from app.deps import after_add, get_db, redirect, render, require_parent
from app.models import (
    ADJUSTMENT,
    BONUS,
    DAILY,
    TODO,
    ONCE,
    PAYOUT,
    WEEKLY,
    Chore,
    ChoreInstance,
    LedgerEntry,
    Member,
    SavingsGoal,
)
from app.services import active_members, bump_version, get_active_member, get_household
from app.stars import jar, start_new_jar

router = APIRouter()

NOTICES = {
    "chore_added": ("Chore added.", "ok"),
    "chore_saved": ("Chore saved.", "ok"),
    "chore_removed": ("Chore removed.", "ok"),
    "approved": ("Approved.", "ok"),
    "approved_all": ("All approved.", "ok"),
    "sent_back": ("Sent back to the chore list.", "ok"),
    "recorded": ("Recorded.", "ok"),
    "goal_saved": ("Savings goal saved.", "ok"),
    "goal_removed": ("Savings goal removed.", "ok"),
    "stars_saved": ("Saved.", "ok"),
    "new_jar": ("A new family jar has started. Have fun!", "ok"),
}

MAX_CHORE_STARS = 10


def _ctx(request: Request, parent: Member, **extra) -> dict:
    return {"parent": parent, "idle_seconds": request.state.idle_seconds, **extra}


def _today(db: Session) -> date:
    return datetime.now(ZoneInfo(get_household(db).timezone)).date()


# ---------- Chores list and approvals ----------


@router.get("/portal/chores")
def chores_home(
    request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    chores = list(db.scalars(select(Chore).where(Chore.active.is_(True)).order_by(Chore.title)))
    return render(
        request,
        "portal/chores.html",
        _ctx(
            request,
            parent,
            chores=chores,
            pending=pending_approvals(db),
            schedule_text=schedule_text,
            notice=NOTICES.get(notice or ""),
            household=get_household(db),
            jar=_jar(db),
            star_errors={},
        ),
    )


def _jar(db: Session) -> dict:
    return jar(db, get_household(db), [m for m in active_members(db) if not m.is_parent])


# ---------- Stars and the family jar ----------


@router.post("/portal/stars")
def stars_save(
    request: Request,
    stars_on: str = Form(""),
    star_sound: str = Form(""),
    shop_closed_bedtime: str = Form(""),
    shop_closed_school_mornings: str = Form(""),
    jar_goal: str = Form(""),
    jar_reward: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    household = get_household(db)
    errors = {}
    goal = int(jar_goal) if jar_goal.strip().isdigit() else 0
    if not 10 <= goal <= 5000:
        errors["jar_goal"] = "Pick a number of stars from 10 to 5000."
    reward = jar_reward.strip()
    if not 1 <= len(reward) <= 60:
        errors["jar_reward"] = "Say what the family gets (up to 60 characters)."
    if errors:
        chores = list(db.scalars(select(Chore).where(Chore.active.is_(True)).order_by(Chore.title)))
        return render(request, "portal/chores.html", _ctx(
            request, parent, chores=chores, pending=pending_approvals(db), schedule_text=schedule_text,
            notice=None, household=household, jar=_jar(db), star_errors=errors,
            star_values={"jar_goal": jar_goal, "jar_reward": jar_reward},
        ), status_code=400)
    household.stars_on = bool(stars_on)
    household.star_sound = bool(star_sound)
    household.shop_closed_bedtime = bool(shop_closed_bedtime)
    household.shop_closed_school_mornings = bool(shop_closed_school_mornings)
    household.jar_goal = goal
    household.jar_reward = reward
    bump_version(db)
    db.commit()
    return redirect("/portal/chores?notice=stars_saved#stars")


@router.post("/portal/stars/new-jar")
def stars_new_jar(parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    start_new_jar(db, get_household(db), [m for m in active_members(db) if not m.is_parent])
    bump_version(db)
    db.commit()
    return redirect("/portal/chores?notice=new_jar#stars")


def _pending_or_404(db: Session, instance_id: int) -> ChoreInstance:
    inst = db.get(ChoreInstance, instance_id)
    if inst is None:
        raise HTTPException(404, "Chore not found")
    return inst


def _back_with(next_url: str, notice: str):
    """Back to where the parent tapped (the portal home or the Chores page), with a notice."""
    page = next_url if next_url in ("/portal", "/portal/chores") else "/portal/chores"
    return redirect(f"{page}?notice={notice}")


@router.post("/portal/approvals/{instance_id}/approve")
def approve_one(
    instance_id: int, next: str = Form(""), parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    approve(db, _pending_or_404(db, instance_id), parent)
    bump_version(db)
    db.commit()
    return _back_with(next, "approved")


@router.post("/portal/approvals/{instance_id}/send-back")
def send_back_one(
    instance_id: int, next: str = Form(""), parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    send_back(_pending_or_404(db, instance_id))
    bump_version(db)
    db.commit()
    return _back_with(next, "sent_back")


@router.post("/portal/approvals/approve-all")
def approve_all(next: str = Form(""), parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    for inst in pending_approvals(db):
        approve(db, inst, parent)
    bump_version(db)
    db.commit()
    return _back_with(next, "approved_all")


# ---------- Adding and editing chores ----------


def _chore_values(chore: Chore | None, today: date) -> dict:
    if chore is None:
        return {"title": "", "reward": "", "stars": "1", "assignee_ids": [], "schedule": DAILY, "weekdays": [], "due_date": today.isoformat()}
    return {
        "title": chore.title,
        "reward": f"{chore.reward_cents / 100:.2f}" if chore.reward_cents else "",
        "stars": str(chore.stars),
        "assignee_ids": [str(m.id) for m in chore.assignees],
        "schedule": chore.schedule,
        "weekdays": list(chore.weekdays),
        "due_date": (chore.due_date or today).isoformat(),
    }


def _parse_chore(db: Session, form) -> tuple[dict, dict, dict]:
    values = {
        "title": (form.get("title") or "").strip(),
        "reward": (form.get("reward") or "").strip(),
        "stars": (form.get("stars") or "1").strip(),
        "assignee_ids": [v for v in form.getlist("assignee_ids") if v],
        "schedule": form.get("schedule") or DAILY,
        "weekdays": [d for d in form.getlist("weekdays") if d in "0123456" and len(d) == 1],
        "due_date": form.get("due_date") or "",
    }
    errors, fields = {}, {}
    if not 1 <= len(values["title"]) <= 100:
        errors["title"] = "Enter what needs doing (up to 100 characters)."
    fields["title"] = values["title"]
    try:
        fields["reward_cents"] = parse_money(values["reward"] or "0", allow_zero=True)
    except ValueError as e:
        errors["reward"] = str(e)
    if values["stars"].isdigit() and int(values["stars"]) <= MAX_CHORE_STARS:
        fields["stars"] = int(values["stars"])
    else:
        errors["stars"] = f"Pick 0 to {MAX_CHORE_STARS} stars."
    people = []
    for value in values["assignee_ids"]:
        member = get_active_member(db, int(value)) if value.isdigit() else None
        if member is None:
            errors["assignee_ids"] = "Pick people from the list."
        elif member not in people:
            people.append(member)
    fields["assignees"] = people  # empty: an open job
    if values["schedule"] not in (ONCE, DAILY, WEEKLY):
        values["schedule"] = DAILY
    fields["schedule"] = values["schedule"]
    fields["weekdays"] = "".join(sorted(set(values["weekdays"]))) if values["schedule"] == WEEKLY else ""
    if values["schedule"] == WEEKLY and not fields["weekdays"]:
        errors["weekdays"] = "Pick at least one day."
    fields["due_date"] = None
    if values["schedule"] == ONCE:
        try:
            fields["due_date"] = date.fromisoformat(values["due_date"])
        except ValueError:
            errors["due_date"] = "Pick a day."
    return values, errors, fields


def _chore_form(request, parent, db, chore, values, errors, status_code=200):
    return render(
        request,
        "portal/chore_form.html",
        _ctx(
            request,
            parent,
            chore=chore,
            values=values,
            errors=errors,
            members=active_members(db),
            weekdays=WEEKDAYS,
            household_stars=get_household(db).stars_on,
        ),
        status_code=status_code,
    )


def _chore_or_404(db: Session, chore_id: int) -> Chore:
    chore = db.get(Chore, chore_id)
    if chore is None or not chore.active:
        raise HTTPException(404, "Chore not found")
    return chore


def _reschedule_today(db: Session, chore: Chore, today: date) -> None:
    """After an edit, drop today's not-yet-done copy so it's rebuilt from the new settings."""
    stale = select(ChoreInstance).where(
        ChoreInstance.chore_id == chore.id, ChoreInstance.status == TODO, ChoreInstance.day >= today
    )
    for inst in db.scalars(stale):
        db.delete(inst)
    if chore.schedule == ONCE:
        # A one-time chore moved to a new day: drop any older unfinished copy too.
        for inst in db.scalars(select(ChoreInstance).where(ChoreInstance.chore_id == chore.id, ChoreInstance.status == TODO)):
            db.delete(inst)


@router.get("/portal/chores/new")
def chore_new(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    return _chore_form(request, parent, db, None, _chore_values(None, _today(db)), {})


@router.post("/portal/chores/new")
async def chore_create(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    values, errors, fields = _parse_chore(db, await request.form())
    if errors:
        return _chore_form(request, parent, db, None, values, errors, 400)
    db.add(Chore(household_id=get_household(db).id, **fields))
    bump_version(db)
    db.commit()
    return after_add(request, "/portal/chores?notice=chore_added")


@router.get("/portal/chores/{chore_id}")
def chore_edit(request: Request, chore_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    chore = _chore_or_404(db, chore_id)
    return _chore_form(request, parent, db, chore, _chore_values(chore, _today(db)), {})


@router.post("/portal/chores/{chore_id}")
async def chore_update(
    request: Request, chore_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    chore = _chore_or_404(db, chore_id)
    values, errors, fields = _parse_chore(db, await request.form())
    if errors:
        return _chore_form(request, parent, db, chore, values, errors, 400)
    for key, value in fields.items():
        setattr(chore, key, value)
    _reschedule_today(db, chore, _today(db))
    bump_version(db)
    db.commit()
    return redirect("/portal/chores?notice=chore_saved")


@router.post("/portal/chores/{chore_id}/remove")
def chore_remove(chore_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    chore = _chore_or_404(db, chore_id)
    chore.active = False  # kept so past earnings still show what they were for
    bump_version(db)
    db.commit()
    return redirect("/portal/chores?notice=chore_removed")


# ---------- Money ----------


@router.get("/portal/money")
def money_home(request: Request, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    members = active_members(db)
    totals = balances(db)
    goals = {g.member_id: g for g in db.scalars(select(SavingsGoal))}
    people = [
        {"member": m, "balance": totals.get(m.id, 0), "goal": goals.get(m.id)}
        for m in members
        if not m.is_parent or totals.get(m.id)
    ]
    return render(request, "portal/money.html", _ctx(request, parent, people=people))


def _member_page(request, parent, db, member, notice=None, errors=None, values=None, status_code=200):
    entries = list(
        db.scalars(
            select(LedgerEntry)
            .where(LedgerEntry.member_id == member.id)
            .order_by(LedgerEntry.created_at.desc(), LedgerEntry.id.desc())
            .limit(100)
        )
    )
    goal = db.scalar(select(SavingsGoal).where(SavingsGoal.member_id == member.id))
    tz = ZoneInfo(get_household(db).timezone)
    return render(
        request,
        "portal/money_member.html",
        _ctx(
            request,
            parent,
            member=member,
            balance=balance(db, member.id),
            entries=entries,
            goal=goal,
            tz=tz,
            notice=notice,
            errors=errors or {},
            values=values or {},
        ),
        status_code=status_code,
    )


def _member_or_404(db: Session, member_id: int) -> Member:
    member = get_active_member(db, member_id)
    if member is None:
        raise HTTPException(404, "Member not found")
    return member


@router.get("/portal/money/{member_id}")
def money_member(
    request: Request,
    member_id: int,
    notice: str | None = None,
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    member = _member_or_404(db, member_id)
    return _member_page(request, parent, db, member, notice=NOTICES.get(notice or ""))


@router.post("/portal/money/{member_id}/record")
def money_record(
    request: Request,
    member_id: int,
    kind: str = Form(...),
    amount: str = Form(""),
    note: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    member = _member_or_404(db, member_id)
    note = note.strip()[:200]
    values = {"kind": kind, "amount": amount, "note": note}
    if kind not in (PAYOUT, BONUS, ADJUSTMENT + "_up", ADJUSTMENT + "_down"):
        raise HTTPException(400, "Unknown entry")
    try:
        cents = parse_money(amount)
    except ValueError as e:
        return _member_page(request, parent, db, member, errors={kind: str(e)}, values=values, status_code=400)
    current = balance(db, member.id)
    if kind == PAYOUT and cents > current:
        return _member_page(
            request,
            parent,
            db,
            member,
            errors={kind: f"That's more than {member.name} has ({fmt_money(current)})."},
            values=values,
            status_code=400,
        )
    signed = -cents if kind in (PAYOUT, ADJUSTMENT + "_down") else cents
    stored_kind = ADJUSTMENT if kind.startswith(ADJUSTMENT) else kind
    default_note = {PAYOUT: "Paid out", BONUS: "Bonus", ADJUSTMENT: "Correction"}[stored_kind]
    db.add(
        LedgerEntry(
            member_id=member.id,
            amount_cents=signed,
            kind=stored_kind,
            note=note or default_note,
            recorded_by_id=parent.id,
        )
    )
    bump_version(db)
    db.commit()
    return redirect(f"/portal/money/{member.id}?notice=recorded")


@router.post("/portal/money/{member_id}/goal")
def money_goal(
    request: Request,
    member_id: int,
    name: str = Form(""),
    target: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    member = _member_or_404(db, member_id)
    name = name.strip()
    values = {"goal_name": name, "goal_target": target}
    errors = {}
    if not 1 <= len(name) <= 60:
        errors["goal_name"] = "Name the goal (up to 60 characters)."
    try:
        cents = parse_money(target)
    except ValueError as e:
        errors["goal_target"] = str(e)
    if errors:
        return _member_page(request, parent, db, member, errors=errors, values=values, status_code=400)
    goal = db.scalar(select(SavingsGoal).where(SavingsGoal.member_id == member.id))
    if goal is None:
        db.add(SavingsGoal(member_id=member.id, name=name, target_cents=cents))
    else:
        goal.name, goal.target_cents = name, cents
    bump_version(db)
    db.commit()
    return redirect(f"/portal/money/{member.id}?notice=goal_saved")


@router.post("/portal/money/{member_id}/goal/remove")
def money_goal_remove(member_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    member = _member_or_404(db, member_id)
    goal = db.scalar(select(SavingsGoal).where(SavingsGoal.member_id == member.id))
    if goal:
        db.delete(goal)
        bump_version(db)
        db.commit()
    return redirect(f"/portal/money/{member.id}?notice=goal_removed")
