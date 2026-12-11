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
    assert "Got it (1)" in client.get(f"/lists/{list_id(settings, 'Groceries')}").text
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
