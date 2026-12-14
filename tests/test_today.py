"""The wall's Today board (a sticker card per person) and the fridge-notes week."""

import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.models import PETS

GREEN, BLUE, PINK = "#2f6f5e", "#2563eb", "#db2777"
CODE = "246810"
TZ = ZoneInfo("America/New_York")


def today():
    return datetime.now(TZ).date()


def times(settings, morning_until, bedtime_from):
    """Pin the household's routine times, so tests don't depend on the clock."""
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        conn.execute("UPDATE household SET morning_until = ?, bedtime_from = ?", (morning_until, bedtime_from))


def morning(settings):
    times(settings, "23:59", "23:59")  # morning all day: Morning is open


def daytime(settings):
    times(settings, "00:00", "24:00")  # never morning, never bedtime: both routines fold


def bedtime(settings):
    times(settings, "00:00", "00:00")  # always bedtime: Bedtime is open


def setup(client):
    client.post("/setup", data={"household_name": "T", "name": "Alex", "color": GREEN,
                                "passcode": CODE, "passcode_confirm": CODE})
    client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    client.post("/portal/members/new", data={"name": "Kim", "role": "kid", "color": PINK})


def add_event(client, title, member_ids=(), all_day=False):
    data = {"title": title, "start_date": today().isoformat(), "start_time": "" if all_day else "15:30",
            "end_date": "", "end_time": "", "next": "/", "member_ids": [str(i) for i in member_ids]}
    if all_day:
        data["all_day"] = "1"
    return client.post("/events/new", data=data, follow_redirects=False)


def card(html, name):
    """The HTML of one person's sticker card."""
    return html.split(f"aria-label=\"{name}'s day\"")[1].split("</section>")[0]


def test_a_card_for_everyone_with_their_own_events(client):
    setup(client)
    add_event(client, "Soccer", [2])
    add_event(client, "Grandma visits", [], all_day=True)  # a whole-family event
    html = client.get("/").text
    for name in ["Alex", "Sam", "Kim"]:
        assert f"aria-label=\"{name}'s day\"" in html
    assert "Soccer" in card(html, "Sam") and "3:30 PM" in card(html, "Sam")
    assert "Soccer" not in card(html, "Kim") and "Nothing planned" not in card(html, "Kim")
    family = html.split('class="family-col"')[1].split("</aside>")[0]
    assert "Later Today" in family and "Grandma visits" in family and "All Day" in family
    assert 'href="/people/2"' in card(html, "Sam")
    assert "member-chips" not in html  # the cards replace the name chips here
    for nav in ['href="/">Today', 'href="/week">Week']:
        assert nav in html


def add_chores(client, *titles, stars=None):
    for title in titles:
        data = {"title": title, "reward": "", "assignee_ids": "2", "schedule": "daily"}
        if stars is not None:
            data["stars"] = str(stars)
        client.post("/portal/chores/new", data=data)
    client.get("/chores")


def test_kid_card_has_chores_to_tap_and_stars_today(client, settings):
    setup(client)
    daytime(settings)
    add_chores(client, "Make bed", "Feed cat", "Set table")
    client.post("/chores/1/done")
    sam = card(client.get("/").text, "Sam")
    flat = " ".join(sam.split())
    assert 'aria-label="Undo Make bed"' in flat and "Waiting" in flat  # done, waiting for a parent
    assert sam.count('data-stars="1"') == 2 and "+1&#11088;" in sam  # two left to tap, a star each
    assert "&#11088; 1 today" in sam
    # No pet yet: a small egg by the name, not a big panel, and the stars beside it
    egg = sam.split('class="pet-egg-btn pet-strip"')[1]
    assert 'href="/pets/2"' in egg and 'aria-label="Pick a pet for Sam"' in egg and "pet-panel" not in sam
    assert sam.index("&#11088; 1 today") < sam.index("pet-egg-btn")  # under the name; the egg at the bottom
    assert "Tap to pick a pet" in egg
    alex = card(client.get("/").text, "Alex")
    assert "pet-egg-btn" not in alex and "today</span>" not in alex  # parents' cards stay simple


def test_kid_with_a_pet_has_the_stars_in_the_pet_panel(client, settings):
    setup(client)
    daytime(settings)
    add_chores(client, "Make bed", "Feed cat")
    client.post("/chores/1/done")
    client.post("/pets/2", data={"kind": next(iter(PETS))})
    sam = card(client.get("/").text, "Sam")
    panel = sam.split('class="pet-panel pet-strip"')[1].split("</a>")[0]
    assert "&#11088; 1 today" in panel and "Level 1" in panel and "pet-egg-btn" not in sam


