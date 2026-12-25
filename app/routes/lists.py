"""The Lists screen: anyone at the wall or on a phone can add and check off items."""

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.deps import get_db, is_wall, redirect, render, require_parent, safe_next
from app import lists as L
from app.lists import MAX_ITEM, MAX_NAME, add_item, all_lists, items_of, toggle
from app.models import FamilyList, ListItem, ListUsual, Member, Store, StoreAisle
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
    shopping = bool(current and current.sections)
    stores = L.all_stores(db) if shopping else []
    store = db.get(Store, current.store_id) if shopping and current.store_id else None
    if store is not None:
        groups = L.by_aisle(todo, store)
    else:
        groups = L.by_section(todo) if shopping else None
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
            "groups": groups,
            "stores": stores,
            "store": store,
            "aisle_label": L.aisle_label,
            "aisle_numbers": L.AISLE_NUMBERS,
            "aisle_places": L.AISLE_PLACES,
            "staples": len(L.staples_missing(db, current, todo)) if shopping else 0,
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


@router.post("/lists/{list_id}/store")
def list_store(list_id: int, store_id: str = Form(""), db: Session = Depends(get_db)):
    """Which store we're shopping at (anyone can switch)."""
    family_list = _list_or_404(db, list_id)
    store = db.get(Store, int(store_id)) if store_id.isdigit() else None
    family_list.store_id = store.id if store is not None else None
    bump_version(db)
    db.commit()
    return redirect(f"/lists/{list_id}")


@router.post("/lists/{list_id}/aisle")
def list_aisle(list_id: int, store_id: str = Form(""), section: str = Form(""), item_ids: str = Form(""),
               scope: str = Form("section"), aisle: str = Form(""), db: Session = Depends(get_db)):
    """Remember where something is, tapped while shopping (anyone can): a whole section, or only
    some items. A blank aisle forgets it. The store comes from the page that was tapped, in case
    someone has switched stores since."""
    family_list = _list_or_404(db, list_id)
    store = _store_or_404(db, int(store_id) if store_id.isdigit() else 0)
    ids = [int(i) for i in item_ids.split(",") if i.isdigit()]
    items = [i for i in items_of(db, family_list)[0] if i.id in ids]
    for item in items:  # moving a whole section takes these items along
        L.set_aisle(store, "item", item.text, aisle if scope == "items" else "")
    if scope == "section" and section in L.SECTION_INFO:
        L.set_aisle(store, "section", section, aisle)
    bump_version(db)
    db.commit()
    return redirect(f"/lists/{list_id}" + (f"#item-{items[0].id}" if items else ""))


@router.post("/lists/{list_id}/staples")
def list_add_staples(list_id: int, db: Session = Depends(get_db)):
    family_list = _list_or_404(db, list_id)
    if L.add_staples(db, family_list):
        bump_version(db)
        db.commit()
    return redirect(f"/lists/{list_id}")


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
    "store-added": ("Store added. Pick it on the list, then tap aisles as you shop.", "ok"),
    "store-removed": ("Store deleted.", "ok"),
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
            "stores": L.all_stores(db),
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


# ---------- Parent portal: staples and common items ----------


def _shopping_list_or_404(db: Session, list_id: int) -> FamilyList:
    family_list = _list_or_404(db, list_id)
    if not family_list.sections:
        raise HTTPException(404, "Turn on store sections for this list first")
    return family_list


