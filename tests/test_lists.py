import sqlite3

import pytest

GREEN = "#2f6f5e"
CODE = "246810"


def rows(settings, sql, *args):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        return conn.execute(sql, args).fetchall()


def list_id(settings, name):
    return rows(settings, "SELECT id FROM family_list WHERE name = ?", name)[0][0]


def items(settings, name="Groceries"):
    return rows(settings, "SELECT text, done FROM list_item WHERE list_id = ? ORDER BY id", list_id(settings, name))


def add(client, settings, text, name="Groceries"):
    return client.post(f"/lists/{list_id(settings, name)}/items", data={"text": text}, follow_redirects=False)


@pytest.fixture
def parent(client):
    client.post("/setup", data={"household_name": "Testers", "name": "Alex", "color": GREEN,
                                "passcode": CODE, "passcode_confirm": CODE})


# ---------- Using lists (no passcode needed) ----------

def test_new_household_has_starter_lists(client, settings):
    assert rows(settings, "SELECT name FROM family_list ORDER BY sort_order") == [("Groceries",), ("To-do",)]
    resp = client.get("/lists", follow_redirects=False)
    assert resp.headers["location"] == f"/lists/{list_id(settings, 'Groceries')}"
    html = client.get("/lists", follow_redirects=True).text
    assert "Groceries" in html and "To-do" in html and "Nothing on the list" in html
    assert 'class="nav-btn active" href="/lists"' in html


def test_add_check_off_and_put_back(client, settings):
    resp = add(client, settings, "  Milk   2%  ")
    assert resp.headers["location"].endswith("?added=1")
    assert items(settings) == [("Milk 2%", 0)]
    html = client.get(resp.headers["location"]).text
    assert "Milk 2%" in html and "autofocus" in html

    (item_id,) = rows(settings, "SELECT id FROM list_item")[0]
    client.post(f"/lists/items/{item_id}/toggle")
    assert items(settings) == [("Milk 2%", 1)]
    assert "Got It (1)" in client.get(f"/lists/{list_id(settings, 'Groceries')}").text
    client.post(f"/lists/items/{item_id}/toggle")
    assert items(settings) == [("Milk 2%", 0)]


def test_no_duplicates_and_re_adding_brings_it_back(client, settings):
    add(client, settings, "Eggs")
    add(client, settings, "eggs")
    assert items(settings) == [("Eggs", 0)]
    (item_id,) = rows(settings, "SELECT id FROM list_item")[0]
    client.post(f"/lists/items/{item_id}/toggle")
    add(client, settings, "EGGS")
    assert items(settings) == [("Eggs", 0)]


def test_same_item_can_be_on_two_lists(client, settings):
    add(client, settings, "Batteries")
    add(client, settings, "Batteries", name="To-do")
    assert items(settings) == [("Batteries", 0)] and items(settings, "To-do") == [("Batteries", 0)]


def test_blank_and_long_items(client, settings):
    add(client, settings, "   ")
    assert items(settings) == []
    add(client, settings, "x" * 500)
    assert items(settings) == [("x" * 120, 0)]


def test_remove_item_and_clear_checked(client, settings):
    for t in ["Bread", "Jam", "Butter"]:
        add(client, settings, t)
    ids = dict(rows(settings, "SELECT text, id FROM list_item"))
    client.post(f"/lists/items/{ids['Bread']}/delete")
    client.post(f"/lists/items/{ids['Jam']}/toggle")
    add(client, settings, "Tea", name="To-do")
    tea = rows(settings, "SELECT id FROM list_item WHERE text = 'Tea'")[0][0]
    client.post(f"/lists/items/{tea}/toggle")
    client.post(f"/lists/{list_id(settings, 'Groceries')}/clear-done")
    assert items(settings) == [("Butter", 0)]
    assert items(settings, "To-do") == [("Tea", 1)]  # other lists untouched


