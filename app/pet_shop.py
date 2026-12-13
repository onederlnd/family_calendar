"""The pet shop: kids spend stars on things for their pet's room and for their pet to wear.

Stars earned (app/stars.py) only ever go up and set the pet's level. Spending is counted
separately (each bought PetItem keeps its price), so buying never lowers a level:
stars to spend = stars earned - stars spent.

Every week each kid also gets a free gift for their pet: something from the shop they don't
have yet, kept as a PetItem with price 0 (so it costs no stars and doesn't touch the level).
"""

import random
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Household, Member, PetItem
from app.school import days_off_between, is_school_day

ROOM, WALL, HAT, NECK = "room", "wall", "hat", "neck"


@dataclass(frozen=True)
class Item:
    id: str
    name: str
    pic: str  # an emoji for now
    kind: str  # ROOM, WALL, HAT or NECK
    price: int
    level: int = 1  # the pet level it unlocks at
    on_wall: bool = False  # room things that hang on the wall rather than stand on the floor


CATALOG: list[Item] = [
    # For the room: small 3-8 stars, big 15-30.
    Item("plant", "Plant", "🪴", ROOM, 3),
    Item("ball", "Ball", "⚽", ROOM, 3),
    Item("duck", "Rubber duck", "🦆", ROOM, 3),
    Item("rug", "Round rug", "🟣", ROOM, 4),
    Item("books", "Books", "📚", ROOM, 4),
    Item("lamp", "Lamp", "🪔", ROOM, 5),
    Item("frame", "Picture", "🖼️", ROOM, 5, on_wall=True),
    Item("teddy", "Teddy", "🧸", ROOM, 6),
    Item("chair", "Chair", "🪑", ROOM, 6),
    Item("bed", "Comfy bed", "🛏️", ROOM, 15),
    Item("tv", "Tiny TV", "📺", ROOM, 18),
    Item("tent", "Play tent", "⛺", ROOM, 20),
    Item("guitar", "Guitar", "🎸", ROOM, 15, level=4),
    Item("piano", "Piano", "🎹", ROOM, 25, level=4),
    Item("castle", "Play castle", "🏰", ROOM, 30, level=5),
    Item("rocket", "Rocket", "🚀", ROOM, 28, level=5),
    # Wallpaper
    Item("sunny", "Sunshine", "🟨", WALL, 6),
    Item("stripes", "Blue stripes", "🟦", WALL, 8),
    Item("dots", "Pink dots", "🩷", WALL, 8),
    Item("leaves", "Leaves", "🌿", WALL, 10),
    Item("night", "Night sky", "🌌", WALL, 20, level=4),
    Item("rainbow", "Rainbow", "🌈", WALL, 25, level=5),
    # To wear
    Item("flower", "Flower", "🌼", HAT, 4),
    Item("cap", "Cap", "🧢", HAT, 5),
    Item("party", "Party hat", "🥳", HAT, 6),
    Item("tophat", "Top hat", "🎩", HAT, 12, level=4),
    Item("crown", "Crown", "👑", HAT, 25),
    Item("bow", "Bow", "🎀", NECK, 4),
    Item("bell", "Bell", "🔔", NECK, 5),
    Item("scarf", "Scarf", "🧣", NECK, 7),
    Item("tie", "Tie", "👔", NECK, 8),
    Item("medal", "Medal", "🏅", NECK, 15, level=5),
]
ITEMS: dict[str, Item] = {i.id: i for i in CATALOG}

# How each kind of pet plays: the room's buttons (icon, words) and what flies in for them.
PLAY: dict[str, dict] = {
    "puppy": {"fetch": ("⚽", "Fetch"), "treat": ("🦴", "Treat"), "come": ("🫳", "Come here"), "nap": ("🌙", "Nap"),
              "toy": "⚽", "snack": "🦴"},
    "kitten": {"fetch": ("🧶", "Yarn"), "treat": ("🐟", "Treat"), "come": ("🫳", "Here, kitty"), "nap": ("☀️", "Nap"),
               "toy": "🧶", "snack": "🐟"},
    "bunny": {"fetch": ("🎈", "Play"), "treat": ("🥕", "Carrot"), "come": ("🫳", "Come here"), "nap": ("🌙", "Flop"),
              "toy": "🎈", "snack": "🥕"},
    "fish": {"fetch": ("🦆", "Toy"), "treat": ("✨", "Flakes"), "come": ("👋", "Come here"), "nap": ("🌙", "Rest"),
             "toy": "🦆", "snack": "✨"},
    "dragon": {"fetch": ("⚽", "Catch"), "treat": ("🌶️", "Pepper"), "come": ("🫳", "Come here"), "nap": ("🌙", "Curl up"),
               "toy": "⚽", "snack": "🌶️"},
}


def fits(item: Item, kind: str | None) -> bool:
    """A fish has no neck to wear things on."""
    return not (kind == "fish" and item.kind == NECK)


DEFAULT_BEDTIME = "20:00"  # for a kid with no bedtime on their page
DEFAULT_MORNING = "06:00"  # if mornings are set to start at midnight


class ShopError(ValueError):
    """Why something can't be bought, in words for a kid."""


def shows_room(member: Member) -> bool:
    return member.rewards in ("stars", "both")


def spent(db: Session, member: Member) -> int:
    return int(db.scalar(select(func.sum(PetItem.price)).where(PetItem.member_id == member.id)) or 0)


