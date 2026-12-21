import sqlite3
from datetime import timedelta

import pytest

import app.security as security
from app.timeutil import utcnow

GREEN = "#2f6f5e"
BLUE = "#2563eb"


def setup_parent(client, name="Alex", code="246810"):
    return client.post(
        "/setup",
        data={"household_name": "The Testers", "name": name, "color": GREEN,
              "passcode": code, "passcode_confirm": code},
        follow_redirects=False,
    )


def member_rows(settings):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        return conn.execute("SELECT id, name, role, passcode_hash, active FROM member ORDER BY id").fetchall()


def advance_clock(monkeypatch, **delta):
    later = utcnow() + timedelta(**delta)
    monkeypatch.setattr(security, "utcnow", lambda: later)


# ---------- Setup ----------

def test_fresh_install_sends_portal_to_setup(client):
    resp = client.get("/portal")
    assert resp.url.path == "/setup"
    assert "Welcome" in resp.text


def test_setup_creates_parent_and_unlocks_portal(client, settings):
    resp = setup_parent(client)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/portal?notice=welcome"

    home = client.get("/portal")
    assert home.status_code == 200
    assert "Hi Alex" in home.text and "/portal/family" in home.text
    assert "Alex" in client.get("/portal/family").text

    [(_, name, role, passcode_hash, active)] = member_rows(settings)
    assert (name, role, active) == ("Alex", "parent", 1)
    assert passcode_hash.startswith("$argon2") and "246810" not in passcode_hash

    wall = client.get("/")
    assert "The Testers" in wall.text and "Alex" in wall.text


def test_setup_only_works_once(client, settings):
    setup_parent(client)
    client.post("/portal/lock")
    resp = setup_parent(client, name="Intruder", code="111111")
    assert resp.headers["location"] == "/portal"
    assert [r[1] for r in member_rows(settings)] == ["Alex"]


@pytest.mark.parametrize(
    "code,confirm,message",
    [("12", "12", "4 to 8 digits"), ("12ab56", "12ab56", "4 to 8 digits"),
     ("123456789", "123456789", "4 to 8 digits"), ("246810", "135790", "didn&#39;t match"), ("123456", "123456", "too easy to guess")],
)
def test_setup_rejects_bad_passcodes(client, code, confirm, message):
    resp = client.post("/setup", data={"household_name": "X", "name": "Alex", "color": GREEN,
                                       "passcode": code, "passcode_confirm": confirm})
    assert resp.status_code == 400
    assert message in resp.text


# ---------- Unlocking ----------

def test_portal_requires_unlock(client):
    setup_parent(client)
    client.post("/portal/lock")
    resp = client.get("/portal", follow_redirects=False)
    assert resp.status_code == 303 and resp.headers["location"] == "/portal/unlock"


def test_unlock_with_right_and_wrong_passcode(client, settings):
    setup_parent(client)
    client.post("/portal/lock")
    parent_id = member_rows(settings)[0][0]

    # One parent: skip the picker and go straight to their keypad.
    assert client.get("/portal/unlock").url.path == f"/portal/unlock/{parent_id}"

    wrong = client.post(f"/portal/unlock/{parent_id}", data={"passcode": "000000"})
    assert wrong.status_code == 401 and "4 tries left" in wrong.text

    right = client.post(f"/portal/unlock/{parent_id}", data={"passcode": "246810"}, follow_redirects=False)
    assert right.headers["location"] == "/portal"
    assert client.get("/portal").status_code == 200


def test_lockout_after_five_wrong_tries(client, settings, monkeypatch):
    setup_parent(client)
    client.post("/portal/lock")
    parent_id = member_rows(settings)[0][0]

    for _ in range(4):
        client.post(f"/portal/unlock/{parent_id}", data={"passcode": "000000"})
    fifth = client.post(f"/portal/unlock/{parent_id}", data={"passcode": "000000"})
    assert fifth.status_code == 429 and "30 seconds" in fifth.text

    # Even the right code is refused while locked out.
    locked = client.post(f"/portal/unlock/{parent_id}", data={"passcode": "246810"})
    assert locked.status_code == 429

    # After the lockout passes, the right code works and resets the counter.
    advance_clock(monkeypatch, seconds=31)
    ok = client.post(f"/portal/unlock/{parent_id}", data={"passcode": "246810"}, follow_redirects=False)
    assert ok.status_code == 303


