"""The Today wall's family column (Right Now, Weather, Up Next, Later Today), the ring on a
kid's card, and weather heads-ups and official warnings (fake services: no real network)."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.today import FAMILY_PANELS, countdown
from app.weather import Reading, in_us, morning_tips, parse_alerts
from tests.test_today import add_chores, card, daytime, morning, setup, today

TZ = ZoneInfo("America/New_York")


def family(html):
    return html.split('class="family-col"')[1].split("</aside>")[0]


def test_panels_are_a_list_to_add_to():
    assert [f.__name__ for f in FAMILY_PANELS] == ["right_now", "weather", "later_today"]


def test_right_now_shows_the_open_routine_with_how_far_along(client, settings):
    setup(client)
    client.post("/portal/routines/new", data={"title": "Brush teeth", "periods": "morning", "member_ids": "2"})
    morning(settings)
    col = " ".join(family(client.get("/").text).split())
    assert "Right Now" in col and "Morning Routine" in col and "0 of 1 steps done" in col
    client.post("/routines/1/toggle", data={"member_id": "2", "period": "morning", "next": "/"})
    assert "Everyone's done!" in " ".join(family(client.get("/").text).split()).replace("&#39;", "'")


def test_right_now_leads_to_whats_next_and_later_today_has_the_rest(client, settings):
    setup(client)
    daytime(settings)
    tomorrow = (today() + timedelta(days=1)).isoformat()
    client.post("/events/new", data={"title": "Swim lesson", "start_date": tomorrow, "start_time": "16:00",
                                     "end_date": "", "end_time": "", "next": "/", "member_ids": ["2"]})
    client.post("/events/new", data={"title": "Pizza night", "start_date": today().isoformat(), "all_day": "1",
                                     "start_time": "", "end_date": "", "end_time": "", "next": "/"})
    col = " ".join(family(client.get("/").text).split())
    path = col.split('class="now-path"')[1].split("</ol>")[0]
    assert "Free Time" in path and "Swim lesson" in path and "Tomorrow 4 PM" in path and "🏊" in path
    assert "fam-next" not in col and "Up Next" not in col  # the path took its place
    later = col.split('class="fam-panel fam-later')[1]
    assert "All Day" in later and "Pizza night" in later and "Swim lesson" not in later


def test_countdown_words():
    now = datetime(2026, 12, 14, 8, 0, tzinfo=TZ)
    assert countdown(now + timedelta(minutes=25), now) == "in 25 min"
    assert countdown(now + timedelta(minutes=130), now) == "in 2 hr 10 min"
    assert countdown(now + timedelta(hours=3), now) == "in 3 hr"
    assert countdown(datetime(2026, 12, 15, 8, 0, tzinfo=TZ), now) == "Tomorrow 8 AM"
    assert countdown(datetime(2026, 12, 16, 9, 30, tzinfo=TZ), now) == "Wed 9:30 AM"


def test_kids_get_a_ring_of_todays_jobs(client, settings):
    setup(client)
    daytime(settings)
    add_chores(client, "Make bed", "Feed cat", "Set table")
    client.post("/chores/1/done")
    html = client.get("/").text
    assert 'aria-label="1 of 3 done today">1/3<' in card(html, "Sam")
    assert "face-count" not in card(html, "Alex") and "face-count" not in card(html, "Kim")
    assert "no-today-bar" in html and "family-today" not in html  # the old Everyone row is gone


# ---------- The tiles: laid out by head count, each a short look at the day ----------

def board(html):
    return html.split('<main class="sticker-board')[1].split(">")[0]


@pytest.mark.parametrize("people, cols, rows", [(3, 3, 1), (4, 4, 1), (5, 3, 2), (6, 3, 2), (7, 4, 2), (9, 4, 3)])
def test_tiles_never_scroll_sideways_they_add_rows(client, people, cols, rows):
    setup(client)  # Alex, Sam and Kim: 3 people
    for i in range(people - 3):
        client.post("/portal/members/new", data={"name": f"Kid{i}", "role": "kid", "color": "#2563eb"})
    tag = board(client.get("/").text)
    assert "swipe" not in tag and f'data-count="{people}"' in tag
    assert f"--cols: {cols}; --rows: {rows}" in tag
    assert ("multi-row" in tag) == (rows > 1)


def test_a_tile_is_one_link_to_their_page_with_no_buttons(client, settings):
    setup(client)
    morning(settings)
    client.post("/portal/routines/new", data={"title": "Brush teeth", "icon": "🪥", "periods": "morning", "member_ids": "2"})
    add_chores(client, "Feed the cat", "Make bed", "Sweep")
    html = client.get("/").text
    assert '<a class="sticker tile" href="/people/2" data-person="2" data-name="Sam"' in html
    sam = card(html, "Sam")
    assert "<button" not in sam and "<form" not in sam and "<a " not in sam
    assert "🪥</span> Brush teeth" in sam and "Morning · 0 of 1 done" in sam  # the next step, big
    assert "3 chores left" in sam and 'class="tile-go"' in sam
    # The little day line: a mark for the morning routine, and a Now mark
    assert 'class="day-line-now"' in sam and "☀️" in sam and "7 AM" in sam and "9 PM" in sam
    assert "tiles.js" not in html and "tile-close" not in html  # no more tap-to-enlarge


def test_a_tile_says_when_everything_is_done(client, settings):
    setup(client)
    morning(settings)
    client.post("/portal/routines/new", data={"title": "Brush teeth", "periods": "morning", "member_ids": "2"})
    add_chores(client, "Feed the cat")
    client.post("/routines/1/toggle", data={"member_id": "2", "period": "morning", "next": "/"})
    client.post("/chores/1/done", data={"member_id": "2", "next": "/"})
    sam = card(client.get("/").text, "Sam")
    assert "next-up is-done" in sam and "All done" in sam and "Chores done" in sam and "chores left" not in sam


def test_a_tile_shows_the_next_event_and_marks_it_on_the_day_line(client, settings):
    setup(client)
    daytime(settings)
    client.post("/events/new", data={"title": "Soccer practice", "start_date": today().isoformat(), "start_time": "23:00",
                                     "end_date": "", "end_time": "23:30", "next": "/", "member_ids": ["2"]})
    sam = card(client.get("/").text, "Sam")
    nxt = sam.split('<div class="next-up')[1].split("</div>")[0]
    assert "⚽</span> Soccer practice" in nxt
    assert 'style="left: 100%" title="11 PM Soccer practice">⚽' in sam  # past 9 PM: at the end of the line

def hour(feels=50, code=1, rain=0, wind=5, snow=0):
    return {"feels": feels, "code": code, "rain": rain, "wind": wind, "snow": snow}


def texts(tips):
    return [t["text"] for t in tips]


def test_morning_tips():
    assert texts(morning_tips([hour()] * 3, 60, 3, "F")) == []
    assert texts(morning_tips([hour(feels=35)] * 3, 45, 2, "F")) == ["Wear a Coat!"]
    assert texts(morning_tips([hour(feels=12, code=73, snow=1)], 25, 1, "F")) == ["Hat and Gloves!", "Wear a Coat!", "Snow Boots!"]
    assert texts(morning_tips([hour(rain=70)], 60, 3, "F")) == ["Bring an Umbrella"]
    assert texts(morning_tips([hour(code=95)], 70, 3, "F")) == ["Storms Around"]
    assert texts(morning_tips([hour(feels=70, wind=30)], 90, 9, "F")) == ["Windy Out!", "Drink Water", "Sunscreen!"]
    # Celsius: 2°C feels like 35.6°F; 45 km/h is about 28 mph
    assert texts(morning_tips([hour(feels=2, wind=45)], 5, 1, "C")) == ["Wear a Coat!", "Windy Out!"]
    assert morning_tips([], 60, 3, "F") == []


def test_after_five_it_looks_at_tomorrow():
    r = Reading(temp=30, high=35, low=20, kind="snow", word="snowy", emoji="❄️", is_day=True, units="F",
                tips_by_day={"2026-12-14": [{"emoji": "🧥", "text": "Wear a Coat!"}],
                             "2026-12-15": [{"emoji": "🧥", "text": "Wear a Coat!"}, {"emoji": "☂️", "text": "Bring an Umbrella"}]})
    morning_list = r.heads_up(datetime(2026, 12, 14, 8, 0))
    assert [(h["day"], h["text"]) for h in morning_list] == [("Today", "Wear a Coat!"), ("Tomorrow", "Bring an Umbrella")]
    evening = r.heads_up(datetime(2026, 12, 14, 18, 0))
    assert [(h["day"], h["text"]) for h in evening] == [("Tomorrow", "Wear a Coat!"), ("Tomorrow", "Bring an Umbrella")]


def test_official_alerts_parse_worst_first():
    data = {"features": [
        {"properties": {"event": "Wind Advisory", "severity": "Minor", "status": "Actual", "headline": "Wind until 6 PM"}},
        {"properties": {"event": "Winter Storm Warning", "severity": "Severe", "status": "Actual",
                        "description": "Heavy snow.", "instruction": "Stay off the roads."}},
        {"properties": {"event": "Test Message", "severity": "Minor", "status": "Test"}},
    ]}
    alerts = parse_alerts(data)
    assert [a["event"] for a in alerts] == ["Winter Storm Warning", "Wind Advisory"]
    assert alerts[0]["text"] == "Heavy snow.\n\nStay off the roads."
    assert parse_alerts({}) == [] and in_us(39.8, -89.65) and not in_us(52.1, 5.1)


class FakeSky:
    """Open-Meteo and the Weather Service, with a snowy morning tomorrow and one warning."""

    def __init__(self):
        self.calls = []
        self.nws_down = False

    def handle(self, request):
        self.calls.append(request)
        if request.url.host == "api.weather.gov":
            if self.nws_down:
                return httpx2.Response(503)
            return httpx2.Response(200, json={"features": [{"properties": {
                "event": "Winter Storm Warning", "severity": "Severe", "status": "Actual",
                "headline": "Until 6 AM Tuesday", "description": "Heavy snow."}}]})
        d0 = date.today()
        days = [(d0 + timedelta(days=i)).isoformat() for i in range(7)]
        times = [f"{d}T{h:02d}:00" for d in days for h in range(24)]
        n = len(times)
        snowy_tomorrow = [73 if t.startswith(days[1]) else 1 for t in times]
        return httpx2.Response(200, json={
            "current": {"time": f"{d0}T12:00", "temperature_2m": 33, "weather_code": 1, "is_day": 1},
            "hourly": {"time": times, "temperature_2m": [33] * n, "weather_code": snowy_tomorrow,
                       "precipitation_probability": [0] * n, "apparent_temperature": [30] * n,
                       "wind_speed_10m": [5] * n, "snowfall": [0] * n},
            "daily": {"time": days, "temperature_2m_max": [38] * 7, "temperature_2m_min": [25] * 7,
                      "weather_code": [1] * 7, "uv_index_max": [1] * 7},
        })


@pytest.fixture
def sky(settings):
    fake = FakeSky()
    with TestClient(create_app(settings, weather_transport=httpx2.MockTransport(fake.handle))) as c:
        setup(c)
        yield c, fake


def test_weather_api_has_heads_ups_and_warnings(sky):
    client, fake = sky
    assert 'id="fam-weather"' not in client.get("/").text  # weather off: no panel
    client.post("/portal/weather", data={"place": "Springfield, Illinois, United States|39.8|-89.65", "units": "F"})
    w = client.get("/api/weather").json()
    assert w["alerts"][0]["event"] == "Winter Storm Warning" and w["alerts"][0]["severity"] == "Severe"
    hour_now = datetime.now(TZ).hour
    heads = [(h["day"], h["text"]) for h in w["heads_up"]]
    assert ("Tomorrow", "Snow Boots!") in heads
    assert (("Today", "Wear a Coat!") in heads) == (hour_now < 17)
    nws = [r for r in fake.calls if r.url.host == "api.weather.gov"]
    assert nws[0].url.params["point"] == "39.8,-89.65" and nws[0].headers["user-agent"] == "FamilyCalendar/1.0"
    forecast = [r for r in fake.calls if r.url.host == "api.open-meteo.com"][0]
    assert "apparent_temperature" in forecast.url.params["hourly"]
    client.get("/api/weather")
    assert len([r for r in fake.calls if r.url.host == "api.weather.gov"]) == 1  # kept for a while
    html = client.get("/").text
    assert 'id="fam-weather"' in family(html) and 'id="wx-alerts"' in html


def test_warnings_fail_quietly(sky):
    client, fake = sky
    fake.nws_down = True
    client.post("/portal/weather", data={"place": "Springfield|39.8|-89.65", "units": "F"})
    w = client.get("/api/weather").json()
    assert w["ok"] and w["alerts"] == []


def test_no_warnings_asked_for_outside_the_us(sky):
    client, fake = sky
    client.post("/portal/weather", data={"place": "Utrecht|52.09|5.12", "units": "C"})
    assert client.get("/api/weather").json()["alerts"] == []
    assert not [r for r in fake.calls if r.url.host == "api.weather.gov"]


def test_someone_with_nothing_on_gets_a_quiet_tile(client, settings):
    setup(client)
    daytime(settings)
    alex = card(client.get("/").text, "Alex")
    assert "next-up is-done is-quiet" in alex and "All done" in alex
    assert 'class="day-line"' not in alex and "Nothing else today" not in alex  # no empty bar