def test_finished_chores_leave_the_card(client, settings):
    setup(client)
    daytime(settings)
    add_chores(client, "Make bed", "Feed cat")
    client.post("/chores/1/done")
    sam = card(client.get("/").text, "Sam")
    assert "1 of 2" in sam and 'class="today-chores"' in sam
    client.post("/chores/2/done")
    sam = card(client.get("/").text, "Sam")
    assert "today-chores" not in sam and "Chores" not in sam and "Make bed" not in sam


def section(sam, name):
    """One routine section of a card: from its name to the end of its box."""
    return sam.split(f'class="day-sec-name">{name}</span>')[1].split('<div class="day-sec')[0].split('class="today-chores"')[0]


def parts(sam):
    """A card's chores list, Morning section and Bedtime section."""
    chores = sam.split('class="today-chores"')[1].split('class="sticker-body"')[0] if 'class="today-chores"' in sam else ""
    return chores, section(sam, "Morning"), section(sam, "Bedtime")


def test_chores_list_and_morning_and_bedtime_sections(client, settings):
    setup(client)
    add_chores(client, "Feed cat")
    client.post("/portal/routines/new", data={"title": "Brush teeth", "periods": "morning", "member_ids": "2"})
    client.post("/portal/routines/new", data={"title": "Pajamas", "periods": "bedtime", "member_ids": "2"})
    morning(settings)
    chores, day, night = parts(card(client.get("/").text, "Sam"))
    assert "Feed cat" in chores and "0 of 1" in chores  # chores have their own list
    assert "Brush teeth" in day and "Feed cat" not in day  # the morning box is routine only
    assert "Pajamas" not in night  # bedtime waits as one line
    daytime(settings)
    chores, day, night = parts(card(client.get("/").text, "Sam"))
    assert "Feed cat" in chores
    assert "Brush teeth" not in day and "Pajamas" not in night  # afternoon: both routines folded
    bedtime(settings)
    chores, day, night = parts(card(client.get("/").text, "Sam"))
    assert "Feed cat" in chores and "Pajamas" in night
    # Ticking a bedtime step from the card counts it.
    client.post("/routines/2/toggle", data={"member_id": "2", "period": "bedtime", "next": "/"})
    assert "&#10003; all done" in section(card(client.get("/").text, "Sam"), "Bedtime")


def test_an_empty_day_leaves_tomorrow_to_up_next(client):
    setup(client)
    tomorrow = (today() + timedelta(days=1)).isoformat()
    client.post("/events/new", data={"title": "Swim lesson", "start_date": tomorrow, "start_time": "16:00",
                                     "end_date": "", "end_time": "", "next": "/", "member_ids": ["2"]})
    html = client.get("/").text
    assert "Swim lesson" not in card(html, "Sam") and "Nothing planned" not in card(html, "Sam")
    assert "Swim lesson" in html.split('class="family-col"')[1].split("</aside>")[0]


def test_picking_a_pet_and_growing_it(client):
    setup(client)
    assert "Pick your pet, Sam!" in client.get("/pets/2").text
    client.post("/pets/2", data={"kind": "puppy"})
    client.post("/pets/2", data={"kind": "nonsense"})  # ignored
    sam = card(client.get("/").text, "Sam")
    assert "Biscuit" in sam and "Level 1" in sam and "10&#11088; to " in sam
    add_chores(client, "Big job", stars=10)
    client.post("/chores/1/done")
    sam = card(client.get("/").text, "Sam")
    assert "Level 2" in sam and "&#11088; to a ball" in sam
    page = client.get("/pets/2").text
    assert "Biscuit" in page and "Level 2" in page and "pet-room" in page  # the room and shop (rewards: stars)
    client.post("/pets/2", data={"kind": "fish"})  # switching keeps the stars, takes the new pet's name
    assert "Bubbles" in card(client.get("/").text, "Sam") and "Level 2" in card(client.get("/").text, "Sam")
    client.post("/chores/1/undo")  # undoing a chore takes its stars back
    assert "Level 1" in card(client.get("/").text, "Sam")


def test_no_pet_page_for_parents(client):
    setup(client)
    assert client.get("/pets/1").status_code == 404
    assert client.post("/pets/1", data={"kind": "puppy"}).status_code == 404


