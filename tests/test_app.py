import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from app.routes.wall import week_days


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_wall_page_shows_household_and_week(client):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text
    assert "Test Family" in html
    assert html.count('<section class="day') == 7
    assert html.count("day today") == 1
    assert 'data-timezone="America/New_York"' in html


def test_static_assets_served(client):
    assert client.get("/static/css/app.css").status_code == 200
    assert client.get("/static/js/clock.js").status_code == 200


def test_startup_migrates_and_seeds_one_household(settings, client):
    # A second request must not create a second household.
    client.get("/")
    db_path = settings.database_url.removeprefix("sqlite:///")
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute("SELECT name, timezone FROM household").fetchall()
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    assert rows == [("Test Family", "America/New_York")]
    assert version is not None


def test_week_days_starts_today_in_household_timezone():
    tz = "Pacific/Auckland"
    days = week_days(tz)
    assert len(days) == 7
    assert days[0]["is_today"] and not any(d["is_today"] for d in days[1:])
    assert days[0]["date"] == datetime.now(ZoneInfo(tz)).date()
