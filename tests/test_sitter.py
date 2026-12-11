"""Babysitter codes, the locked babysitter page, tonight's note, the open Welcome screen and
guest notes."""

import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

GREEN, BLUE = "#2f6f5e", "#2563eb"
CODE = "246810"
TZ = ZoneInfo("America/New_York")


def rows(settings, sql):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        return conn.execute(sql).fetchall()


def run(settings, sql):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        conn.execute(sql)


def setup(client):
    client.post("/setup", data={"household_name": "T", "name": "Alex", "color": GREEN,
                                "passcode": CODE, "passcode_confirm": CODE})
    client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    client.post("/portal/sitter/contacts/new", data={"name": "Alex cell", "phone": "555-010-0100"})
    client.post("/portal/sitter", data={"home_address": "12 Example Lane", "bedtime_2": "19:30"})


def add_sitter(client, name="Sarah", code="1357", **extra):
    data = {"name": name, "passcode": code, "passcode_confirm": code, "limit": "always", **extra}
    return client.post("/portal/sitters/new", data=data, follow_redirects=False)


def flat(html):
    return " ".join(html.split())


def test_sitter_unlocks_their_page_and_nothing_else(client, settings):
    setup(client)
    assert add_sitter(client).headers["location"] == "/portal/sitter?notice=saved#codes"
    [(hash_,)] = rows(settings, "SELECT passcode_hash FROM sitter")
    assert hash_.startswith("$argon2") and "1357" not in hash_
    client.post("/portal/lock")

    assert client.get("/sitter", follow_redirects=False).headers["location"] == "/sitter/unlock"
    assert client.get("/sitter/unlock", follow_redirects=False).headers["location"] == "/sitter/unlock/1"
    wrong = client.post("/sitter/unlock/1", data={"passcode": "0000"})
    assert wrong.status_code == 401 and "Wrong code. 4 tries left." in wrong.text
    ok = client.post("/sitter/unlock/1", data={"passcode": "1357"}, follow_redirects=False)
    assert ok.headers["location"] == "/sitter"
    html = flat(client.get("/sitter").text)
    assert "12 Example Lane" in html and "555-010-0100" in html and "bed at 7:30 PM" in html
    assert "Sarah" in html and "Lock &amp; exit" in html
    assert rows(settings, "SELECT last_unlocked_at IS NOT NULL FROM sitter") == [(1,)]

    # The sitter's session opens nothing in the parent portal.
    for url in ["/portal", "/portal/sitter", "/portal/money"]:
        assert client.get(url, follow_redirects=False).headers["location"].startswith("/portal/unlock"), url
    assert client.post("/portal/sitters/new", data={"name": "X", "passcode": "1111", "passcode_confirm": "1111",
                                                    "limit": "always"}, follow_redirects=False).status_code == 303
    assert rows(settings, "SELECT count(*) FROM sitter") == [(1,)]

    client.post("/sitter/lock")
    assert client.get("/sitter", follow_redirects=False).headers["location"] == "/sitter/unlock"


def test_sitter_lockout(client, settings):
    setup(client)
    add_sitter(client)
    client.post("/portal/lock")
    for _ in range(5):
        client.post("/sitter/unlock/1", data={"passcode": "0000"})
    locked = client.post("/sitter/unlock/1", data={"passcode": "1357"})
    assert locked.status_code == 429 and "Too many wrong tries" in locked.text


