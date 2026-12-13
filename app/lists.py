"""Shared family lists: groceries, to-dos, anything."""

from sqlalchemy import select
from sqlalchemy.orm import Session

import re

from app.models import FamilyList, Household, ListItem, ListUsual
from app.timeutil import utcnow

DEFAULT_LISTS = ["Groceries", "To-do"]
MAX_ITEM = 120
MAX_NAME = 40
QUICK_CHIPS = 16

# Store sections, in the order you walk a typical store: (key, name, picture, words that pick it).
SECTIONS = [
    ("produce", "Produce", "🥦", ("apple", "banana", "orange", "lemon", "lime", "grape", "berry", "berries", "strawberr",
                                 "blueberr", "melon", "peach", "pear", "plum", "cherr", "avocado", "tomato", "potato",
                                 "onion", "garlic", "carrot", "celery", "lettuce", "spinach", "kale", "salad",
                                 "broccoli", "cauliflower", "cucumber", "pepper", "zucchini", "squash", "corn",
                                 "mushroom", "herb", "cilantro", "basil", "parsley", "ginger", "fruit", "veg")),
    ("bakery", "Bakery", "🍞", ("bread", "bagel", "bun", "roll", "tortilla", "muffin", "croissant", "pita", "baguette", "cake")),
    ("dairy", "Dairy & eggs", "🥛", ("milk", "cheese", "yogurt", "yoghurt", "butter", "cream", "egg", "sour cream",
                                    "cottage", "creamer")),
    ("meat", "Meat & fish", "🥩", ("chicken", "beef", "pork", "turkey", "ham", "bacon", "sausage", "steak", "mince",
                                  "ground", "fish", "salmon", "tuna steak", "shrimp", "hot dog", "deli", "salami", "lunch meat")),
    ("frozen", "Frozen", "🧊", ("frozen", "ice cream", "popsicle", "ice", "waffles", "pizza")),
    ("pantry", "Pantry", "🥫", ("rice", "pasta", "noodle", "flour", "sugar", "salt", "oil", "vinegar", "sauce", "ketchup",
                               "mustard", "mayo", "beans", "soup", "can", "cereal", "oat", "peanut butter", "jam", "jelly",
                               "honey", "syrup", "spice", "baking", "tuna", "broth", "stock", "coffee", "tea")),
    ("snacks", "Snacks", "🍪", ("chips", "crackers", "cookie", "candy", "chocolate", "snack", "popcorn", "pretzel",
                               "granola", "nuts", "goldfish", "fruit snacks")),
    ("drinks", "Drinks", "🧃", ("juice", "orange juice", "apple juice", "grape juice", "soda", "water", "pop", "beer", "wine", "sparkling", "lemonade", "gatorade")),
    ("household", "Household", "🧻", ("paper towel", "toilet paper", "tissue", "napkin", "trash bag", "garbage bag",
                                     "foil", "plastic wrap", "ziploc", "bags", "detergent", "soap", "dish", "sponge",
                                     "bleach", "cleaner", "battery", "batteries", "light bulb", "dog food", "cat food",
                                     "litter", "pet food")),
    ("care", "Personal care", "🧴", ("shampoo", "conditioner", "toothpaste", "toothbrush", "deodorant", "lotion",
                                    "sunscreen", "razor", "diaper", "wipes", "band-aid", "bandaid", "medicine", "vitamin",
                                    "floss", "tampon", "pad")),
    ("other", "Other", "🛒", ()),
]
SECTION_KEYS = [k for k, _, _, _ in SECTIONS]
SECTION_INFO = {k: {"key": k, "name": n, "pic": p} for k, n, p, _ in SECTIONS}
SHOPPING_WORDS = ("grocer", "shop", "store", "market")


def guess_section(text: str) -> str:
    """The store section an item is probably in ("2% milk" -> dairy); "other" if nothing fits.
    The longest matching word wins, so "ice cream" is frozen rather than dairy."""
    words = text.casefold()
    best, best_len = "other", 0
    for key, _, _, keys in SECTIONS:
        for w in keys:
            if len(w) > best_len and re.search(rf"\b{re.escape(w)}", words):
                best, best_len = key, len(w)
    return best


def looks_like_shopping(name: str) -> bool:
    return any(w in name.casefold() for w in SHOPPING_WORDS)


def add_default_lists(db: Session, household: Household) -> None:
    for i, name in enumerate(DEFAULT_LISTS):
        db.add(FamilyList(household_id=household.id, name=name, sort_order=i, sections=looks_like_shopping(name)))


def all_lists(db: Session) -> list[FamilyList]:
    return list(db.scalars(select(FamilyList).order_by(FamilyList.sort_order, FamilyList.id)))