@router.get("/portal/lists/{list_id}/staples")
def portal_staples(request: Request, list_id: int, notice: str | None = None,
                   parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    family_list = _shopping_list_or_404(db, list_id)
    notices = {"saved": ("Staples saved.", "ok"), "filled": ("Common items added to quick add.", "ok"),
               "none": ("You already have all the common items.", "ok")}
    return render(request, "portal/staples.html", {
        "parent": parent, "idle_seconds": request.state.idle_seconds, "list": family_list,
        "usuals": L.usuals_of(db, family_list), "notice": notices.get(notice or ""),
        "missing_starters": sum(1 for t in L.STARTERS if L._usual(db, family_list, t) is None),
    })


@router.post("/portal/lists/{list_id}/staples")
async def portal_staples_save(request: Request, list_id: int, parent: Member = Depends(require_parent),
                              db: Session = Depends(get_db)):
    family_list = _shopping_list_or_404(db, list_id)
    picked = {int(v) for v in (await request.form()).getlist("staple") if str(v).isdigit()}
    for usual in L.usuals_of(db, family_list):
        usual.staple = usual.id in picked
    bump_version(db)
    db.commit()
    return redirect(f"/portal/lists/{list_id}/staples?notice=saved")


@router.post("/portal/lists/{list_id}/starters")
def portal_starters(list_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    family_list = _shopping_list_or_404(db, list_id)
    added = L.add_starters(db, family_list)
    bump_version(db)
    db.commit()
    return redirect(f"/portal/lists/{list_id}/staples?notice={'filled' if added else 'none'}")


# ---------- Parent portal: stores and their aisles ----------

def _store_or_404(db: Session, store_id: int) -> Store:
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(404, "Store not found")
    return store


@router.get("/portal/stores")
def portal_stores(parent: Member = Depends(require_parent)):
    """Straight to the Stores part of the Lists page (the wall's "add your stores" link)."""
    return redirect("/portal/lists#stores")


@router.post("/portal/stores/new")
def portal_store_add(request: Request, name: str = Form(""), parent: Member = Depends(require_parent),
                     db: Session = Depends(get_db)):
    name, error = _clean_name(name)
    if error:
        return _portal_lists(request, db, parent, errors={"store": error}, values={"store": name}, status_code=400)
    order = max((st.sort_order for st in L.all_stores(db)), default=-1) + 1
    store = Store(household_id=get_household(db).id, name=name, sort_order=order)
    db.add(store)
    bump_version(db)
    db.commit()
    return redirect(f"/portal/stores/{store.id}?notice=store-added")


def _store_page(request, db, parent, store, notice=None, error=None, status_code=200):
    aisles = [{"id": a.id, "aisle": L.aisle_label(a.aisle), "order": L.aisle_order(a.aisle),
               "name": a.text if a.kind == "item" else L.SECTION_INFO[a.key]["name"],
               "pic": "" if a.kind == "item" else L.SECTION_INFO[a.key]["pic"]}
              for a in store.aisles if a.kind == "item" or a.key in L.SECTION_INFO]
    aisles.sort(key=lambda a: (a["order"], a["name"].casefold()))
    return render(request, "portal/store.html", {
        "parent": parent, "idle_seconds": request.state.idle_seconds, "store": store, "aisles": aisles,
        "notice": notice, "error": error, "max_name": MAX_NAME,
    }, status_code=status_code)


@router.get("/portal/stores/{store_id}")
def portal_store(request: Request, store_id: int, notice: str | None = None,
                 parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    notices = dict(LIST_NOTICES, forgot=("Aisle removed.", "ok"))
    return _store_page(request, db, parent, _store_or_404(db, store_id), notice=notices.get(notice or ""))


@router.post("/portal/stores/{store_id}")
def portal_store_save(request: Request, store_id: int, name: str = Form(""), parent: Member = Depends(require_parent),
                      db: Session = Depends(get_db)):
    store = _store_or_404(db, store_id)
    name, error = _clean_name(name)
    if error:
        return _store_page(request, db, parent, store, error=error, status_code=400)
    store.name = name
    bump_version(db)
    db.commit()
    return redirect(f"/portal/stores/{store.id}?notice=saved")


@router.post("/portal/stores/{store_id}/aisles/{aisle_id}/remove")
def portal_aisle_remove(store_id: int, aisle_id: int, parent: Member = Depends(require_parent),
                        db: Session = Depends(get_db)):
    aisle = db.get(StoreAisle, aisle_id)
    if aisle is not None and aisle.store_id == store_id:
        db.delete(aisle)
        bump_version(db)
        db.commit()
    return redirect(f"/portal/stores/{store_id}?notice=forgot")


@router.post("/portal/stores/{store_id}/remove")
def portal_store_remove(store_id: int, parent: Member = Depends(require_parent), db: Session = Depends(get_db)):
    db.delete(_store_or_404(db, store_id))  # lists shopping there go back to plain sections
    bump_version(db)
    db.commit()
    return redirect("/portal/lists?notice=store-removed")