def test_turning_a_code_off_or_letting_it_end(client, settings):
    setup(client)
    add_sitter(client)
    add_sitter(client, "Grandma", "2468")
    client.post("/portal/lock")
    assert "Who's babysitting?" in client.get("/sitter/unlock").text
    client.post("/sitter/unlock/1", data={"passcode": "1357"})
    assert client.get("/sitter").status_code == 200

    # Turned off: the open session ends at once and the code stops working.
    run(settings, "UPDATE sitter SET enabled = 0 WHERE id = 1")
    assert client.get("/sitter", follow_redirects=False).headers["location"] == "/sitter/unlock"
    assert client.get("/sitter/unlock", follow_redirects=False).headers["location"] == "/sitter/unlock/2"
    assert client.post("/sitter/unlock/1", data={"passcode": "1357"}, follow_redirects=False).headers["location"] == "/sitter/unlock"

    # Past its end time: same.
    past = (datetime.utcnow() - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")
    run(settings, f"UPDATE sitter SET works_until = '{past}' WHERE id = 2")
    assert "no babysitter code set up" in client.get("/sitter/unlock").text


def test_sitter_form(client, settings):
    setup(client)
    bad = add_sitter(client, "", "12")
    assert bad.status_code == 400 and "Type their name" in bad.text and "4 to 8 digits" in bad.text
    past = add_sitter(client, limit="until", until_date="2020-01-01", until_time="12:00")
    assert past.status_code == 400 and "passed yet" in past.text
    tomorrow = (datetime.now(TZ).date() + timedelta(days=1)).isoformat()
    add_sitter(client, limit="until", until_date=tomorrow, until_time="12:00")
    page = client.get("/portal/sitter").text
    assert "Works until" in page and ", 12 PM" in page

    # Editing without a new code keeps the old one; a new code signs out the old session.
    client.post("/portal/sitters/1", data={"name": "Sarah B", "limit": "always", "enabled": "1"})
    [(name, until, enabled)] = rows(settings, "SELECT name, works_until, enabled FROM sitter")
    assert (name, until, enabled) == ("Sarah B", None, 1)
    client.post("/portal/sitters/1", data={"name": "Sarah B", "limit": "always"})  # unchecked: off
    assert "Code is off" in client.get("/portal/sitter").text
    client.post("/portal/sitters/1/remove")
    assert rows(settings, "SELECT count(*) FROM sitter") == [(0,)]


def test_new_code_ends_open_sessions(client, settings):
    setup(client)
    add_sitter(client)
    from fastapi.testclient import TestClient
    sitter_phone = TestClient(client.app)
    sitter_phone.post("/sitter/unlock/1", data={"passcode": "1357"})
    assert sitter_phone.get("/sitter").status_code == 200
    client.post("/portal/sitters/1", data={"name": "Sarah", "passcode": "9753", "passcode_confirm": "9753",
                                           "limit": "always", "enabled": "1"})
    assert sitter_phone.get("/sitter", follow_redirects=False).headers["location"] == "/sitter/unlock"


def test_tonight_note(client, settings):
    setup(client)
    client.post("/portal/sitter/tonight", data={"note": "Pizza money is on the counter."})
    assert "Pizza money is on the counter." in client.get("/sitter").text
    [(until,)] = rows(settings, "SELECT tonight_note_until FROM household")
    noon = datetime.combine(datetime.now(TZ).date() + timedelta(days=1), datetime.min.time().replace(hour=12), tzinfo=TZ)
    assert until.startswith(noon.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%d %H:%M"))
    run(settings, "UPDATE household SET tonight_note_until = '2020-01-01 00:00:00'")
    assert "Pizza money" not in client.get("/sitter").text  # cleared itself
    client.post("/portal/sitter/tonight", data={"note": ""})
    assert rows(settings, "SELECT tonight_note FROM household") == [(None,)]


def test_sitter_can_tick_bedtime_routine(client, settings):
    setup(client)
    client.post("/portal/routines/new", data={"title": "Brush teeth", "periods": "bedtime", "member_ids": "2"})
    add_sitter(client)
    client.post("/portal/lock")
    client.post("/sitter/unlock/1", data={"passcode": "1357"})
    assert "Brush teeth" in client.get("/sitter").text


def test_welcome_screen(client, settings):
    setup(client)
    html = client.get("/guests").text
    assert "Make yourselves at home!" in html and 'href="/sitter"' in html
    assert "Where things are" not in html  # blank sections don't show
    client.post("/portal/welcome", data={"welcome_message": "Hi friends!", "where_things": "Towels: hall closet",
                                         "how_things": "", "pet_notes": "Don't let the cat out"})
    html = client.get("/guests").text
    assert "Hi friends!" in html and "Towels: hall closet" in html and "Don&#39;t let the cat out" in html
    assert "How things work" not in html
    client.post("/portal/lock")
    assert client.post("/portal/welcome", data={"welcome_message": "hacked"}, follow_redirects=False).status_code == 303
    assert "hacked" not in client.get("/guests").text


def test_guest_notes(client, settings):
    setup(client)
    assert client.post("/guests/note", data={"name": "Pat", "text": "Thanks for dinner!"},
                       follow_redirects=False).headers["location"] == "/guests?note=1#note"
    client.post("/guests/note", data={"text": "   "})  # empty: ignored
    assert "The family will see your note" in client.get("/guests?note=1").text
    html = flat(client.get("/portal").text)
    assert "<strong>Pat</strong> left a note" in html and "Thanks for dinner!" in html
    client.post("/portal/notes/1/seen")
    assert "Thanks for dinner!" not in client.get("/portal").text

    for i in range(25):  # only the newest 20 unread are kept
        client.post("/guests/note", data={"text": f"note {i}"})
    assert rows(settings, "SELECT count(*), min(text) FROM guest_note")[0][0] == 20
    assert "note 4<" not in client.get("/portal").text and "note 24" in client.get("/portal").text
