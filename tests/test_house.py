"""Trash night, the guest Wi-Fi QR code and the babysitter page."""

import sqlite3
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.house import names, next_pickup
from app.models import Pickup

GREEN, BLUE, PINK = "#2f6f5e", "#2563eb", "#db2777"
CODE = "246810"
TZ = ZoneInfo("America/New_York")


def today() -> date:
    return datetime.now(TZ).date()


def rows(settings, sql):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        return conn.execute(sql).fetchall()


def setup(client):
    client.post("/setup", data={"household_name": "T", "name": "Alex", "color": GREEN,
                                "passcode": CODE, "passcode_confirm": CODE})
    client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    client.post("/portal/members/new", data={"name": "Kim", "role": "kid", "color": PINK})


def flat(html: str) -> str:
    return " ".join(html.split())


# ---------- Pickup dates ----------

def test_next_pickup_weekly_and_every_other_week():
    thu = date(2026, 12, 3)  # a Thursday
    weekly = Pickup(name="Trash", icon="🗑️", next_date=thu, every_weeks=1)
    other = Pickup(name="Recycling", icon="♻️", next_date=thu, every_weeks=2)
    assert next_pickup(weekly, date(2026, 11, 20)) == thu  # before the first one: the first one
    assert next_pickup(weekly, thu) == thu
    assert next_pickup(weekly, date(2026, 12, 4)) == date(2026, 12, 10)
    assert next_pickup(weekly, date(2026, 12, 10)) == date(2026, 12, 10)
    assert next_pickup(other, date(2026, 12, 4)) == date(2026, 12, 17)  # skips the 10th
    assert next_pickup(other, date(2026, 12, 17)) == date(2026, 12, 17)
    assert next_pickup(other, date(2026, 12, 18)) == date(2026, 12, 31)


def test_names():
    p = lambda n: Pickup(name=n)
    assert names([p("Trash")]) == "Trash"
    assert names([p("Trash"), p("Recycling")]) == "Trash and Recycling"
    assert names([p("Trash"), p("Recycling"), p("Yard waste")]) == "Trash, Recycling and Yard waste"


# ---------- Trash night on the wall ----------

def test_trash_night_banner(client, settings):
    setup(client)
    tomorrow = today() + timedelta(days=1)
    assert "pickup-banner" not in client.get("/").text
    client.post("/portal/pickups/new", data={"name": "Trash", "icon": "🗑️", "next_date": tomorrow.isoformat(), "every_weeks": "1"})
    client.post("/portal/pickups/new", data={"name": "Recycling", "icon": "♻️",
                                             "next_date": (tomorrow + timedelta(days=7)).isoformat(), "every_weeks": "2"})
    html = flat(client.get("/").text)
    # Only this week's pickup; the banner waits for the evening (the clock script shows it).
    assert "Tonight: take out the <strong>trash</strong>" in html and "recycling" not in html.lower().split("tonight")[1][:80]
    assert f'data-pickup="tonight-{tomorrow}" data-show-from="17:00" hidden' in html
    assert "It's Out" in html
    client.post("/portal/pickups/time", data={"reminder_from": "18:30"})
    assert 'data-show-from="18:30"' in client.get("/chores").text  # on every wall screen
    # The House tile says what's next.
    assert "Trash goes out tonight" in client.get("/portal").text


def test_pickup_day_morning_banner(client, settings):
    setup(client)
    client.post("/portal/pickups/new", data={"name": "Yard waste", "icon": "🍂", "next_date": today().isoformat(), "every_weeks": "1"})
    html = flat(client.get("/").text)
    assert "<strong>Yard waste</strong> pickup is today" in html and 'data-show-until="10:00"' in html


def test_pickup_form_checks_and_remove(client, settings):
    setup(client)
    bad = client.post("/portal/pickups/new", data={"name": "", "icon": "💣", "next_date": "soon", "every_weeks": "3"})
    assert bad.status_code == 400
    for msg in ["Give it a name", "Pick a picture", "Pick the next pickup day", "Pick how often"]:
        assert msg in bad.text
    client.post("/portal/pickups/new", data={"name": "Trash", "icon": "🗑️", "next_date": "2026-12-03", "every_weeks": "2"})
    page = client.get("/portal/pickups").text
    assert "Every other week on Thursdays" in page
    client.post("/portal/pickups/time", data={"reminder_from": "25:00"})  # ignored
    assert rows(settings, "SELECT pickup_reminder_from FROM household") == [("17:00",)]
    client.post("/portal/pickups/1/remove")
    assert rows(settings, "SELECT count(*) FROM pickup") == [(0,)]


# ---------- Guest Wi-Fi ----------

