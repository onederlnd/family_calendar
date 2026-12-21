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
    import re

    html = client.get("/").text
    parts = re.findall(r'href="(/static/css/[\w-]+\.css)\?v=\d+"', html)
    assert len(parts) == 12 and parts[0] == "/static/css/base.css"
    for part in parts:
        assert client.get(part).status_code == 200, part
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
        assert client.get("/").url.path == "/setup"  # no family yet: the setup steps
        assert 'value="Old"' in client.get("/setup/family").text
        assert client.get("/api/version").json() == {"version": 0}


def test_default_timezone_is_a_real_zone():
    from app.config import system_timezone

    ZoneInfo(system_timezone())  # raises if not a valid timezone name


class FakeWinreg:
    """Stands in for Windows's registry module, so this runs on any computer."""
    HKEY_LOCAL_MACHINE = object()

    def __init__(self, zone):
        self.zone = zone

    def OpenKey(self, root, path):
        assert path.endswith("TimeZoneInformation")
        if self.zone is None:
            raise OSError("no such key")
        from contextlib import nullcontext
        return nullcontext(self)

    def QueryValueEx(self, key, name):
        assert name == "TimeZoneKeyName"
        return (self.zone + "\x00", 1)


def test_windows_timezone_comes_from_the_registry(monkeypatch):
    import sys

    from app import config

    monkeypatch.setitem(sys.modules, "winreg", FakeWinreg("Eastern Standard Time"))
    assert config.windows_timezone() == "America/New_York"
    monkeypatch.setitem(sys.modules, "winreg", FakeWinreg("Pacific Standard Time"))
    assert config.windows_timezone() == "America/Los_Angeles"
    monkeypatch.setitem(sys.modules, "winreg", FakeWinreg("Some Unknown Standard Time"))
    assert config.windows_timezone() is None
    monkeypatch.setitem(sys.modules, "winreg", FakeWinreg(None))
    assert config.windows_timezone() is None
    for name in config.WINDOWS_ZONES.values():
        ZoneInfo(name)  # every mapped name is a real zone


def test_windows_timezone_is_used_when_linux_files_are_missing(monkeypatch):
    from app import config

    real_path = config.Path

    class NoEtc(type(real_path())):
        def read_text(self, *a, **k):
            raise OSError("no /etc here")

    monkeypatch.setattr(config, "Path", NoEtc)
    monkeypatch.setattr(config.os.path, "realpath", lambda p: "C:\\Windows")
    monkeypatch.setattr(config, "windows_timezone", lambda: "America/Chicago")
    assert config.system_timezone() == "America/Chicago"
    monkeypatch.setattr(config, "windows_timezone", lambda: None)
    assert config.system_timezone() == "UTC"


def test_service_worker_is_served_from_the_root(client):
    r = client.get("/sw.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/javascript")
    assert r.headers["cache-control"] == "no-cache" and r.headers["service-worker-allowed"] == "/"
    assert "offline.html" in r.text and "/api/" in r.text
    assert client.get("/static/offline.html").status_code == 200


def test_manifest_makes_the_app_installable(client):
    m = client.get("/static/manifest.webmanifest").json()
    assert m["name"] and m["short_name"] and m["start_url"] == "/" and m["scope"] == "/"
    assert m["display"] == "standalone" and m["theme_color"] and m["background_color"]
    icons = {(i["sizes"], i["purpose"]) for i in m["icons"]}
    assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= icons
    for icon in m["icons"]:
        assert client.get(icon["src"]).status_code == 200
    page = client.get("/").text
    assert 'rel="manifest"' in page and 'rel="apple-touch-icon"' in page
    assert 'name="apple-mobile-web-app-capable" content="yes"' in page
    assert "js/install.js" in page
    js = client.get("/static/js/install.js").text
    assert 'serviceWorker.register("/sw.js")' in js and "isSecureContext" in js


def test_the_wall_keeps_its_screen_on(client):
    assert "js/wake.js" not in client.get("/").text
    client.get("/?kiosk=1")
    assert "js/wake.js" in client.get("/").text


def test_cookies_are_https_only_when_reached_over_https(client):
    plain = client.get("/?kiosk=1", follow_redirects=False).headers["set-cookie"]
    assert "fc_device=wall" in plain and "secure" not in plain.lower()
    secure = client.get("https://testserver/?kiosk=1", follow_redirects=False).headers["set-cookie"]
    assert "fc_device=wall" in secure and "secure" in secure.lower()


def test_the_wall_keeps_its_last_page_for_offline_but_never_parents_pages(client):
    import re
    import shutil
    import subprocess

    import pytest

    sw = client.get("/sw.js").text
    keep = re.search(r"const KEEP = (/.*/);", sw).group(1)
    if not shutil.which("node"):
        pytest.skip("node isn't installed")
    paths = ["/", "/week", "/chores", "/lists", "/lists/3", "/guests", "/people/2", "/pets/2", "/day/2027-01-04",
             "/portal", "/portal/app", "/setup", "/sitter", "/api/version", "/events/4", "/portal/google/callback"]
    out = subprocess.run(["node", "-e", f"const K={keep}; console.log(JSON.stringify({paths!r}.map(p => K.test(p))))"],
                         capture_output=True, text=True, check=True).stdout
    kept = dict(zip(paths, __import__("json").loads(out)))
    assert all(kept[p] for p in paths[:9]), kept
    assert not any(kept[p] for p in paths[9:]), kept


def test_the_wall_says_when_it_was_made_for_the_offline_note(client):
    import time

    client.post("/setup", data={"household_name": "T", "name": "Alex", "color": "#2f6f5e",
                                "passcode": "246810", "passcode_confirm": "246810"})
    page = client.get("/").text
    made = int(__import__("re").search(r'data-rendered="(\d+)"', page).group(1))
    assert abs(made / 1000 - time.time()) < 60
    assert 'id="offline-pill"' in page
    js = client.get("/static/js/refresh.js").text
    assert "Offline · Showing" in js and "Check the Wi-Fi" in js and "Checking off is paused." in js
