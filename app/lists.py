"""Shared family lists: groceries, to-dos, anything."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import FamilyList, Household, ListItem
from app.timeutil import utcnow

DEFAULT_LISTS = ["Groceries", "To-do"]
MAX_ITEM = 120
MAX_NAME = 40


def add_default_lists(db: Session, household: Household) -> None:
    for i, name in enumerate(DEFAULT_LISTS):
        db.add(FamilyList(household_id=household.id, name=name, sort_order=i))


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


def add_item(db: Session, family_list: FamilyList, text: str) -> ListItem | None:
    """Add an item. Adding something already on the list doesn't duplicate it; adding
    something already checked off puts it back on the list."""
    text = clean_text(text)
    if not text:
        return None
    existing = db.scalars(select(ListItem).where(ListItem.list_id == family_list.id)).all()
    for item in existing:
        if item.text.casefold() == text.casefold():
            if item.done:
                item.done, item.done_at = False, None
                item.created_at = utcnow()  # back to the top
            return item
    item = ListItem(list_id=family_list.id, text=text)
    db.add(item)
    return item


def toggle(item: ListItem) -> None:
    item.done = not item.done
    item.done_at = utcnow() if item.done else None