def test_wifi_qr_and_password_stored_encrypted(client, settings):
    setup(client)
    assert "No guest Wi-Fi saved yet" in client.get("/guests").text
    short = client.post("/portal/wifi", data={"name": "HomeNet", "password": "short", "security": "WPA"})
    assert short.status_code == 400 and "8 to 63 characters" in short.text
    client.post("/portal/wifi", data={"name": "HomeNet", "password": "correct horse battery", "security": "WPA"})
    [(enc,)] = rows(settings, "SELECT wifi_password_enc FROM household")
    assert enc and "correct horse" not in enc  # not readable in the database or a backup

    html = client.get("/guests").text
    assert '<svg' in html and 'class="qr"' in html and "HomeNet" in html
    assert 'data-secret="correct horse battery"' in html  # behind "Show password"

    # Leaving the password blank keeps it.
    client.post("/portal/wifi", data={"name": "HomeNet2", "password": "", "security": "WPA"})
    assert 'data-secret="correct horse battery"' in client.get("/guests").text
    assert "Saved. Leave blank to keep it." in client.get("/portal/wifi").text
    assert "correct horse" not in client.get("/portal/wifi").text  # never sent back to the form

    client.post("/portal/wifi/off")
    assert rows(settings, "SELECT wifi_name, wifi_password_enc FROM household") == [(None, None)]
    assert "No guest Wi-Fi saved yet" in client.get("/guests").text


def test_wifi_qr_payload():
    """Special characters in the network name and password are escaped in the QR code."""
    import segno.helpers
    data = segno.helpers.make_wifi_data(ssid="My;Net", password="p:ss", security="WPA", hidden=False)
    assert data == r"WIFI:T:WPA;S:My\;Net;P:p\:ss;;"


def test_open_network_needs_no_password(client, settings):
    setup(client)
    client.post("/portal/wifi", data={"name": "Cafe", "password": "", "security": "nopass"})
    html = client.get("/guests").text
    assert 'class="qr"' in html and "data-secret" not in html


# ---------- Babysitter ----------

def test_sitter_info_stays_off_the_open_screen(client, settings):
    setup(client)
    bad = client.post("/portal/sitter/contacts/new", data={"name": "", "phone": "call me"})
    assert bad.status_code == 400 and "Who is it?" in bad.text and "Type a phone number" in bad.text
    client.post("/portal/sitter/contacts/new", data={"name": "Mom's cell", "phone": "555-010-0199"})
    client.post("/portal/sitter", data={
        "home_address": "12 Example Lane", "sitter_notes": "Screens off by 7.\nDog out at 8.",
        "bedtime_2": "19:30", "care_notes_2": "Peanut allergy: EpiPen in the kitchen drawer",
        "bedtime_3": "bogus", "care_notes_3": "",
    })
    assert rows(settings, "SELECT name, bedtime, care_notes FROM member WHERE role='kid' ORDER BY id") == [
        ("Sam", "19:30", "Peanut allergy: EpiPen in the kitchen drawer"), ("Kim", None, None)]

    open_screen = client.get("/guests").text
    for private in ["12 Example Lane", "555-010-0199", "Peanut", "Screens off"]:
        assert private not in open_screen, private

    # A parent can preview the babysitter page.
    html = flat(client.get("/sitter").text)
    assert "This is what babysitters see" in html
    assert "12 Example Lane" in html and 'href="tel:911"' in html
    assert "Mom&#39;s cell" in html and 'href="tel:555-010-0199"' in html
    assert "bed at 7:30 PM" in html and "Peanut allergy" in html and "Screens off by 7." in html

    client.post("/portal/sitter/contacts/1/remove")
    assert rows(settings, "SELECT count(*) FROM sitter_contact") == [(0,)]


def test_house_pages_need_a_parent_but_guests_screen_does_not(client, settings):
    setup(client)
    assert 'href="/guests"' in client.get("/").text
    assert 'href="/portal/house"' in client.get("/portal").text
    for href in ["/portal/house", "/portal/pickups", "/portal/wifi", "/portal/sitter"]:
        assert client.get(href).status_code == 200, href
    client.post("/portal/lock")
    for href in ["/portal/house", "/portal/pickups", "/portal/wifi", "/portal/sitter"]:
        assert client.get(href, follow_redirects=False).headers["location"].startswith("/portal/unlock"), href
    for url, data in [("/portal/wifi", {"name": "X", "password": "12345678", "security": "WPA"}),
                      ("/portal/pickups/new", {"name": "T", "icon": "🗑️", "next_date": "2026-12-03", "every_weeks": "1"}),
                      ("/portal/sitter/contacts/new", {"name": "A", "phone": "555"})]:
        assert client.post(url, data=data, follow_redirects=False).status_code in (303, 401, 403), url
    assert rows(settings, "SELECT wifi_name FROM household") == [(None,)]
    assert rows(settings, "SELECT count(*) FROM pickup") == [(0,)]
    assert client.get("/guests").status_code == 200


def test_old_house_pages_redirect_to_their_section(client):
    setup(client)
    for old, section in [("/portal/pickups", "#trash"), ("/portal/wifi", "#wifi"),
                         ("/portal/guests", "#guests"), ("/portal/sitter", "#codes")]:
        resp = client.get(old, follow_redirects=False)
        assert resp.status_code == 303 and resp.headers["location"].endswith(section), old
        assert resp.headers["location"].startswith("/portal/house"), old