def test_levels():
    from app.stars import level_for, stars_for_level, unlock_at
    assert [level_for(n) for n in (0, 9, 10, 25, 45, 70, 99, 100, 140)] == [1, 1, 2, 3, 4, 5, 5, 6, 7]
    assert stars_for_level(8) == 180
    assert unlock_at("fish", 4) == "a castle" and unlock_at("puppy", 4) == "a cozy bed" and unlock_at("puppy", 9) == "a sparkle"


def test_bedtime_streak(client, settings):
    setup(client)
    client.post("/portal/routines/new", data={"title": "Pajamas", "periods": "bedtime", "member_ids": "2"})
    t = today()
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        for back in (1, 2, 3, 5):  # three nights in a row, then a gap
            conn.execute("INSERT INTO routine_check (step_id, member_id, day, period) VALUES (1, 2, ?, 'bedtime')",
                         ((t - timedelta(days=back)).isoformat(),))
    from app.db import make_engine
    from sqlalchemy.orm import Session
    from app.models import Member
    from app.stars import best_streak, streaks
    with Session(make_engine(settings.database_url)) as db:
        sam = db.get(Member, 2)
        found = streaks(db, sam, t)
        assert found == {"bedtime": 3}  # tonight isn't done yet, but the streak isn't broken either
        assert best_streak(found) == ("bedtime", 3)
        assert best_streak({"bedtime": 1}) is None


def test_family_jar_fills_and_starts_again(client):
    setup(client)
    client.post("/portal/stars", data={"stars_on": "1", "star_sound": "1", "jar_goal": "10", "jar_reward": "Pizza night"})
    add_chores(client, "Big job", stars=10)
    html = client.get("/").text
    assert "0 of 10 &#11088;" in html and "Pizza night" in html
    client.post("/chores/1/done")
    html = client.get("/").text
    assert "Jar full!" in html
    home = client.get("/portal").text
    assert "family jar</strong> is full" in home and "/portal/stars/new-jar" in home
    client.post("/portal/stars/new-jar")
    assert "0 of 10 &#11088;" in client.get("/").text
    assert "family jar</strong> is full" not in client.get("/portal").text


def test_star_settings_are_checked_and_can_turn_it_all_off(client):
    setup(client)
    resp = client.post("/portal/stars", data={"stars_on": "1", "jar_goal": "3", "jar_reward": ""})
    assert resp.status_code == 400 and "from 10 to 5000" in resp.text and "Say what the family gets" in resp.text
    client.post("/portal/stars", data={"jar_goal": "100", "jar_reward": "Treat"})  # stars_on unticked
    add_chores(client, "Make bed")
    html = client.get("/").text
    assert "pet-panel" not in html and "Family jar" not in html and 'data-stars' not in html
    assert client.get("/pets/2").status_code == 404
    assert client.get("/api/screen").json()["star_sound"] is False
    assert "+1&#11088;" not in client.get("/chores").text


def test_chore_stars_must_be_0_to_10(client):
    setup(client)
    resp = client.post("/portal/chores/new", data={"title": "Huge", "reward": "", "stars": "11",
                                                     "assignee_ids": "2", "schedule": "daily"})
    assert resp.status_code == 400 and "Pick 0 to 10 stars" in resp.text
    add_chores(client, "Huge", stars=5)
    assert "+5&#11088;" in client.get("/chores").text
    assert 'name="stars" value="5"' in client.get("/portal/chores/1").text


def test_parent_can_rename_the_pet(client, settings):
    setup(client)
    assert 'name="pet_name"' not in client.get("/portal/members/2").text  # no pet yet
    client.post("/pets/2", data={"kind": "kitten"})
    assert 'name="pet_name" value="Whiskers"' in client.get("/portal/members/2").text
    client.post("/portal/members/2", data={"name": "Sam", "color": BLUE, "pet_name": "Mittens"})
    assert "Mittens" in card(client.get("/").text, "Sam")
    client.post("/portal/members/2", data={"name": "Sam", "color": BLUE, "pet_name": ""})  # back to its own name
    assert "Whiskers" in card(client.get("/").text, "Sam")


def test_week_is_its_own_page_and_returns_to_today_on_the_wall(client):
    setup(client)
    week = client.get("/week").text
    assert 'class="week fridge"' in week and week.count('<section class="day') == 7
    assert 'href="/week">Week' in week and "nav-btn active\" href=\"/week\"" in week
    assert "data-idle-seconds" not in week  # an ordinary browser stays put
    client.get("/?kiosk=1")
    week = client.get("/week").text
    assert 'data-idle-seconds="180" data-idle-href="/"' in week  # the wall drifts back to Today


