"""The Lists screen: anyone at the wall or on a phone can add and check off items."""

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.deps import get_db, is_wall, redirect, render, require_parent, safe_next
from app import lists as L
from app.lists import MAX_ITEM, MAX_NAME, add_item, all_lists, items_of, toggle
from app.models import FamilyList, ListItem, ListUsual, Member
from app.routes.chores import WALL_RETURN_SECONDS
from app.services import active_members, bump_version, get_household

router = APIRouter()


def _list_or_404(db: Session, list_id: int) -> FamilyList:
    family_list = db.get(FamilyList, list_id)
    if family_list is None:
        raise HTTPException(404, "List not found")
    return family_list


def _item_or_404(db: Session, item_id: int) -> ListItem:
    item = db.get(ListItem, item_id)
    if item is None:
        raise HTTPException(404, "Item not found")
    return item


@router.get("/lists")
def lists_home(request: Request, db: Session = Depends(get_db)):
    lists = all_lists(db)
    if lists:
        return redirect(f"/lists/{lists[0].id}")
    return _page(request, db, None, lists)


@router.get("/lists/{list_id}")
def list_page(request: Request, list_id: int, added: int = 0, db: Session = Depends(get_db)):
    return _page(request, db, _list_or_404(db, list_id), all_lists(db), added=bool(added))


def _page(request: Request, db: Session, current: FamilyList | None, lists, added=False):
    todo, done = items_of(db, current) if current else ([], [])
    counts = dict(db.execute(select(ListItem.list_id, func.count()).where(ListItem.done.is_(False))
                             .group_by(ListItem.list_id)).all())
    return render(
        request,
        "lists/wall.html",
        {
            "household": get_household(db),
            "members": active_members(db),
            "lists": lists,
            "counts": counts,
            "current": current,
            "todo": todo,
            "groups": L.by_section(todo) if current and current.sections else None,
            "sections": L.SECTIONS if current and current.sections else [],
            "quick": L.quick_adds(db, current, todo) if current else [],
            "done": done,
            "added": added,
            "max_item": MAX_ITEM,
            "idle_seconds": WALL_RETURN_SECONDS if is_wall(request) else 0,
        },
    )


@router.post("/lists/{list_id}/items")
def list_add(list_id: int, text: str = Form(""), member_id: str = Form(""), quick: str = Form(""),
             db: Session = Depends(get_db)):
    family_list = _list_or_404(db, list_id)
    who = _member_id(db, member_id)
    if add_item(db, family_list, text, who) is not None:
        bump_version(db)
        db.commit()
    return redirect(f"/lists/{list_id}" if quick else f"/lists/{list_id}?added=1")


def _member_id(db: Session, value: str) -> int | None:
    if not value.isdigit():
        return None
    m = db.get(Member, int(value))
    return m.id if m is not None and m.active else None


@router.post("/lists/items/{item_id}/who")
def item_who(item_id: int, member_id: str = Form(""), db: Session = Depends(get_db)):
    """Who an item is for (or nobody)."""
    item = _item_or_404(db, item_id)
    item.member_id = _member_id(db, member_id)
    bump_version(db)
    db.commit()
    return redirect(f"/lists/{item.list_id}")


@router.post("/lists/items/{item_id}/section")
def item_section(item_id: int, section: str = Form(""), db: Session = Depends(get_db)):
    item = _item_or_404(db, item_id)
    L.set_section(db, item, section)
    bump_version(db)
    db.commit()
    return redirect(f"/lists/{item.list_id}")


@router.post("/lists/usuals/{usual_id}/forget")
def usual_forget(usual_id: int, db: Session = Depends(get_db)):
    """Take a quick-add chip away (it comes back if the item is added again)."""
    usual = db.get(ListUsual, usual_id)
    if usual is None:
        raise HTTPException(404, "Not found")
    usual.hidden = True
    bump_version(db)
    db.commit()
    return redirect(f"/lists/{usual.list_id}")


@router.post("/lists/items/{item_id}/toggle")
def item_toggle(item_id: int, next: str = Form(""), db: Session = Depends(get_db)):
    item = _item_or_404(db, item_id)
    toggle(item)
    bump_version(db)
    db.commit()
    return redirect(safe_next(next, f"/lists/{item.list_id}"))


