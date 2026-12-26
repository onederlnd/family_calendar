"""Changes made on phones, applied here when the phone is back on the home Wi-Fi.

A phone keeps each change as a small note ("Sam did chore 4 on Dec 26") and sends them in order.
Each is applied on its own, so one that no longer makes sense doesn't hold up the rest, and its
answer is kept (PhoneOp) so a change that's sent twice only happens once.

When the same thing was changed in two places, the newest change wins and the phone is told.
Stars and money are never sent as totals, only as what was done, so none can get lost.

An answer is {"ok": bool}, with "note" when there's something to tell the person, and "ref" for
the id of something new (the phone's later changes call it "op:<the change's id>" until it knows).
"""

import json
import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import lists as L
from app import pet_shop as shop
from app import stars as st
from app.agenda import is_for, is_for_everyone, parse_event_form
from app.chores import approve, is_due, mark_done, send_back, undo_done
from app.models import (
    APPROVED, DONE, ONCE, PETS, TODO, Chore, ChoreInstance, Event, FamilyList, Household, ListItem, Member, Phone,
    PhoneOp, RoutineCheck, RoutineStep,
)
from app.phone_snapshot import edited
from app.repeats import occurrence_of
from app.routes.events import _auto_calendar, _mark_changed, _read_only, apply_delete, apply_update
from app.routines import periods_of
from app.services import active_members, bump_version, get_active_member
from app.timeutil import utcnow

log = logging.getLogger(__name__)

OLDEST_DAYS = 60  # a chore or routine ticked longer ago than this is too old to count


class Refused(ValueError):
    """Why a change wasn't made, in words for the person who made it."""


class Doing:
    """What a change needs to know: who made it, on which phone, and when."""

    def __init__(self, db: Session, household: Household, phone: Phone, who: Member, at: datetime):
        self.db, self.household, self.phone, self.who, self.at = db, household, phone, who, at
        self.tz = ZoneInfo(household.timezone)
        self.google: set[int] = set()  # Google calendars to sync afterwards


# ---------- Reading what a phone sent ----------


def _number(op: dict, key: str) -> int:
    value = op.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refused("That change couldn't be read.")
    return value


def _day(d: Doing, op: dict) -> date:
    try:
        day = date.fromisoformat(str(op.get("day")))
    except ValueError:
        raise Refused("That change couldn't be read.")
    today = utcnow().astimezone(d.tz).date()
    if day > today:
        raise Refused("That day hasn't come yet.")
    if day < today - timedelta(days=OLDEST_DAYS):
        raise Refused("That was too long ago to count.")
    return day


def _ref(d: Doing, value) -> int | None:
    """The id of something: a number, or "op:..." for something this phone added itself."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.startswith("op:"):
        made = d.db.get(PhoneOp, (d.phone.id, value[3:]))
        return json.loads(made.result).get("ref") if made else None
    return None


def _person(d: Doing, op: dict, key: str = "member_id") -> Member:
    """Whose chore or routine: their own, or anyone's for a parent."""
    member = get_active_member(d.db, _number(op, key))
    if member is None:
        raise Refused("That person isn't in the family anymore.")
    if member.id != d.who.id and not d.who.is_parent:
        raise Refused(f"Only {member.name} or a parent can do that.")
    return member


def _parent(d: Doing) -> Member:
    if not d.who.is_parent:
        raise Refused("Only a parent can do that.")
    return d.who


# ---------- Chores ----------


def _instance(d: Doing, op: dict) -> ChoreInstance:
    """One person's copy of a chore on a day (member_id null: an open job). Made if nobody has
    looked at that day's chores yet."""
    day, chore = _day(d, op), d.db.get(Chore, _number(op, "chore_id"))
    member_id = _number(op, "member_id") if op.get("member_id") is not None else None
    if chore is None or not chore.active:
        raise Refused("That chore was taken off the list.")
    found = d.db.scalars(select(ChoreInstance).where(
        ChoreInstance.chore_id == chore.id, ChoreInstance.day == day,
        ChoreInstance.member_id.is_(None) if member_id is None else ChoreInstance.member_id == member_id)).first()
    if found is not None:
        return found
    people = [m.id for m in chore.assignees if m.active] if chore.assignees else [None]
    if member_id not in people or not is_due(chore, day):
        raise Refused(f"\"{chore.title}\" changed, so it wasn't ticked off.")
    made = ChoreInstance(chore_id=chore.id, day=day, member_id=member_id, reward_cents=chore.reward_cents,
                         stars=chore.stars, status=TODO)
    d.db.add(made)
    d.db.flush()
    return made


