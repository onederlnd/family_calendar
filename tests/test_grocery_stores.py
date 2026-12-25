"""Grocery extras: common items to start with, staples, and stores with aisle numbers."""

import html as html_lib
import re

import pytest

from app.lists import STARTERS, aisle_order
from tests.test_lists import add, items, list_id, parent, rows  # noqa: F401  (parent is a fixture)


def gid(settings):
    return list_id(settings, "Groceries")


def quick_chips(html):
    return re.findall(r'class="chip[^"]*" type="submit">\+ ([^<]+)', html)


def list_order(html):
    """Section headers and items in the order the list shows them."""
    main = html.split('class="list-items"', 1)[1].split("</ul>", 1)[0]
    return re.findall(r'class="list-section">.*?</span> ([^<]+)|class="item-text">([^<]+)', main)


# ---------- Common items ----------

def test_a_new_family_starts_with_common_groceries_to_tap(client, settings):
    html = client.get(f"/lists/{gid(settings)}").text
    chips = quick_chips(html)
    assert chips[:4] == ["Milk", "Eggs", "Bread", "Butter"] and len(chips) == 16
    assert items(settings) == []  # buttons, not things on the list
    assert rows(settings, "SELECT count(*) FROM list_usual WHERE list_id = ?", gid(settings))[0][0] == len(STARTERS)
    # To-do doesn't get groceries
    assert rows(settings, "SELECT count(*) FROM list_usual WHERE list_id = ?", list_id(settings, "To-do"))[0][0] == 0


def test_what_you_use_comes_before_the_starters(client, settings):
    add(client, settings, "Seltzer")
    assert quick_chips(client.get(f"/lists/{gid(settings)}").text)[0] != "Seltzer"  # it's on the list
    client.post(f"/lists/items/{rows(settings, 'SELECT id FROM list_item')[0][0]}/delete")
    assert quick_chips(client.get(f"/lists/{gid(settings)}").text)[0] == "Seltzer"


def test_fill_in_common_items_keeps_ones_taken_off(client, settings, parent):
    g = gid(settings)
    rows(settings, "DELETE FROM list_usual WHERE text IN ('Milk', 'Eggs')")
    hidden = rows(settings, "SELECT id FROM list_usual WHERE text = 'Bread'")[0][0]
    client.post(f"/lists/usuals/{hidden}/forget")
    assert "Fill in Common Items (2)" in client.get(f"/portal/lists/{g}/staples").text
    resp = client.post(f"/portal/lists/{g}/starters", follow_redirects=True)
    assert "Common items added" in resp.text
    assert rows(settings, "SELECT hidden FROM list_usual WHERE text = 'Bread'") == [(1,)]
    assert {r[0] for r in rows(settings, "SELECT text FROM list_usual")} >= {"Milk", "Eggs"}
    assert "already have all" in client.post(f"/portal/lists/{g}/starters", follow_redirects=True).text


# ---------- Staples ----------

def staple_ids(settings, *names):
    marks = ",".join("?" * len(names))
    return [str(r[0]) for r in rows(settings, f"SELECT id FROM list_usual WHERE text IN ({marks})", *names)]


def test_staples_go_on_with_one_tap(client, settings, parent):
    g = gid(settings)
    client.post(f"/portal/lists/{g}/staples", data={"staple": staple_ids(settings, "Milk", "Eggs", "Bananas")})
    add(client, settings, "Milk")
    html = client.get(f"/lists/{g}").text
    assert "Add Staples (2)" in html and "Eggs<span class=\"staple-star\"" in html.replace("\n", "")
    client.post(f"/lists/{g}/staples")
    assert sorted(t for t, _ in items(settings)) == ["Bananas", "Eggs", "Milk"]
    assert "Add staples" not in client.get(f"/lists/{g}").text
    # unticking takes it off the staples
    client.post(f"/portal/lists/{g}/staples", data={"staple": staple_ids(settings, "Milk")})
    assert rows(settings, "SELECT text FROM list_usual WHERE staple") == [("Milk",)]


def test_anyone_can_add_staples_but_only_parents_pick_them(client, settings, parent):
    g = gid(settings)
    client.post(f"/portal/lists/{g}/staples", data={"staple": staple_ids(settings, "Milk")})
    client.post("/portal/lock")
    resp = client.post(f"/portal/lists/{g}/staples", data={"staple": staple_ids(settings, "Eggs")}, follow_redirects=False)
    assert resp.headers["location"].startswith("/portal/unlock")
    assert rows(settings, "SELECT text FROM list_usual WHERE staple") == [("Milk",)]
    client.post(f"/lists/{g}/staples")
    assert items(settings) == [("Milk", 0)]


# ---------- Stores and aisles ----------