@router.post("/lists/items/{item_id}/delete")
def item_delete(item_id: int, db: Session = Depends(get_db)):
    item = _item_or_404(db, item_id)
    list_id = item.list_id
    db.delete(item)
    bump_version(db)
    db.commit()
    return redirect(f"/lists/{list_id}")


@router.post("/lists/{list_id}/clear-done")
def list_clear_done(list_id: int, db: Session = Depends(get_db)):
    _list_or_404(db, list_id)
    for item in db.scalars(select(ListItem).where(ListItem.list_id == list_id, ListItem.done.is_(True))):
        db.delete(item)
    bump_version(db)
    db.commit()
    return redirect(f"/lists/{list_id}")


# ---------- Parent portal: managing the lists themselves ----------

LIST_NOTICES = {
    "added": ("List added.", "ok"),
    "saved": ("Saved.", "ok"),
    "removed": ("List deleted.", "ok"),
    "moved": ("Order saved.", "ok"),
}


def _portal_lists(request: Request, db: Session, parent: Member, notice=None, errors=None, values=None, status_code=200):
    lists = all_lists(db)
    counts = dict(
        db.execute(
            select(ListItem.list_id, func.count()).where(ListItem.done.is_(False)).group_by(ListItem.list_id)
        ).all()
    )
    return render(
        request,
        "portal/lists.html",
        {
            "parent": parent,
            "idle_seconds": request.state.idle_seconds,
            "lists": lists,
            "counts": counts,
            "notice": notice,
            "errors": errors or {},
            "values": values or {},
            "max_name": MAX_NAME,
        },
        status_code=status_code,
    )


def _clean_name(name: str) -> tuple[str, str | None]:
    name = " ".join((name or "").split())
    if not 1 <= len(name) <= MAX_NAME:
        return name, f"Enter a name (up to {MAX_NAME} characters)."
    return name, None


@router.get("/portal/lists")
def portal_lists(
    request: Request, notice: str | None = None, parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    return _portal_lists(request, db, parent, notice=LIST_NOTICES.get(notice or ""))


@router.post("/portal/lists/new")
def portal_list_add(
    request: Request, name: str = Form(""), parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    name, error = _clean_name(name)
    if error:
        return _portal_lists(request, db, parent, errors={"new": error}, values={"new": name}, status_code=400)
    lists = all_lists(db)
    order = max((l.sort_order for l in lists), default=-1) + 1
    db.add(FamilyList(household_id=get_household(db).id, name=name, sort_order=order, sections=L.looks_like_shopping(name)))
    bump_version(db)
    db.commit()
    return redirect("/portal/lists?notice=added")


@router.post("/portal/lists/{list_id}")
def portal_list_rename(
    request: Request,
    list_id: int,
    name: str = Form(""),
    parent: Member = Depends(require_parent),
    db: Session = Depends(get_db),
):
    family_list = _list_or_404(db, list_id)
    name, error = _clean_name(name)
    if error:
        return _portal_lists(request, db, parent, errors={list_id: error}, values={list_id: name}, status_code=400)
    family_list.name = name
    bump_version(db)
    db.commit()
    return redirect("/portal/lists?notice=saved")


@router.post("/portal/lists/{list_id}/sections")
def portal_list_sections(list_id: int, on: str = Form(""), parent: Member = Depends(require_parent),
                         db: Session = Depends(get_db)):
    """Sort a list by store section, or not."""
    family_list = _list_or_404(db, list_id)
    family_list.sections = on == "1"
    L.resort(db, family_list)
    bump_version(db)
    db.commit()
    return redirect("/portal/lists?notice=saved")


@router.post("/portal/lists/{list_id}/move")
def portal_list_move(
    list_id: int, direction: str = Form(""), parent: Member = Depends(require_parent), db: Session = Depends(get_db)
):
    lists = all_lists(db)
    index = next((i for i, l in enumerate(lists) if l.id == list_id), None)
    if index is None:
        raise HTTPException(404, "List not found")
    other = index - 1 if direction == "up" else index + 1
    if 0 <= other < len(lists):
        lists[index], lists[other] = lists[other], lists[index]
        for i, l in enumerate(lists):
            l.sort_order = i
        bump_version(db)
        db.commit()
    return redirect("/portal/lists?notice=moved")


@router.post("/portal/lists/{list_id}/remove")
def portal_list_remove(list_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    family_list = _list_or_404(db, list_id)
    db.delete(family_list)  # its items go with it
    bump_version(db)
    db.commit()
    return redirect("/portal/lists?notice=removed")