def test_missing_things_are_404(client, settings):
    assert client.get("/lists/999").status_code == 404
    assert client.post("/lists/999/items", data={"text": "x"}).status_code == 404
    assert client.post("/lists/items/999/toggle").status_code == 404
    assert client.post("/lists/items/999/delete").status_code == 404


def test_list_changes_refresh_the_wall(client, settings):
    before = client.get("/api/version").json()["version"]
    add(client, settings, "Apples")
    assert client.get("/api/version").json()["version"] > before


def test_text_is_escaped(client, settings):
    add(client, settings, "<script>alert(1)</script>")
    html = client.get(f"/lists/{list_id(settings, 'Groceries')}").text
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html


# ---------- Managing lists (parents) ----------

def test_managing_lists_needs_the_portal(client, settings, parent):
    client.post("/portal/lock")
    assert client.get("/portal/lists").url.path.startswith("/portal/unlock")
    gid = list_id(settings, "Groceries")
    for url, data in [("/portal/lists/new", {"name": "X"}), (f"/portal/lists/{gid}", {"name": "X"}),
                      (f"/portal/lists/{gid}/remove", {}), (f"/portal/lists/{gid}/move", {"direction": "down"})]:
        assert client.post(url, data=data, follow_redirects=False).headers["location"].startswith("/portal/unlock")
    assert rows(settings, "SELECT name FROM family_list ORDER BY sort_order") == [("Groceries",), ("To-do",)]


def test_add_rename_move_delete_lists(client, settings, parent):
    assert "Groceries" in client.get("/portal/lists").text
    client.post("/portal/lists/new", data={"name": "  Hardware   store "})
    hw = list_id(settings, "Hardware store")
    client.post(f"/portal/lists/{hw}", data={"name": "Costco"})
    client.post(f"/portal/lists/{hw}/move", data={"direction": "up"})
    assert rows(settings, "SELECT name FROM family_list ORDER BY sort_order") == [("Groceries",), ("Costco",), ("To-do",)]
    client.post(f"/portal/lists/{hw}/move", data={"direction": "up"})
    client.post(f"/portal/lists/{hw}/move", data={"direction": "up"})  # already first: no change
    assert rows(settings, "SELECT name FROM family_list ORDER BY sort_order")[0] == ("Costco",)

    add(client, settings, "Paper towels", name="Costco")
    client.post(f"/portal/lists/{hw}/remove")
    assert rows(settings, "SELECT name FROM family_list ORDER BY sort_order") == [("Groceries",), ("To-do",)]
    assert rows(settings, "SELECT COUNT(*) FROM list_item") == [(0,)]


def test_list_name_validation(client, settings, parent):
    resp = client.post("/portal/lists/new", data={"name": "   "})
    assert resp.status_code == 400 and "Enter a name" in resp.text
    gid = list_id(settings, "Groceries")
    resp = client.post(f"/portal/lists/{gid}", data={"name": "x" * 41})
    assert resp.status_code == 400
    assert rows(settings, "SELECT COUNT(*) FROM family_list") == [(2,)]


def test_no_lists_left(client, settings, parent):
    for (lid,) in rows(settings, "SELECT id FROM family_list"):
        client.post(f"/portal/lists/{lid}/remove")
    html = client.get("/lists").text
    assert "No lists yet" in html


# ---------- Store sections, quick add, who it's for, counts ----------

def test_guessing_store_sections():
    from app.lists import guess_section
    assert [guess_section(t) for t in ("2% milk", "Ice cream", "Bananas", "Orange juice", "Peanut butter",
                                       "Paper towels", "Poster board")] == [
        "dairy", "frozen", "produce", "drinks", "pantry", "household", "other"]


