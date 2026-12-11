import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from app.agenda import week_of


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_wall_page_shows_household_and_week(client):
    resp = client.get("/week")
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


def test_week_starts_today_in_household_timezone(client):
    tz = ZoneInfo("Pacific/Auckland")
    today = datetime.now(tz).date()
    with client.app.state.session_factory() as db:
        days = week_of(today, tz, db)
    assert len(days) == 7
    assert days[0]["is_today"] and not any(d["is_today"] for d in days[1:])
    assert days[0]["date"] == today


def test_upgrades_a_database_from_an_older_version(tmp_path):
    """A database made by an earlier version of the app gets new tables and columns on startup."""
    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient

    from app.config import PROJECT_ROOT, Settings
    from app.main import create_app

    url = f"sqlite:///{tmp_path / 'old.db'}"
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "9c8172ae2917")  # step 2: members, no events yet
    with sqlite3.connect(tmp_path / "old.db") as conn:
        conn.execute("INSERT INTO household (name, timezone, created_at) VALUES ('Old', 'UTC', '2026-01-01')")

    settings = Settings(database_url=url, household_name="New", timezone="UTC")
    with TestClient(create_app(settings)) as client:
        assert "Old" in client.get("/").text
        assert client.get("/api/version").json() == {"version": 0}


def test_default_timezone_is_a_real_zone():
    from app.config import system_timezone

    ZoneInfo(system_timezone())  # raises if not a valid timezone name