def test_lockouts_grow_longer(client, settings, monkeypatch):
    setup_parent(client)
    client.post("/portal/lock")
    parent_id = member_rows(settings)[0][0]
    for _ in range(5):
        client.post(f"/portal/unlock/{parent_id}", data={"passcode": "000000"})
    advance_clock(monkeypatch, seconds=31)
    sixth = client.post(f"/portal/unlock/{parent_id}", data={"passcode": "000000"})
    assert sixth.status_code == 429 and "60 seconds" in sixth.text


# ---------- Sessions ----------

def test_wall_session_locks_after_two_idle_minutes(client, monkeypatch):
    client.get("/?kiosk=1")  # mark this browser as the wall
    setup_parent(client)
    advance_clock(monkeypatch, minutes=3)
    assert client.get("/portal").url.path.startswith("/portal/unlock")


def test_phone_session_survives_short_idle(client, monkeypatch):
    setup_parent(client)
    advance_clock(monkeypatch, minutes=3)
    assert client.get("/portal").url.path == "/portal"
    advance_clock(monkeypatch, minutes=20)
    assert client.get("/portal").url.path.startswith("/portal/unlock")


def test_lock_ends_session(client):
    setup_parent(client)
    resp = client.post("/portal/lock", follow_redirects=False)
    assert resp.headers["location"] == "/"
    assert client.get("/portal").url.path.startswith("/portal/unlock")


# ---------- Members ----------

def test_add_kid_and_second_parent(client, settings):
    setup_parent(client)
    resp = client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE},
                       follow_redirects=False)
    assert resp.headers["location"] == "/portal/family?notice=added"

    no_code = client.post("/portal/members/new", data={"name": "Jo", "role": "parent", "color": BLUE})
    assert no_code.status_code == 400 and "4 to 8 digits" in no_code.text

    client.post("/portal/members/new", data={"name": "Jo", "role": "parent", "color": BLUE,
                                             "passcode": "1357", "passcode_confirm": "1357"})
    rows = member_rows(settings)
    assert [(r[1], r[2]) for r in rows] == [("Alex", "parent"), ("Sam", "kid"), ("Jo", "parent")]
    assert rows[1][3] is None  # kids have no passcode

    # Two parents now: the picker shows both.
    client.post("/portal/lock")
    picker = client.get("/portal/unlock")
    assert "unlocking?" in picker.text and "Alex" in picker.text and "Jo" in picker.text


def test_member_form_rejects_bad_input(client):
    setup_parent(client)
    resp = client.post("/portal/members/new", data={"name": "  ", "role": "kid", "color": "#000000"})
    assert resp.status_code == 400
    assert "Enter a name" in resp.text and "Pick a color" in resp.text


def test_edit_member_and_change_passcode(client, settings):
    setup_parent(client)
    parent_id = member_rows(settings)[0][0]
    client.post(f"/portal/members/{parent_id}", data={"name": "Alexis", "color": BLUE,
                                                      "passcode": "8642", "passcode_confirm": "8642"})
    assert member_rows(settings)[0][1] == "Alexis"

    client.post("/portal/lock")
    old = client.post(f"/portal/unlock/{parent_id}", data={"passcode": "246810"})
    assert old.status_code == 401
    new = client.post(f"/portal/unlock/{parent_id}", data={"passcode": "8642"}, follow_redirects=False)
    assert new.status_code == 303


def test_edit_without_passcode_keeps_it(client, settings):
    setup_parent(client)
    before = member_rows(settings)[0][3]
    client.post(f"/portal/members/{member_rows(settings)[0][0]}", data={"name": "Alex", "color": BLUE})
    assert member_rows(settings)[0][3] == before


