"""The wall's Today board (a sticker card per person) and the fridge-notes week."""

from datetime import datetime
from zoneinfo import ZoneInfo

GREEN, BLUE, PINK = "#2f6f5e", "#2563eb", "#db2777"
CODE = "246810"
TZ = ZoneInfo("America/New_York")


def today():
    return datetime.now(TZ).date()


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
    add_event(client, "Grandma visits", [])  # a whole-family event
    html = client.get("/").text
    for name in ["Alex", "Sam", "Kim"]:
        assert f"aria-label=\"{name}'s day\"" in html
    assert "Soccer" in card(html, "Sam") and "3:30 PM" in card(html, "Sam")
    assert "Soccer" not in card(html, "Kim") and "Free day!" in card(html, "Kim")
    everyone = html.split('class="family-today"')[1].split("</div>")[0]
    assert "Everyone:" in everyone and "Grandma visits" in everyone
    assert 'href="/people/2"' in card(html, "Sam")
    assert "member-chips" not in html  # the cards replace the name chips here
    for nav in ['href="/">Today', 'href="/week">Week']:
        assert nav in html


def test_chore_stars_and_routine(client):
    setup(client)
    for title in ["Make bed", "Feed cat", "Set table"]:
        client.post("/portal/chores/new", data={"title": title, "reward": "", "assignee_ids": "2", "schedule": "daily"})
    client.get("/chores")
    client.post("/chores/1/done")
    sam = card(client.get("/").text, "Sam")
    assert sam.count("star on") == 1 and sam.count('class="star"') == 2 and "2 to go" in sam
    assert "star" not in card(client.get("/").text, "Kim")  # no chores, no stars


def test_week_is_its_own_page_and_returns_to_today_on_the_wall(client):
    setup(client)
    week = client.get("/week").text
    assert 'class="week fridge"' in week and week.count('<section class="day') == 7
    assert 'href="/week">Week' in week and "nav-btn active\" href=\"/week\"" in week
    assert "data-idle-seconds" not in week  # an ordinary browser stays put
    client.get("/?kiosk=1")
    week = client.get("/week").text
    assert 'data-idle-seconds="180" data-idle-href="/"' in week  # the wall drifts back to Today