def test_groceries_sort_by_section_and_remember_a_move(client, settings, parent):
    assert rows(settings, "SELECT name, sections FROM family_list ORDER BY sort_order") == [("Groceries", 1), ("To-do", 0)]
    for t in ("Milk", "Bananas", "Poster board"):
        add(client, settings, t)
    add(client, settings, "Call the dentist", name="To-do")
    assert rows(settings, "SELECT text, section FROM list_item ORDER BY id") == [
        ("Milk", "dairy"), ("Bananas", "produce"), ("Poster board", "other"), ("Call the dentist", None)]
    html = client.get(f"/lists/{list_id(settings, 'Groceries')}").text
    assert html.index("Produce") < html.index("Bananas") < html.index("Dairy &amp; eggs") < html.index("Milk") < html.index("Poster board")

    (board,) = rows(settings, "SELECT id FROM list_item WHERE text = 'Poster board'")
    client.post(f"/lists/items/{board[0]}/section", data={"section": "household"})
    client.post(f"/lists/items/{board[0]}/toggle")
    client.post(f"/lists/{list_id(settings, 'Groceries')}/clear-done")
    add(client, settings, "poster board")  # remembered where it goes
    assert rows(settings, "SELECT section FROM list_item WHERE lower(text) = 'poster board'") == [("household",)]


def test_quick_add_chips_are_things_added_before(client, settings, parent):
    gid = list_id(settings, "Groceries")
    for t in ("Milk", "Bread", "Milk"):
        add(client, settings, t)
    for (iid,) in rows(settings, "SELECT id FROM list_item"):
        client.post(f"/lists/items/{iid}/toggle")
    client.post(f"/lists/{gid}/clear-done")
    html = client.get(f"/lists/{gid}").text
    assert "Quick Add" in html and html.index("+ Milk") < html.index("+ Bread")  # most used first
    r = client.post(f"/lists/{gid}/items", data={"text": "Milk", "quick": "1"}, follow_redirects=False)
    assert r.headers["location"] == f"/lists/{gid}"
    html = client.get(f"/lists/{gid}").text
    assert "+ Milk" not in html and "+ Bread" in html  # already on the list
    (usual,) = rows(settings, "SELECT id FROM list_usual WHERE key = 'bread'")
    client.post(f"/lists/usuals/{usual[0]}/forget")
    assert "+ Bread" not in client.get(f"/lists/{gid}").text


def test_items_for_someone_show_on_their_page(client, settings, parent):
    client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": "#2563eb"})
    sam = rows(settings, "SELECT id FROM member WHERE name = 'Sam'")[0][0]
    add(client, settings, "Poster board")
    (item,) = rows(settings, "SELECT id FROM list_item")
    client.post(f"/lists/items/{item[0]}/who", data={"member_id": str(sam)})
    assert "On the List for Me" in client.get(f"/people/{sam}").text
    r = client.post(f"/lists/items/{item[0]}/toggle", data={"next": f"/people/{sam}"}, follow_redirects=False)
    assert r.headers["location"] == f"/people/{sam}"
    assert "On the List for Me" not in client.get(f"/people/{sam}").text


def test_counts_on_the_wall(client, settings, parent):
    add(client, settings, "Milk")
    add(client, settings, "Eggs")
    today = client.get("/").text
    assert 'class="nav-count"' in today and "Groceries · 2 items" in today  # in Later Today


def test_parents_turn_sections_on_and_off(client, settings, parent):
    client.post("/portal/unlock", data={"passcode": CODE})
    add(client, settings, "Milk", name="To-do")
    client.post(f"/portal/lists/{list_id(settings, 'To-do')}/sections", data={"on": "1"})
    assert rows(settings, "SELECT section FROM list_item") == [("dairy",)]
    client.post(f"/portal/lists/{list_id(settings, 'To-do')}/sections", data={"on": "0"})
    assert rows(settings, "SELECT section FROM list_item") == [(None,)]


def test_lists_page_fills_the_screen_even_when_empty(client, settings, parent):
    # Without this the empty list squeezes up and the bottom buttons stretch to fill the page.
    assert 'class="wall no-today-bar' in client.get(f"/lists/{list_id(settings, 'Groceries')}").text