def test_remove_rules(client, settings):
    setup_parent(client)
    client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    alex_id, sam_id = member_rows(settings)[0][0], member_rows(settings)[1][0]

    me = client.post(f"/portal/members/{alex_id}/remove", follow_redirects=False)
    assert me.headers["location"] == "/portal/family?notice=cant_remove_self"

    kid = client.post(f"/portal/members/{sam_id}/remove", follow_redirects=False)
    assert kid.headers["location"] == "/portal/family?notice=removed"
    assert member_rows(settings)[1][4] == 0  # deactivated, not deleted
    assert "Sam" not in client.get("/").text
    assert client.get(f"/portal/members/{sam_id}").status_code == 404


def test_removed_parent_loses_access(client, settings):
    setup_parent(client)
    client.post("/portal/members/new", data={"name": "Jo", "role": "parent", "color": BLUE,
                                             "passcode": "1357", "passcode_confirm": "1357"})
    jo_id = member_rows(settings)[1][0]
    client.post(f"/portal/members/{jo_id}/remove")
    resp = client.get(f"/portal/unlock/{jo_id}", follow_redirects=False)
    assert resp.headers["location"] == "/portal/unlock"


def test_member_pages_need_unlock(client, settings):
    setup_parent(client)
    client.post("/portal/lock")
    for method, url in [("get", "/portal/members/new"), ("post", "/portal/members/new"),
                        ("get", "/portal/members/1"), ("post", "/portal/members/1/remove")]:
        resp = getattr(client, method)(url, follow_redirects=False)
        assert resp.headers["location"] == "/portal/unlock", url


def test_yellow_is_a_member_color(client, settings):
    setup_parent(client)
    resp = client.post("/portal/members/new", data={"name": "Sunny", "role": "kid", "color": "#eab308"},
                       follow_redirects=False)
    assert resp.status_code == 303
    assert ("Sunny", "kid") in [(r[1], r[2]) for r in member_rows(settings)]
    assert "Yellow" in client.get("/portal/members/new?role=kid").text


# ---------- Portal home: "Needs You" and tiles ----------

def test_home_shows_what_needs_you_and_approves_in_place(client, settings):
    setup_parent(client)
    assert "All caught up" in client.get("/portal").text
    client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    client.post("/portal/chores/new", data={"title": "Feed the dog", "reward": "1.50", "assignee_ids": "2", "schedule": "daily"})
    client.get("/chores")
    client.post("/chores/1/done")

    html = " ".join(client.get("/portal").text.split())
    assert "Needs You" in html and "<strong>Sam</strong> did <strong>Feed the dog</strong>" in html
    assert "1 chore · 1 to approve" in html  # the Chores tile
    resp = client.post("/portal/approvals/1/approve", data={"next": "/portal"}, follow_redirects=False)
    assert resp.headers["location"] == "/portal?notice=approved"  # back home, not to the Chores page
    html = client.get("/portal?notice=approved").text
    assert "All caught up" in html and "$1.50 saved up in total" in html


def test_approvals_only_return_to_portal_pages(client, settings):
    setup_parent(client)
    client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    client.post("/portal/chores/new", data={"title": "Feed the dog", "reward": "1", "assignee_ids": "2", "schedule": "daily"})
    client.get("/chores")
    client.post("/chores/1/done")
    resp = client.post("/portal/approvals/1/send-back", data={"next": "https://example.com/"}, follow_redirects=False)
    assert resp.headers["location"] == "/portal/chores?notice=sent_back"
    client.post("/chores/1/done")
    resp = client.post("/portal/approvals/approve-all", data={"next": "/portal"}, follow_redirects=False)
    assert resp.headers["location"] == "/portal?notice=approved_all"


def test_home_asks_to_fix_google(client, settings):
    from app.models import GoogleAccount
    setup_parent(client)
    with client.app.state.session_factory() as db:
        db.add(GoogleAccount(household_id=1, member_id=1, email="alex@example.invalid", refresh_token_enc="x", status="reconnect"))
        db.commit()
    html = client.get("/portal").text
    assert "needs alex@example.invalid to sign in again" in html and 'href="/portal/google">Fix' in html
    assert "tile warn" in html