def set_aisle(client, settings, aisle, section, *names, scope=None, store="1"):
    """Tap an aisle in the pop-up: for a section, or for items on the list."""
    ids = [str(rows(settings, "SELECT id FROM list_item WHERE text = ?", n)[0][0]) for n in names]
    return client.post(f"/lists/{gid(settings)}/aisle", follow_redirects=False, data={
        "store_id": store, "section": section, "item_ids": ",".join(ids),
        "scope": scope or ("items" if names else "section"), "aisle": aisle})


def aisles(settings):
    return rows(settings, "SELECT kind, key, aisle FROM store_aisle ORDER BY kind, key")


def make_kroger(client, settings):
    client.post("/portal/stores/new", data={"name": "Kroger"})
    for section, aisle in [("dairy", "12"), ("bakery", "3"), ("pantry", "7"), ("frozen", "Back")]:
        set_aisle(client, settings, aisle, section)


def test_aisle_order():
    assert sorted(["12", "Deli", None, "3", "5-7", "Back", "Front"], key=aisle_order) == ["Front", "3", "5-7", "12", "Back", "Deli", None]


def test_a_store_sorts_the_list_in_walking_order(client, settings, parent):
    make_kroger(client, settings)
    for t in ["Milk", "Bananas", "Ice cream", "Bread", "Rice", "Peanut butter", "Batteries"]:
        add(client, settings, t)
    set_aisle(client, settings, "5", "pantry", "Peanut butter")
    assert aisles(settings) == [("item", "peanut butter", "5"), ("section", "bakery", "3"), ("section", "dairy", "12"),
                                ("section", "frozen", "Back"), ("section", "pantry", "7")]
    g = gid(settings)
    assert "Aisle" not in client.get(f"/lists/{g}").text.split('class="list-items"', 1)[1]  # no store picked: plain sections
    client.post(f"/lists/{g}/store", data={"store_id": "1"})
    html = client.get(f"/lists/{g}").text
    flat = [html_lib.unescape(a or b).strip() for a, b in list_order(html)]
    # peanut butter isn't with the rest of the pantry: it comes when you walk past it
    assert flat == ["Produce", "Bananas", "Bakery", "Bread", "Pantry", "Peanut butter", "Pantry", "Rice", "Dairy & eggs",
                    "Milk", "Frozen", "Ice cream", "Household", "Batteries"]
    assert "<span>Aisle 5</span>" in html and "<span>Back</span>" in html and "<span>+ Aisle</span>" in html


def test_a_new_store_has_an_aisle_button_on_every_section(client, settings, parent):
    client.post("/portal/stores/new", data={"name": "Kroger"})
    add(client, settings, "Milk")
    g = gid(settings)
    assert 'id="aisle-pop"' not in client.get(f"/lists/{g}").text  # no store picked
    client.post(f"/lists/{g}/store", data={"store_id": "1"})
    html = client.get(f"/lists/{g}").text
    assert 'id="aisle-pop"' in html and "<span>+ Aisle</span>" in html and "aisles.js" in html


def test_changing_and_forgetting_an_aisle(client, settings, parent):
    client.post("/portal/stores/new", data={"name": "Kroger"})
    add(client, settings, "Rice")
    set_aisle(client, settings, "7", "pantry")
    set_aisle(client, settings, "8", "pantry")
    assert aisles(settings) == [("section", "pantry", "8")]
    resp = set_aisle(client, settings, "4", "pantry", "Rice")
    assert "#item-" in resp.headers["location"]  # back to the item, wherever it moved
    assert aisles(settings) == [("item", "rice", "4"), ("section", "pantry", "8")]
    # "All Pantry" from an item moves the item along
    set_aisle(client, settings, "9", "pantry", "Rice", scope="section")
    assert aisles(settings) == [("section", "pantry", "9")]
    set_aisle(client, settings, "", "pantry")  # Not Sure
    assert aisles(settings) == []


def test_aisle_taps_that_make_no_sense_change_nothing(client, settings, parent):
    client.post("/portal/stores/new", data={"name": "Kroger"})
    assert set_aisle(client, settings, "3", "nonsense").status_code == 303
    assert set_aisle(client, settings, "3", "dairy", store="99").status_code == 404
    assert set_aisle(client, settings, "3", "dairy", store="").status_code == 404
    assert aisles(settings) == []
    set_aisle(client, settings, "x" * 50, "dairy")
    assert aisles(settings) == [("section", "dairy", "x" * 12)]