def _mine(d: Doing, inst: ChoreInstance) -> None:
    owner = inst.member_id or inst.done_by_id
    if owner is not None and owner != d.who.id and not d.who.is_parent:
        raise Refused("That one is someone else's.")


def chore_done(d: Doing, op: dict) -> dict:
    inst = _instance(d, op)
    if inst.status in (DONE, APPROVED):
        by = inst.done_by
        if inst.member_id is None and by is not None and by.id != d.who.id:
            return {"note": f"{by.name} already did \"{inst.chore.title}\"."}
        return {}
    _mine(d, inst)
    member = get_active_member(d.db, inst.member_id) if inst.member_id else d.who
    if member is None:
        raise Refused("That person isn't in the family anymore.")
    mark_done(inst, member)
    inst.done_at = d.at
    return {}


def chore_undo(d: Doing, op: dict) -> dict:
    inst = _instance(d, op)
    if inst.status == APPROVED:
        return {"note": f"\"{inst.chore.title}\" was already approved."}
    _mine(d, inst)
    undo_done(inst)
    return {}


def chore_approve(d: Doing, op: dict) -> dict:
    parent, inst = _parent(d), _instance(d, op)
    if inst.status == TODO:
        return {"note": f"\"{inst.chore.title}\" isn't done anymore, so it wasn't approved."}
    approve(d.db, inst, parent)  # does nothing if another parent got there first
    return {}


def chore_send_back(d: Doing, op: dict) -> dict:
    _parent(d)
    inst = _instance(d, op)
    if inst.status == APPROVED:
        return {"note": f"\"{inst.chore.title}\" was already approved."}
    send_back(inst)
    return {}


def routine_tick(d: Doing, op: dict) -> dict:
    """Says ticked or not, rather than "switch it", so ticking in two places leaves it ticked."""
    day, member, period = _day(d, op), _person(d, op), op.get("period")
    step = d.db.get(RoutineStep, _number(op, "step_id"))
    if step is None or member not in step.members or period not in periods_of(step):
        raise Refused("That routine changed, so the step wasn't ticked.")
    check = d.db.get(RoutineCheck, (step.id, member.id, day, period))
    if op.get("done") and check is None:
        d.db.add(RoutineCheck(step_id=step.id, member_id=member.id, day=day, period=period))
    elif not op.get("done") and check is not None:
        d.db.delete(check)
    return {}


# ---------- Lists ----------


def list_add(d: Doing, op: dict) -> dict:
    family_list = d.db.get(FamilyList, _number(op, "list_id"))
    if family_list is None:
        raise Refused("That list was deleted.")
    item = L.add_item(d.db, family_list, str(op.get("text") or ""))
    if item is None:
        raise Refused("There was nothing to add.")
    d.db.flush()
    return {"ref": item.id}


def _item(d: Doing, op: dict) -> ListItem | None:
    ref = _ref(d, op.get("item_id"))
    return d.db.get(ListItem, ref) if ref else None


def list_check(d: Doing, op: dict) -> dict:
    item = _item(d, op)  # gone already: someone cleared it, which is as good as checked
    if item is not None and item.done != bool(op.get("done")):
        L.toggle(item)
    return {}


def list_remove(d: Doing, op: dict) -> dict:
    item = _item(d, op)
    if item is not None:
        d.db.delete(item)
    return {}


# ---------- Events ----------

EVENT_FIELDS = ("title", "location", "notes", "start_date", "start_time", "end_date", "end_time", "icon", "repeat",
                "ends", "until", "count")