def test_new_portal_pages(client, settings):
    setup_parent(client)
    html = client.get("/portal").text
    for href in ["/portal/family", "/portal/chores", "/portal/routines", "/portal/money", "/portal/google",
                 "/portal/lists", "/portal/screen", "/portal/app"]:
        assert f'href="{href}"' in html, href
        assert client.get(href).status_code == 200, href
    assert "Add Kid" in client.get("/portal/family").text
    app_page = client.get("/portal/app").text
    for pane in ('id="updates"', 'id="backups"', 'id="screen"', 'id="passcode"', 'id="about"'):
        assert pane in app_page, pane
    assert 'href="/portal/weather"' in app_page and "Night Mode" in app_page
    client.post("/portal/lock")
    for href in ["/portal/family", "/portal/app"]:
        assert client.get(href, follow_redirects=False).headers["location"].startswith("/portal/unlock")


def test_parents_pages_share_the_touch_layout(client, settings):
    setup_parent(client)
    client.post("/portal/members/new", data={"role": "kid", "name": "Sam", "color": "#2563eb"})
    kid = sqlite3.connect(settings.database_url.removeprefix("sqlite:///")).execute("SELECT id FROM member WHERE name = 'Sam'").fetchone()[0]
    # Every Parents page has the back link and title in one row, and the big-control wrapper.
    for href in ["/portal/family", "/portal/chores", "/portal/lists", "/portal/sitter", "/portal/wifi",
                 f"/portal/members/{kid}"]:
        html = client.get(href).text
        assert 'class="touch-page"' in html and "touch-head" in html, href
        assert "js/osk.js" in html, href  # the wall's on-screen keyboard
    # Long forms: one form split over sections of a pager, a Save bar on each, and remove
    # kept apart and confirmed.
    member = client.get(f"/portal/members/{kid}").text
    assert 'class="form pager-group"' in member and member.count('class="save-bar"') == 2
    assert 'data-tab="Basics"' in member and 'data-tab="Rewards &amp; Wall"' in member and 'data-tab="Two Homes"' in member
    assert 'form="remove-member"' in member and 'id="remove-member"' in member and "data-confirm=" in member
    # Pages with several sections get a menu of their sections (page.js), each with an icon.
    for href, tabs in [("/portal/routines", ["Morning", "Bedtime", "Add Routine"]),
                       ("/portal/house", ["Trash &amp; Recycling", "Add a Pickup", "Wi-Fi", "Guests Screen",
                                              "Tonight's Note", "Sitter Codes", "Kids' Notes", "Phone Numbers",
                                              "House Rules"]),
                       ("/portal/lists", ["Lists", "Stores"]),
                       ("/portal/school", ["School Calendar"])]:
        html = client.get(href).text
        assert 'class="pager" data-pager' in html, href
        for t in tabs:
            assert f'data-tab="{t}"' in html, (href, t)
        assert html.count("data-icon=") >= len(tabs), href
    # Chores is a section-menu page too (page.js adds the menu down the left).
    chores = client.get("/portal/chores").text
    assert 'class="pager" data-pager' in chores and 'data-tab="Chores"' in chores and 'data-tab="Stars &amp; Jar"' in chores
    assert 'data-tab="Approvals"' not in chores  # approvals sit on the chores themselves now
    # The event form gets the same treatment, with Where and Notes folded away.
    event = client.get("/events/new?next=/portal").text
    assert 'class="touch-page"' in event and 'class="save-bar"' in event and "<summary>Where and Notes</summary>" in event
    assert "js/osk.js" in event
    # Labels read in Title Case; sentences stay as they are.
    assert ">Add Event</button>" in event
    assert "<span>Family Member</span>" in client.get("/portal/add").text


def test_a_new_parent_sees_how_parents_works_once(client):
    setup_parent(client)
    assert "parents-intro" not in client.get("/portal").text  # the one who set it up
    client.post("/portal/members/new", data={"name": "Jo", "role": "parent", "color": BLUE,
                                             "passcode": "8642", "passcode_confirm": "8642"})
    client.post("/portal/lock")
    client.post("/portal/unlock/2", data={"passcode": "8642"})
    html = client.get("/portal").text
    assert "Welcome to Parents, Jo" in html and "data-pop-on-load" in html and "Needs You" in html
    assert client.post("/portal/intro/seen", follow_redirects=False).headers["location"] == "/portal"
    assert "parents-intro" not in client.get("/portal").text
