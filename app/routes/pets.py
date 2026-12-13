"""Each kid's pet page on the wall (and their phone): pick a pet, see its level, and, if their
rewards are stars, its room: a shop to spend stars in, things to place, clothes to wear, and
the pet to play with."""

from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app import pet_shop as shop
from app import stars as st
from app.deps import get_db, is_wall, redirect, render
from app.models import PETS, Member
from app.services import active_members, bump_version, get_active_member, get_household

router = APIRouter()

WALL_RETURN_SECONDS = 180
TABS = ("shop", "room", "dress")


def _kid_or_404(db: Session, member_id: int) -> Member:
    member = get_active_member(db, member_id)
    if member is None or member.is_parent or not get_household(db).stars_on:
        raise HTTPException(404, "Not found")
    return member


def _now(db: Session) -> datetime:
    return datetime.now(ZoneInfo(get_household(db).timezone))


def _room(db: Session, member: Member, pet: dict, now: datetime) -> dict:
    """Everything the room and shop need."""
    have = shop.owned(db, member)
    left = shop.balance(pet["stars"], shop.spent(db, member))
    tiles = []
    for item in shop.CATALOG:
        mine = have.get(item.id)
        on = (mine.placed if item.kind == shop.ROOM and mine else
              item.kind != shop.ROOM and shop.worn(member, item.kind, have) == item.id)
        tiles.append({
            "item": item, "own": mine is not None, "on": bool(on), "fits": shop.fits(item, member.pet_kind),
            "locked": pet["level"] < item.level and mine is None,
            "short": max(0, item.price - left),
        })
    placed = [{"item": shop.ITEMS[p.item], "x": p.x, "y": p.y} for p in have.values()
              if p.placed and p.item in shop.ITEMS and shop.ITEMS[p.item].kind == shop.ROOM]
    worn = {k: shop.ITEMS.get(shop.worn(member, k, have) or "") for k in (shop.WALL, shop.HAT, shop.NECK)}
    return {"balance": left, "tiles": tiles, "placed": placed, "worn": worn,
            "play": shop.PLAY.get(member.pet_kind, shop.PLAY["puppy"]), "tank": member.pet_kind == "fish",
            "closed": shop.closed(db, get_household(db), member, now),
            "has_bed": any(p["item"].id == "bed" for p in placed),
            "gift": shop.gift_waiting(db, get_household(db), member, pet["level"], now)}


@router.get("/pets/{member_id}")
def pet_page(request: Request, member_id: int, picking: int = 0, tab: str = "shop", got: str = "",
             gift: str = "", error: str = "", db: Session = Depends(get_db)):
    member = _kid_or_404(db, member_id)
    household = get_household(db)
    now = _now(db)
    pet = st.pet_status(member, st.totals(db).get(member.id, 0))
    ladder = [{"level": n, "unlock": st.unlock_at(pet["kind"], n), "stars": st.stars_for_level(n), "got": pet["level"] >= n}
              for n in range(2, max(7, pet["level"] + 2))]
    room = _room(db, member, pet, now) if shop.shows_room(member) and pet["kind"] else None
    return render(
        request,
        "pets.html",
        {
            "household": household,
            "members": active_members(db),
            "member": member,
            "pet": pet,
            "ladder": ladder,
            "streaks": st.streaks(db, member, now.date()),
            "pets": PETS,
            "picking": picking or not pet["kind"],
            "room": room,
            "tab": tab if tab in TABS else "shop",
            "got": shop.ITEMS.get(got),
            "unwrapped": shop.ITEMS.get(gift),
            "error": error[:80],
            "idle_seconds": WALL_RETURN_SECONDS if is_wall(request) else 0,
        },
    )


@router.post("/pets/{member_id}")
def pick_pet(member_id: int, kind: str = Form(""), db: Session = Depends(get_db)):
    member = _kid_or_404(db, member_id)
    if kind in PETS and kind != member.pet_kind:
        # A new kind of pet starts with its own name, unless a parent named the old one.
        if member.pet_name in (None, "") or member.pet_name in {name for _, name in PETS.values()}:
            member.pet_name = None
        member.pet_kind = kind
        bump_version(db)
        db.commit()
    return redirect(f"/pets/{member.id}")


@router.post("/pets/{member_id}/buy")
def buy(member_id: int, item: str = Form(""), db: Session = Depends(get_db)):
    member = _kid_or_404(db, member_id)
    earned = st.totals(db).get(member.id, 0)
    try:
        shop.buy(db, get_household(db), member, item, earned, st.level_for(earned), _now(db))
    except shop.ShopError as e:
        return redirect(f"/pets/{member.id}?tab=shop&error={quote(str(e))}")
    bump_version(db)
    db.commit()
    return redirect(f"/pets/{member.id}?tab=shop&got={item}")


@router.post("/pets/{member_id}/gift")
def open_gift(member_id: int, db: Session = Depends(get_db)):
    """Unwrap this week's free gift; the page then shows what was inside."""
    member = _kid_or_404(db, member_id)
    level = st.level_for(st.totals(db).get(member.id, 0))
    gift = shop.open_gift(db, get_household(db), member, level, _now(db))
    if gift is None:
        return redirect(f"/pets/{member.id}?tab=room")
    bump_version(db)
    db.commit()
    tab = "room" if shop.ITEMS[gift.item].kind in (shop.ROOM, shop.WALL) else "dress"
    return redirect(f"/pets/{member.id}?tab={tab}&gift={gift.item}")


@router.post("/pets/{member_id}/use")
def use(member_id: int, item: str = Form(""), tab: str = Form("room"), db: Session = Depends(get_db)):
    """Place or remove a room thing, wear or take off clothes, switch wallpaper. Only what they own."""
    member = _kid_or_404(db, member_id)
    have = shop.owned(db, member)
    if item in have and item in shop.ITEMS and shop.fits(shop.ITEMS[item], member.pet_kind):
        shop.use(member, item, have[item])
        bump_version(db)
        db.commit()
    return redirect(f"/pets/{member.id}?tab={tab if tab in TABS else 'room'}")


@router.post("/pets/{member_id}/move")
def move(member_id: int, item: str = Form(""), x: float = Form(...), y: float = Form(...),
         db: Session = Depends(get_db)):
    """Where a room thing was dragged to (percent of the room). Saved quietly: no page reload."""
    member = _kid_or_404(db, member_id)
    mine = shop.owned(db, member).get(item)
    if mine is None:
        raise HTTPException(404, "Not found")
    mine.x, mine.y = round(min(92.0, max(0.0, x)), 1), round(min(88.0, max(0.0, y)), 1)
    db.commit()  # no bump_version: other screens needn't reload for a nudge
    return Response(status_code=204)