def _event_fields(d: Doing, op: dict, current_rule: str | None = None) -> tuple[dict, list[Member]]:
    raw = {k: str(op[k]) for k in EVENT_FIELDS if op.get(k) is not None}
    raw["all_day"] = "1" if op.get("all_day") else ""
    for k in ("member_ids", "repeat_days"):
        raw[k] = op.get(k) if isinstance(op.get(k), list) else []
    if current_rule and "repeat" not in raw:
        raw["repeat"] = "custom"  # phones don't change how something repeats: keep it as it is
    members = active_members(d.db)
    values, errors, fields = parse_event_form(raw, d.tz, members, current_rule=current_rule)
    if errors:
        raise Refused(next(iter(errors.values())))
    chosen = [m for m in members if m.id in values["member_ids"]]
    if chosen and d.who not in chosen and not d.who.is_parent:
        raise Refused("You can add events for yourself or for everyone.")
    return fields, chosen


def _event(d: Doing, op: dict) -> Event | None:
    ref = _ref(d, op.get("event_id"))
    event = d.db.get(Event, ref) if ref else None
    if event is None or event.deleted:
        return None
    if _read_only(event):
        raise Refused(f"\"{event.title}\" can only be changed in Google Calendar.")
    if not (d.who.is_parent or is_for(event, d.who) or is_for_everyone(event)):
        raise Refused(f"\"{event.title}\" is someone else's.")
    return event


def _older(d: Doing, op: dict, event: Event) -> bool:
    """Was it changed somewhere else, after this phone's change? If the phone had seen the
    latest version there's nothing to compare."""
    last = edited(event)
    return op.get("seen") != last.isoformat() and last > d.at


def event_add(d: Doing, op: dict) -> dict:
    fields, chosen = _event_fields(d, op)
    calendar = _auto_calendar(d.db, [m.id for m in chosen])
    event = Event(household_id=d.household.id, calendar_id=calendar.id if calendar else None, **fields)
    event.members = chosen
    _mark_changed(event)
    event.edited_at = d.at
    d.db.add(event)
    d.db.flush()
    d.google |= {calendar.id} if calendar else set()
    return {"ref": event.id}


def event_edit(d: Doing, op: dict) -> dict:
    event = _event(d, op)
    if event is None:
        return {"note": f"\"{op.get('title')}\" was deleted before your change arrived."}
    if _older(d, op, event):
        return {"note": f"\"{event.title}\" was changed somewhere else after you changed it. The newest one was kept."}
    changed_since = isinstance(op.get("seen"), str) and op["seen"] != edited(event).isoformat()
    one = occurrence_of(event, op.get("occ"), d.tz)
    if op.get("occ") and one is None:
        return {"note": f"That time of \"{event.title}\" was already changed or removed."}
    fields, chosen = _event_fields(d, op, current_rule=event.rrule)
    scope = op.get("scope") if op.get("scope") in ("one", "following", "all") else "all"
    before = set(d.db.new)
    synced = apply_update(d.db, event, one, scope, fields, chosen, event.calendar, False, d.tz)
    for touched in [event, *(e for e in set(d.db.new) - before if isinstance(e, Event))]:
        touched.edited_at = d.at
    d.google |= {c for c in synced if c}
    if changed_since:
        return {"note": f"\"{event.title}\" was changed in two places. Yours was newer, so it was kept."}
    return {}


def event_delete(d: Doing, op: dict) -> dict:
    event = _event(d, op)
    if event is None:
        return {}
    if _older(d, op, event):
        return {"note": f"\"{event.title}\" was changed after you deleted it, so it was kept."}
    one = occurrence_of(event, op.get("occ"), d.tz)
    if op.get("occ") and one is None:
        return {}
    calendar_id = event.calendar_id
    apply_delete(d.db, event, one, op.get("scope") if op.get("scope") in ("one", "following") else "all", d.tz)
    d.google |= {calendar_id} if calendar_id else set()
    return {}


# ---------- Pets ----------


def _kid(d: Doing) -> Member:
    if d.who.is_parent or not d.household.stars_on:
        raise Refused("Pets are for kids.")
    return d.who


def pet_pick(d: Doing, op: dict) -> dict:
    kid, kind = _kid(d), op.get("kind")
    if kind not in PETS:
        raise Refused("That pet isn't one of the choices.")
    if kind != kid.pet_kind:
        # Same rule as the wall (app/routes/pets.py): a new kind starts with its own name.
        if kid.pet_name in {name for _, name in PETS.values()}:
            kid.pet_name = None
        kid.pet_kind = kind
    return {}