def items_of(db: Session, family_list: FamilyList) -> tuple[list[ListItem], list[ListItem]]:
    """(to get, already got): newest first, checked ones most recently checked first."""
    items = db.scalars(select(ListItem).where(ListItem.list_id == family_list.id))
    todo, done = [], []
    for item in items:
        (done if item.done else todo).append(item)
    todo.sort(key=lambda i: (i.created_at, i.id), reverse=True)
    done.sort(key=lambda i: (i.done_at or i.created_at, i.id), reverse=True)
    return todo, done


def clean_text(text: str) -> str:
    return " ".join((text or "").split())[:MAX_ITEM]


def _usual(db: Session, family_list: FamilyList, text: str) -> ListUsual | None:
    return db.scalar(select(ListUsual).where(ListUsual.list_id == family_list.id, ListUsual.key == text.casefold()))


def add_item(db: Session, family_list: FamilyList, text: str, member_id: int | None = None) -> ListItem | None:
    """Add an item. Adding something already on the list doesn't duplicate it; adding
    something already checked off puts it back on the list. Either way it counts towards
    the quick-add chips, and remembers the section it was last put in."""
    text = clean_text(text)
    if not text:
        return None
    usual = _usual(db, family_list, text)
    if usual is None:
        usual = ListUsual(list_id=family_list.id, key=text.casefold(), text=text, uses=0)
        db.add(usual)
    usual.uses += 1
    usual.last_used = utcnow()
    usual.hidden = False
    section = (usual.section or guess_section(text)) if family_list.sections else None

    existing = db.scalars(select(ListItem).where(ListItem.list_id == family_list.id)).all()
    for item in existing:
        if item.text.casefold() == text.casefold():
            if item.done:
                item.done, item.done_at = False, None
                item.created_at = utcnow()  # back to the top
                item.section = section
            if member_id:
                item.member_id = member_id
            return item
    item = ListItem(list_id=family_list.id, text=text, section=section, member_id=member_id or None)
    db.add(item)
    return item


def set_section(db: Session, item: ListItem, section: str) -> None:
    """Move an item to another section, and remember it for next time."""
    if section not in SECTION_INFO:
        return
    item.section = section
    family_list = db.get(FamilyList, item.list_id)
    usual = _usual(db, family_list, item.text)
    if usual is not None:
        usual.section = section


def quick_adds(db: Session, family_list: FamilyList, on_list: list[ListItem]) -> list[ListUsual]:
    """Things added before and not on the list now, most used first."""
    there = {i.text.casefold() for i in on_list}
    usuals = db.scalars(
        select(ListUsual).where(ListUsual.list_id == family_list.id, ListUsual.hidden.is_(False))
        .order_by(ListUsual.uses.desc(), ListUsual.last_used.desc())
    )
    return [u for u in usuals if u.key not in there][:QUICK_CHIPS]


def by_section(items: list[ListItem]) -> list[dict]:
    """Items grouped in store order: [{"key", "name", "pic", "items"}]."""
    groups = {k: [] for k in SECTION_KEYS}
    for item in items:
        groups[item.section if item.section in groups else "other"].append(item)
    for g in groups.values():
        g.sort(key=lambda i: i.text.casefold())
    return [dict(SECTION_INFO[k], items=v) for k, v in groups.items() if v]


def open_count(db: Session, family_list: FamilyList | None = None) -> int:
    q = select(ListItem).where(ListItem.done.is_(False))
    if family_list is not None:
        q = q.where(ListItem.list_id == family_list.id)
    return len(db.scalars(q).all())


def for_member(db: Session, member_id: int) -> list[ListItem]:
    """What's on the lists for someone, oldest first."""
    return list(db.scalars(select(ListItem).where(ListItem.member_id == member_id, ListItem.done.is_(False))
                           .order_by(ListItem.created_at)))


def resort(db: Session, family_list: FamilyList) -> None:
    """Sections were turned on or off: sort what's on the list, or unsort it."""
    for item in db.scalars(select(ListItem).where(ListItem.list_id == family_list.id)):
        if not family_list.sections:
            item.section = None
        elif item.section is None:
            usual = _usual(db, family_list, item.text)
            item.section = (usual.section if usual and usual.section else None) or guess_section(item.text)


def toggle(item: ListItem) -> None:
    item.done = not item.done
    item.done_at = utcnow() if item.done else None


def summary(db: Session) -> list[dict]:
    """Lists with something still on them, in order, with how many."""
    out = []
    for family_list in all_lists(db):
        n = open_count(db, family_list)
        if n:
            out.append({"id": family_list.id, "name": family_list.name, "count": n})
    return out