def test_anyone_can_switch_stores_and_tap_aisles_but_not_change_stores(client, settings, parent):
    make_kroger(client, settings)
    client.post("/portal/stores/new", data={"name": "Costco"})
    client.post("/portal/lock")
    g = gid(settings)
    client.post(f"/lists/{g}/store", data={"store_id": "2"})
    assert rows(settings, "SELECT store_id FROM family_list WHERE id = ?", g) == [(2,)]
    html = client.get(f"/lists/{g}").text
    assert "Any Store" in html and "Kroger" in html and 'aria-pressed="true">Costco' in html
    aisle_id = rows(settings, "SELECT id FROM store_aisle WHERE key = 'dairy'")[0][0]
    for url, data in [("/portal/stores/new", {"name": "X"}), ("/portal/stores/1", {"name": "X"}),
                      ("/portal/stores/1/remove", {}), (f"/portal/stores/1/aisles/{aisle_id}/remove", {})]:
        assert client.post(url, data=data, follow_redirects=False).headers["location"].startswith("/portal/unlock")
    assert rows(settings, "SELECT name FROM store ORDER BY id") == [("Kroger",), ("Costco",)]
    set_aisle(client, settings, "14", "dairy")  # saved for the store on the page, not the one picked since
    assert rows(settings, "SELECT store_id, aisle FROM store_aisle WHERE key = 'dairy'") == [(1, "14")]
    client.post(f"/lists/{g}/store", data={"store_id": ""})
    assert rows(settings, "SELECT store_id FROM family_list WHERE id = ?", g) == [(None,)]


def test_parents_see_the_aisles_so_far_and_can_remove_one(client, settings, parent):
    make_kroger(client, settings)
    html = client.get("/portal/stores/1").text
    assert "Aisle 12" in html and "Dairy &amp; eggs" in html and html.index("Aisle 3<") < html.index("Aisle 12<")
    client.post("/portal/stores/1", data={"name": "Kroger West"})
    assert len(aisles(settings)) == 4  # renaming keeps the aisles
    aisle_id = rows(settings, "SELECT id FROM store_aisle WHERE key = 'dairy'")[0][0]
    assert "Aisle removed" in client.post(f"/portal/stores/1/aisles/{aisle_id}/remove", follow_redirects=True).text
    assert ("section", "dairy", "12") not in aisles(settings)


def test_deleting_a_store(client, settings, parent):
    make_kroger(client, settings)
    g = gid(settings)
    client.post(f"/lists/{g}/store", data={"store_id": "1"})
    assert "Store deleted" in client.post("/portal/stores/1/remove", follow_redirects=True).text
    assert rows(settings, "SELECT count(*) FROM store_aisle") == [(0,)]
    assert rows(settings, "SELECT store_id FROM family_list WHERE id = ?", g) == [(None,)]
    assert client.get(f"/lists/{g}").status_code == 200


def test_store_name_is_checked_and_escaped(client, settings, parent):
    assert client.post("/portal/stores/new", data={"name": "  "}).status_code == 400
    client.post("/portal/stores/new", data={"name": "<b>Shop</b>"})
    assert client.post("/portal/stores/1", data={"name": ""}).status_code == 400
    add(client, settings, "Milk")
    html = client.get(f"/lists/{gid(settings)}").text
    assert "&lt;b&gt;Shop&lt;/b&gt;" in html and "<b>Shop</b>" not in html


def test_lists_without_store_sections_have_no_stores_or_staples(client, settings, parent):
    client.post("/portal/stores/new", data={"name": "Kroger"})
    todo = list_id(settings, "To-do")
    html = client.get(f"/lists/{todo}").text
    assert "Any Store" not in html and "Add staples" not in html
    assert client.get(f"/portal/lists/{todo}/staples").status_code == 404


def test_the_walls_store_link_lands_on_stores_after_the_passcode(client, settings, parent):
    html = client.get(f"/lists/{gid(settings)}").text
    assert 'href="/portal/stores"' in html and "add your stores" in html
    client.post("/portal/lock")
    resp = client.get("/portal/stores", follow_redirects=False)
    assert resp.headers["location"] == "/portal/unlock"
    unlocked = client.post("/portal/unlock/1", data={"passcode": "246810"}, follow_redirects=False)
    assert unlocked.headers["location"] == "/portal/stores"
    assert client.get("/portal/stores", follow_redirects=False).headers["location"] == "/portal/lists#stores"
    # used once: the next unlock goes to the parents' home
    client.post("/portal/lock")
    assert client.post("/portal/unlock/1", data={"passcode": "246810"}, follow_redirects=False).headers["location"] == "/portal"


def test_unlocking_never_goes_off_to_another_page_kind(client, settings, parent):
    client.post("/portal/lock")
    client.cookies.set("fc_next", "//evil.example")
    assert client.post("/portal/unlock/1", data={"passcode": "246810"}, follow_redirects=False).headers["location"] == "/portal"
    client.post("/portal/lock")
    client.cookies.set("fc_next", "/lists/1")
    assert client.post("/portal/unlock/1", data={"passcode": "246810"}, follow_redirects=False).headers["location"] == "/portal"


def test_parents_home_shows_stores_on_the_lists_tile(client, settings, parent):
    assert "Lists &amp; Stores" in client.get("/portal").text and "add stores for aisles" in client.get("/portal").text
    client.post("/portal/stores/new", data={"name": "Kroger"})
    assert "1 store" in client.get("/portal").text