def test_hiding_people_from_today_and_chores(client):
    setup(client)
    add_chores(client, "Make bed")
    page = client.get("/portal/members/1").text
    assert 'name="show_today" value="1" checked' in page and 'name="show_chores" value="1" checked' in page
    client.post("/portal/members/1", data={"name": "Alex", "color": GREEN, "show_on_form": "1", "show_today": "1"})
    assert "hidden from Chores" in client.get("/portal/family").text
    chores = client.get("/chores").text
    assert 'class="chore-col-head" href="/people/1"' not in chores
    assert 'class="chore-col-head" href="/people/2"' in chores
    assert "Alex's day" in client.get("/").text

    client.post("/portal/members/2", data={"name": "Sam", "color": BLUE, "show_on_form": "1", "show_chores": "1"})
    html = client.get("/").text
    assert "Sam's day" not in html and "Kim's day" in html
    assert "Make bed" in client.get("/chores").text  # still on Chores
    # Name buttons along the top: hidden for Kim, but still there on Kim's own page.
    client.post("/portal/members/3", data={"name": "Kim", "color": PINK, "show_on_form": "1",
                                           "show_today": "1", "show_chores": "1"})
    assert 'aria-label="Kim"' not in client.get("/week").text
    assert 'aria-label="Kim"' in client.get("/people/3").text
    assert "hidden from name buttons" in client.get("/portal/family").text
    # A save without the ticks (an older page) doesn't hide anyone.
    client.post("/portal/members/2", data={"name": "Sam", "color": BLUE})
    assert "Sam's day" in client.get("/").text


def test_add_event_lives_in_the_parent_portal(client):
    setup(client)
    html = client.get("/").text
    assert "+ Add event" not in html and "/events/new" not in html
    assert "no-today-bar" in html  # nothing for everyone today, so the cards get that row too
    assert 'href="/events/new?next=/portal"' in client.get("/portal").text


def test_the_parents_plus_adds_more_than_events(client):
    setup(client)
    home = client.get("/portal").text
    assert 'class="add-round" href="/portal/add" data-opens="add-sheet"' in home and 'id="add-sheet"' in home
    page = client.get("/portal/add").text  # the same tiles as a page, for browsers without the sheet
    for href in ["/events/new?next=/portal", "/portal/chores/new?from=add", "/lists", "/portal/routines/new?from=add",
                 "/portal/members/new?from=add", "/portal/money", "/portal/sitters/new?from=add",
                 "/portal/house?from=add#add-pickup", "/portal/stores"]:
        assert f'href="{href}"' in home and f'href="{href}"' in page
    assert 'id="add-step"' in client.get("/portal/routines/new").text
    assert 'id="add-pickup"' in client.get("/portal/pickups").text
    # started from the "+" panel, saving goes back to the Parents home; the usual add buttons don't
    assert 'action="/portal/pickups/new?from=add"' in client.get("/portal/pickups?from=add").text
    assert 'action="/portal/pickups/new"' in client.get("/portal/pickups").text
    pickup = {"name": "Trash", "icon": "🗑️", "next_date": "2030-01-07", "every_weeks": "1"}
    resp = client.post("/portal/pickups/new?from=add", data=pickup, follow_redirects=False)
    assert resp.headers["location"] == "/portal?notice=add_done"
    assert "Added." in client.get(resp.headers["location"]).text
    resp = client.post("/portal/pickups/new", data={**pickup, "name": "Recycling"}, follow_redirects=False)
    assert resp.headers["location"].startswith("/portal/house")
    assert 'action="/portal/chores/new?from=add"' in client.get("/portal/chores/new?from=add").text
    assert 'action="/portal/members/new?from=add"' in client.get("/portal/members/new?from=add").text
    assert "/portal/sitters/new?from=add" in client.get("/portal/sitters/new?from=add").text
    assert 'action="/portal/routines/new?from=add"' in client.get("/portal/routines/new?from=add").text
    bad = client.post("/portal/routines/new?from=add", data={"title": ""}, follow_redirects=False)
    assert bad.status_code == 400 and 'action="/portal/routines/new?from=add"' in bad.text  # kept on a retry
    client.post("/portal/lock")
    assert client.get("/portal/add", follow_redirects=False).headers["location"] == "/portal/unlock"
