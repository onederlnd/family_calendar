"""The pet room and shop: stars to spend, buying, placing, dressing up, and the parents' settings."""

import sqlite3
from datetime import datetime

from tests.test_today import TZ, add_chores, card, setup


def sql(settings, query, args=()):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        rows = conn.execute(query, args).fetchall()
    return rows


def kid_with_stars(client, settings, stars=10):
    """Sam (member 2) with a puppy and `stars` stars earned, and the shop open all day."""
    setup(client)
    sql(settings, "UPDATE household SET shop_closed_bedtime = 0, shop_closed_school_mornings = 0")
    client.post("/pets/2", data={"kind": "puppy"})
    jobs = [f"Job {n}" for n in range(stars // 10)]  # 10 stars each, the most a chore gives
    add_chores(client, *jobs, stars=10)
    for n in range(len(jobs)):
        client.post(f"/chores/{n + 1}/done")


def test_the_room_and_shop_show_for_stars_kids(client, settings):
    kid_with_stars(client, settings)
    page = client.get("/pets/2").text
    assert 'id="pet-room"' in page and "js/petroom.js" in page and 'id="wallet"' in page
    assert "&#11088; 10" in page  # 10 stars to spend
    assert "🛍️ Shop" in page and "🏠 My room" in page and "🎩 Dress up" in page
    assert "5 more ⭐" in page  # the 15-star bed with 10 stars
    assert "🔒 Level 4" in page  # the guitar at level 2


def test_buying_spends_stars_but_never_lowers_the_level(client, settings):
    kid_with_stars(client, settings)
    resp = client.post("/pets/2/buy", data={"item": "plant"}, follow_redirects=False)
    assert resp.headers["location"] == "/pets/2?tab=shop&got=plant"
    assert sql(settings, "SELECT item, price, placed FROM pet_item") == [("plant", 3, 1)]  # straight into the room
    page = client.get("/pets/2?tab=shop&got=plant").text
    assert "&#11088; 7" in page and "Yours!" in page and "Level 2" in page
    assert "Level 2" in card(client.get("/").text, "Sam")  # still level 2 everywhere


def test_what_cant_be_bought(client, settings):
    kid_with_stars(client, settings)
    too_dear = client.post("/pets/2/buy", data={"item": "bed"}, follow_redirects=False)
    assert "5%20more%20stars%20needed" in too_dear.headers["location"]
    locked = client.post("/pets/2/buy", data={"item": "guitar"}, follow_redirects=False)
    assert "level%204" in locked.headers["location"]
    client.post("/pets/2/buy", data={"item": "ball"})
    again = client.post("/pets/2/buy", data={"item": "ball"}, follow_redirects=False)
    assert "already" in again.headers["location"]
    nothing = client.post("/pets/2/buy", data={"item": "spaceship"}, follow_redirects=False)
    assert "error=" in nothing.headers["location"]
    assert sql(settings, "SELECT item FROM pet_item") == [("ball",)]
    assert "3 more stars needed" in client.get("/pets/2?error=3%20more%20stars%20needed").text


def test_undoing_a_chore_after_spending(client, settings):
    kid_with_stars(client, settings)
    client.post("/pets/2/buy", data={"item": "teddy"})
    client.post("/chores/1/undo")  # the 10 stars go back, 6 were already spent
    page = client.get("/pets/2").text
    assert "&#11088; 0" in page and "Level 1" in page
    assert client.post("/pets/2/buy", data={"item": "plant"}, follow_redirects=False).headers["location"].count("error")


def test_the_shop_closes_at_bedtime_but_the_room_stays(client, settings):
    kid_with_stars(client, settings)
    client.post("/pets/2/buy", data={"item": "plant"})
    sql(settings, "UPDATE household SET shop_closed_bedtime = 1")
    sql(settings, "UPDATE member SET bedtime = '00:00' WHERE id = 2")  # always past Sam's bedtime
    page = client.get("/pets/2").text
    assert "The shop is closed for bedtime" in page and "It opens again at 6 AM" in page
    assert 'data-item="plant"' in page  # the room's still there to play in
    resp = client.post("/pets/2/buy", data={"item": "ball"}, follow_redirects=False)
    assert "closed" in resp.headers["location"]
    sql(settings, "UPDATE household SET shop_closed_bedtime = 0")
    assert "The shop is closed" not in client.get("/pets/2").text


def test_the_shop_closes_on_school_mornings(client, settings):
    kid_with_stars(client, settings)
    sql(settings, "UPDATE household SET shop_closed_school_mornings = 1, morning_from = '00:00', morning_until = '23:59'")
    page = client.get("/pets/2").text
    school_day = datetime.now(TZ).weekday() < 5
    assert ("The shop is closed on school mornings" in page) == school_day


def test_placing_moving_and_dressing_up(client, settings):
    kid_with_stars(client, settings, stars=30)
    for item in ("teddy", "stripes", "cap", "bow"):
        client.post("/pets/2/buy", data={"item": item})
    assert sql(settings, "SELECT pet_wall, pet_hat, pet_neck FROM member WHERE id = 2") == [("stripes", "cap", "bow")]
    page = client.get("/pets/2").text
    assert "wall-stripes" in page and 'class="pet-wear hat"' in page and 'data-item="teddy"' in page

    assert client.post("/pets/2/move", data={"item": "teddy", "x": "33.3", "y": "150"}).status_code == 204
    assert sql(settings, "SELECT x, y FROM pet_item WHERE item = 'teddy'") == [(33.3, 88.0)]  # kept inside the room
    assert client.post("/pets/2/move", data={"item": "bed", "x": "1", "y": "1"}).status_code == 404  # not theirs

    client.post("/pets/2/use", data={"item": "teddy", "tab": "room"})  # take it out of the room
    client.post("/pets/2/use", data={"item": "cap", "tab": "dress"})  # take the cap off
    client.post("/pets/2/use", data={"item": "crown", "tab": "dress"})  # not theirs: nothing happens
    assert sql(settings, "SELECT placed FROM pet_item WHERE item = 'teddy'") == [(0,)]
    assert sql(settings, "SELECT pet_hat, pet_neck FROM member WHERE id = 2") == [(None, "bow")]
    page = client.get("/pets/2?tab=dress").text
    assert 'data-item="teddy"' not in page and 'class="pet-wear hat"' not in page and "✓ On" in page


def test_parents_pick_stars_money_or_both(client, settings):
    kid_with_stars(client, settings)
    form = client.get("/portal/members/2").text
    assert 'name="rewards" value="stars" checked' in form
    client.post("/portal/members/2", data={"name": "Sam", "color": "#2563eb", "rewards": "money"})
    assert sql(settings, "SELECT rewards FROM member WHERE id = 2") == [("money",)]
    page = client.get("/pets/2").text
    assert 'id="pet-room"' not in page and "10 &#11088; earned" in page  # the plain pet page
    assert "off" in client.post("/pets/2/buy", data={"item": "plant"}, follow_redirects=False).headers["location"]
    client.post("/portal/members/2", data={"name": "Sam", "color": "#2563eb", "rewards": "both"})
    assert 'id="pet-room"' in client.get("/pets/2").text
    client.post("/portal/members/2", data={"name": "Sam", "color": "#2563eb", "rewards": "bananas"})
    assert sql(settings, "SELECT rewards FROM member WHERE id = 2") == [("both",)]


def test_parents_set_shop_hours(client, settings):
    setup(client)
    assert sql(settings, "SELECT shop_closed_bedtime, shop_closed_school_mornings FROM household") == [(1, 0)]
    client.post("/portal/stars", data={"stars_on": "1", "jar_goal": "100", "jar_reward": "Pizza",
                                       "shop_closed_school_mornings": "1"})
    assert sql(settings, "SELECT shop_closed_bedtime, shop_closed_school_mornings FROM household") == [(0, 1)]
    assert "Close the pet shop" in client.get("/portal/chores").text


def test_each_pet_plays_its_own_way(client, settings):
    kid_with_stars(client, settings)
    buttons = {"puppy": ["⚽ Fetch", "🦴 Treat", "🌙 Nap"], "kitten": ["🧶 Yarn", "☀️ Nap"],
               "bunny": ["🥕 Carrot", "🌙 Flop"], "fish": ["🦆 Toy", "✨ Flakes", "🌙 Rest"],
               "dragon": ["⚽ Catch", "🌶️ Pepper", "🌙 Curl up"]}
    for kind, words in buttons.items():
        client.post("/pets/2", data={"kind": kind})
        page = client.get("/pets/2").text
        assert f'data-kind="{kind}"' in page and f"pet-is-{kind}" in page
        for word in words:
            assert word in page, (kind, word)
        assert ('class="fish-tank"' in page) == (kind == "fish")
    assert "pet-wing" in page  # the dragon's wings flap


def test_a_fish_lives_in_its_tank_and_wears_no_neck_things(client, settings):
    kid_with_stars(client, settings, stars=20)
    client.post("/pets/2/buy", data={"item": "bow"})  # bought while a puppy
    client.post("/pets/2", data={"kind": "fish"})
    page = client.get("/pets/2?tab=dress").text
    assert 'class="fish-tank"' in page and "Rub the glass for bubbles" in page
    assert "Not for fish" in page and 'class="pet-wear neck"' not in page  # kept, just not worn by a fish
    assert "can%27t%20wear" in client.post("/pets/2/buy", data={"item": "scarf"}, follow_redirects=False).headers["location"]
    client.post("/pets/2/buy", data={"item": "cap"})
    assert 'class="pet-wear hat"' in client.get("/pets/2").text  # hats sit on top
    client.post("/pets/2", data={"kind": "puppy"})
    assert 'class="pet-wear neck"' in client.get("/pets/2").text  # the bow is back on
