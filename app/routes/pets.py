"""Each kid's pet page on the wall: pick a pet (or swap it), see its level and what's next."""

from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy.orm import Session

from app import stars as st
from app.deps import get_db, is_wall, redirect, render
from app.models import PETS, Member
from app.services import active_members, bump_version, get_active_member, get_household

router = APIRouter()

WALL_RETURN_SECONDS = 180


def _kid_or_404(db: Session, member_id: int) -> Member:
    member = get_active_member(db, member_id)
    if member is None or member.is_parent or not get_household(db).stars_on:
        raise HTTPException(404, "Not found")
    return member


@router.get("/pets/{member_id}")
def pet_page(request: Request, member_id: int, picking: int = 0, db: Session = Depends(get_db)):
    member = _kid_or_404(db, member_id)
    household = get_household(db)
    today = datetime.now(ZoneInfo(household.timezone)).date()
    pet = st.pet_status(member, st.totals(db).get(member.id, 0))
    ladder = [{"level": n, "unlock": st.unlock_at(pet["kind"], n), "stars": st.stars_for_level(n), "got": pet["level"] >= n}
              for n in range(2, max(7, pet["level"] + 2))]
    return render(
        request,
        "pets.html",
        {
            "household": household,
            "members": active_members(db),
            "member": member,
            "pet": pet,
            "ladder": ladder,
            "streaks": st.streaks(db, member, today),
            "pets": PETS,
            "picking": picking or not pet["kind"],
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