def pet_buy(d: Doing, op: dict) -> dict:
    kid, item = _kid(d), str(op.get("item") or "")
    earned = st.totals(d.db).get(kid.id, 0)
    try:
        shop.buy(d.db, d.household, kid, item, earned, st.level_for(earned), d.at.astimezone(d.tz))
    except shop.ShopError as e:
        name = shop.ITEMS[item].name if item in shop.ITEMS else "That"
        raise Refused(f"{name} wasn't bought: {e}")
    return {}


def pet_use(d: Doing, op: dict) -> dict:
    kid, item = _kid(d), str(op.get("item") or "")
    have = shop.owned(d.db, kid)
    if item not in have or item not in shop.ITEMS or not shop.fits(shop.ITEMS[item], kid.pet_kind):
        raise Refused("You don't have that yet.")
    on = have[item].placed if shop.ITEMS[item].kind == shop.ROOM else shop.worn(kid, shop.ITEMS[item].kind, have) == item
    if on != bool(op.get("on")):
        shop.use(kid, item, have[item])
    return {}


def pet_gift(d: Doing, op: dict) -> dict:
    kid = _kid(d)
    gift = shop.open_gift(d.db, d.household, kid, st.level_for(st.totals(d.db).get(kid.id, 0)),
                          utcnow().astimezone(d.tz))
    if gift is None:
        return {}
    item = shop.ITEMS[gift.item]
    return {"note": f"You unwrapped: {item.pic} {item.name}!"}


DO: dict[str, Callable[[Doing, dict], dict]] = {
    "chore.done": chore_done, "chore.undo": chore_undo, "chore.approve": chore_approve,
    "chore.send_back": chore_send_back, "routine.tick": routine_tick,
    "list.add": list_add, "list.check": list_check, "list.remove": list_remove,
    "event.add": event_add, "event.edit": event_edit, "event.delete": event_delete,
    "pet.pick": pet_pick, "pet.buy": pet_buy, "pet.use": pet_use, "pet.gift": pet_gift,
}


# ---------- Applying them ----------


def _when(op: dict, clock_off: timedelta) -> datetime:
    """When the change was made, by this calendar's clock. Never in the future."""
    now = utcnow()
    try:
        at = datetime.fromisoformat(str(op.get("at")).replace("Z", "+00:00"))
        return min(now, at + clock_off) if at.tzinfo else now
    except (ValueError, OverflowError):
        return now


def _answer(op_id: str, result: dict) -> dict:
    return {"id": op_id, **result}


def apply_all(db: Session, household: Household, phone: Phone, ops: list[dict], clock_off: timedelta,
              ) -> tuple[list[dict], bool]:
    """Apply a phone's changes in order, each saved by itself. Returns an answer for each, and
    whether Google needs a sync."""
    answers, google = [], False
    for op in ops:
        op_id = str(op.get("id") or "")
        if not 8 <= len(op_id) <= 36:
            answers.append(_answer(op_id, {"ok": False, "note": "That change couldn't be read."}))
            continue
        before = db.get(PhoneOp, (phone.id, op_id))
        if before is not None:
            answers.append(_answer(op_id, json.loads(before.result)))
            continue
        doing = Doing(db, household, phone, phone.using, _when(op, clock_off))
        try:
            act = DO.get(str(op.get("type")))
            if act is None:
                raise Refused("The touch screen needs an update before it can do that.")
            if op.get("by") != phone.using_id:
                raise Refused("That was made by someone else using this phone.")
            result = {"ok": True, **act(doing, op)}
            bump_version(db)
        except Refused as e:
            db.rollback()
            result = {"ok": False, "note": str(e)}
        except Exception:  # one bad change mustn't stop the ones after it, or be sent forever
            log.exception("A phone's change (%s) failed", op.get("type"))
            db.rollback()
            result = {"ok": False, "note": "One change didn't work. Please try it again."}
        db.add(PhoneOp(phone_id=phone.id, id=op_id, result=json.dumps(result)))
        try:
            db.commit()
        except IntegrityError:  # the same phone sent it twice at once, and the other one won
            db.rollback()
            before = db.get(PhoneOp, (phone.id, op_id))
            result = json.loads(before.result) if before else {"ok": False, "note": "Please try that again."}
        else:
            google = google or bool(doing.google)
        answers.append(_answer(op_id, result))
    return answers, google