def owned(db: Session, member: Member) -> dict[str, PetItem]:
    return {p.item: p for p in db.scalars(select(PetItem).where(PetItem.member_id == member.id))}


def balance(earned: int, spent_stars: int) -> int:
    """Stars left to spend. Never below zero (an undone chore can take back stars already spent)."""
    return max(0, earned - spent_stars)


def _clock(hhmm: str) -> str:
    h, m = map(int, hhmm.split(":"))
    return f"{(h - 1) % 12 + 1}{':%02d' % m if m else ''} {'AM' if h < 12 else 'PM'}"


def closed(db: Session, household: Household, member: Member, now: datetime) -> dict | None:
    """Is the shop closed for this kid right now? {"why": ..., "opens": "7 AM"} or None."""
    hhmm = now.strftime("%H:%M")
    if household.shop_closed_bedtime:
        bedtime = member.bedtime or DEFAULT_BEDTIME
        morning = household.morning_from if household.morning_from != "00:00" else DEFAULT_MORNING
        if hhmm >= bedtime or hhmm < morning:
            return {"why": "bedtime", "opens": _clock(morning)}
    if household.shop_closed_school_mornings and household.morning_from <= hhmm < household.morning_until:
        today = now.date()
        if is_school_day(today, member, days_off_between(db, today, today)):
            return {"why": "school", "opens": _clock(household.morning_until)}
    return None


def _spot(item: Item, n: int) -> tuple[float, float]:
    """Somewhere to put a new thing so they don't all land in one pile."""
    x = 6 + (n * 23) % 74
    return (x, 14 + (n * 7) % 18) if item.on_wall else (x, 60 + (n * 9) % 20)


def buy(db: Session, household: Household, member: Member, item_id: str, earned: int, level: int,
        now: datetime) -> PetItem:
    item = ITEMS.get(item_id)
    if item is None:
        raise ShopError("That isn't in the shop.")
    if not shows_room(member):
        raise ShopError("The shop is off for you.")
    if closed(db, household, member, now):
        raise ShopError("The shop is closed right now.")
    have = owned(db, member)
    if item_id in have:
        raise ShopError("You have that already.")
    if not fits(item, member.pet_kind):
        raise ShopError("Fish can't wear that.")
    if level < item.level:
        raise ShopError(f"Reach level {item.level} to unlock it.")
    left = balance(earned, spent(db, member))
    if item.price > left:
        raise ShopError(f"{item.price - left} more stars needed.")
    x, y = _spot(item, len(have))
    bought = PetItem(member_id=member.id, item=item_id, price=item.price, x=x, y=y, placed=False)
    db.add(bought)
    use(member, item_id, bought)  # straight into the room, or on
    return bought


def use(member: Member, item_id: str, have: PetItem | None) -> None:
    """Put a thing in the room or take it out; wear it or take it off; wallpaper on or off."""
    item = ITEMS[item_id]
    if item.kind == ROOM and have is not None:
        have.placed = not have.placed
    elif item.kind == WALL:
        member.pet_wall = None if member.pet_wall == item_id else item_id
    elif item.kind == HAT:
        member.pet_hat = None if member.pet_hat == item_id else item_id
    elif item.kind == NECK:
        member.pet_neck = None if member.pet_neck == item_id else item_id


def worn(member: Member, kind: str, have: dict[str, PetItem]) -> str | None:
    """What's on (only if they still own it, and it fits the pet they have now)."""
    item_id = {WALL: member.pet_wall, HAT: member.pet_hat, NECK: member.pet_neck}[kind]
    return item_id if item_id in have and fits(ITEMS[item_id], member.pet_kind) else None


# --- The weekly gift ---------------------------------------------------------------------------

def gift_week_start(household: Household, now: datetime) -> datetime:
    """When this week's gift arrived: the latest Sunday, once mornings start."""
    h, m = map(int, (household.morning_from or "00:00").split(":"))
    sunday = now.date() - timedelta(days=(now.weekday() + 1) % 7)
    start = datetime.combine(sunday, time(h, m), tzinfo=now.tzinfo)
    return start if now >= start else start - timedelta(days=7)


def _gift_choices(db: Session, member: Member, level: int) -> list[Item]:
    have = owned(db, member)
    left = [i for i in CATALOG if i.id not in have and fits(i, member.pet_kind)]
    unlocked = [i for i in left if i.level <= level]
    return unlocked or left


def gift_waiting(db: Session, household: Household, member: Member, level: int, now: datetime) -> bool:
    """Is there a wrapped gift for this kid's pet? One a week; an unopened one just waits."""
    if not (shows_room(member) and member.pet_kind and member.pet_gifts):
        return False
    since = gift_week_start(household, now).astimezone(UTC)
    opened = db.scalar(select(PetItem.id).where(
        PetItem.member_id == member.id, PetItem.price == 0, PetItem.bought_at >= since).limit(1))
    return opened is None and bool(_gift_choices(db, member, level))


def open_gift(db: Session, household: Household, member: Member, level: int, now: datetime,
              rng: random.Random | None = None) -> PetItem | None:
    """Unwrap this week's gift: a random thing they don't have, free. None if there's no gift."""
    if not gift_waiting(db, household, member, level, now):
        return None
    item = (rng or random).choice(_gift_choices(db, member, level))
    have = owned(db, member)
    x, y = _spot(item, len(have))
    gift = PetItem(member_id=member.id, item=item.id, price=0, x=x, y=y, placed=False)
    db.add(gift)
    use(member, item.id, gift)  # straight into the room, or on
    return gift
