import os
import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from fastapi.testclient import TestClient

from app.backup import (
    BEFORE_UPGRADE,
    MANUAL,
    NIGHTLY,
    BackupRunner,
    backup_dir,
    find_backup,
    list_backups,
    make_backup,
)
from app.config import Settings
from app.main import create_app
from app.migrate import upgrade_database
from tests.test_migrations import alembic_config

GREEN = "#2f6f5e"
CODE = "246810"
HTML = {"accept": "text/html"}


def rows(settings, sql, *args):
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as conn:
        return conn.execute(sql, args).fetchall()


@pytest.fixture
def parent(client):
    client.post("/setup", data={"household_name": "Testers", "name": "Alex", "color": GREEN,
                                "passcode": CODE, "passcode_confirm": CODE})


# ---------- Backups ----------

def test_backup_is_a_full_private_copy(client, settings, parent):
    folder = backup_dir(settings)
    path = make_backup(settings.database_url, folder, MANUAL, keep=5)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT name FROM member").fetchall() == [("Alex",)]
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert oct(folder.stat().st_mode & 0o777) == "0o700"
    assert folder == settings_db_dir(settings) / "backups"


def test_app_page_shows_the_last_backup(client, settings, parent):
    # Once crashed on Windows, which can't format a "%-I" time.
    make_backup(settings.database_url, backup_dir(settings), MANUAL, keep=5)
    client.post("/portal/unlock", data={"passcode": CODE})
    html = client.get("/portal/app", headers=HTML).text
    assert "Your Calendar Is Backed Up" in html and "Last backup Today at" in html
    assert " AM" in html or " PM" in html


def settings_db_dir(settings):
    from pathlib import Path
    return Path(settings.database_url.removeprefix("sqlite:///")).parent


def test_old_backups_are_pruned_per_kind(client, settings):
    folder = backup_dir(settings)
    for _ in range(4):
        make_backup(settings.database_url, folder, NIGHTLY, keep=2)
    make_backup(settings.database_url, folder, MANUAL, keep=2)
    kinds = [b.kind for b in list_backups(folder)]
    assert kinds.count(NIGHTLY) == 2 and kinds.count(MANUAL) == 1
    (folder / "notes.txt").write_text("not a backup")
    assert len(list_backups(folder)) == 3


def test_find_backup_stays_inside_the_folder(client, settings):
    folder = backup_dir(settings)
    real = make_backup(settings.database_url, folder, MANUAL, keep=5)
    assert find_backup(folder, real.name).path == real
    for bad in ["../test.db", "family-2026-01-01-000000-manual.db/../../x", "secret.key", ""]:
        assert find_backup(folder, bad) is None


def test_upgrade_backs_up_an_existing_database_first(tmp_path):
    db = tmp_path / "old.db"
    url = f"sqlite:///{db}"
    command.upgrade(alembic_config(url), "c6cf0a66f87e")  # before night mode
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO household (id, name, timezone, created_at, data_version) VALUES (1,'F','UTC','2026-01-01',0)")

    upgrade_database(url, tmp_path / "backups")

    (backup,) = list_backups(tmp_path / "backups")
    assert backup.kind == BEFORE_UPGRADE
    with sqlite3.connect(backup.path) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchall() == [("c6cf0a66f87e",)]
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT night_enabled, night_start FROM household").fetchall() == [(0, "21:30")]

    upgrade_database(url, tmp_path / "backups")  # already up to date: no new backup
    assert len(list_backups(tmp_path / "backups")) == 1


def test_fresh_database_needs_no_backup(tmp_path):
    upgrade_database(f"sqlite:///{tmp_path / 'new.db'}", tmp_path / "backups")
    assert list_backups(tmp_path / "backups") == []


def test_nightly_schedule(tmp_path):
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'x.db'}", backup_hour=3, timezone="UTC")
    runner = BackupRunner(settings)
    tz = ZoneInfo("UTC")
    assert runner.seconds_until_next(datetime(2027, 1, 1, 2, 0, tzinfo=tz)) == 3600
    assert runner.seconds_until_next(datetime(2027, 1, 1, 3, 0, tzinfo=tz)) == 24 * 3600
    assert runner.due(datetime.now())  # never backed up
    sqlite3.connect(tmp_path / "x.db").close()
    runner.backup_now()
    assert not runner.due(datetime.now())
    assert runner.due(datetime.now() + timedelta(hours=25))  # Pi was off at 3 AM: catch up


def test_backups_page(client, settings, parent):
    assert client.get("/portal/backups", follow_redirects=False).headers["location"] == "/portal/app#backups"
    html = client.get("/portal/app").text
    assert "No Backup Yet" in html and "Every night, keeps the last 14" in html
    resp = client.post("/portal/backups/now", follow_redirects=False)
    assert resp.headers["location"] == "/portal/app?notice=backed_up#backups"
    (b,) = list_backups(backup_dir(settings))
    html = client.get("/portal/app?notice=backed_up").text
    assert "Your Calendar Is Backed Up" in html and "Made by hand" in html and f"/portal/backups/{b.name}/restore" in html
    assert "Go back to " in html and "Today's changes will be saved first" in html
    download = client.get(f"/portal/backups/{b.name}")
    assert download.status_code == 200 and download.content.startswith(b"SQLite format 3")
    assert client.get("/portal/backups/..%2Fsecret.key").status_code == 404
    assert client.get("/portal/backups/family-2020-01-01-000000-manual.db").status_code == 404


def test_backups_need_the_portal(client, settings, parent):
    make_backup(settings.database_url, backup_dir(settings), MANUAL, keep=5)
    (b,) = list_backups(backup_dir(settings))
    client.post("/portal/lock")
    for url in ["/portal/backups", f"/portal/backups/{b.name}"]:
        resp = client.get(url, follow_redirects=False)
        assert resp.status_code == 303 and resp.headers["location"].startswith("/portal/unlock")
    assert client.post("/portal/backups/now", follow_redirects=False).headers["location"].startswith("/portal/unlock")
    assert len(list_backups(backup_dir(settings))) == 1


# ---------- Night mode ----------

def test_screen_settings_default_off(client):
    assert client.get("/api/screen").json() == {
        "timezone": "America/New_York", "night": {"enabled": False, "start": "21:30", "end": "06:30"},
        "star_sound": True}


def test_parent_sets_night_mode(client, parent):
    before = client.get("/api/version").json()["version"]
    resp = client.post("/portal/screen", data={"enabled": "1", "start": "22:00", "end": "06:00"}, follow_redirects=False)
    assert resp.headers["location"] == "/portal/app?notice=saved#screen"
    assert client.get("/api/screen").json()["night"] == {"enabled": True, "start": "22:00", "end": "06:00"}
    assert client.get("/api/version").json()["version"] > before  # the wall picks it up
    client.post("/portal/screen", data={"start": "22:00", "end": "06:00"})
    assert client.get("/api/screen").json()["night"]["enabled"] is False


def test_night_mode_validation(client, parent):
    assert client.post("/portal/screen", data={"enabled": "1", "start": "25:00", "end": "06:00"}).status_code == 400
    resp = client.post("/portal/screen", data={"enabled": "1", "start": "06:00", "end": "06:00"})
    assert resp.status_code == 400 and "different time" in resp.text
    assert client.get("/api/screen").json()["night"]["enabled"] is False


def test_night_mode_needs_the_portal(client, parent):
    client.post("/portal/lock")
    client.post("/portal/screen", data={"enabled": "1", "start": "22:00", "end": "06:00"})
    assert client.get("/api/screen").json()["night"]["enabled"] is False


def test_only_the_wall_runs_night_mode_and_hides_the_pointer(client):
    assert "night.js" not in client.get("/").text
    client.get("/?kiosk=1")
    html = client.get("/").text
    assert "night.js" in html and '<html lang="en" class="kiosk">' in html
    assert "night.js" in client.get("/chores").text
    client.get("/?kiosk=0")
    html = client.get("/").text
    assert "night.js" not in html and 'class="kiosk"' not in html


# ---------- Polish ----------

def test_friendly_not_found_page_for_people(client):
    resp = client.get("/people/999", headers=HTML)
    assert resp.status_code == 404
    assert "Not found" in resp.text and "Back to the Calendar" in resp.text
    assert client.get("/people/999").json() == {"detail": "Not found"}  # scripts still get JSON
    assert client.get("/no/such/page", headers=HTML).status_code == 404


def test_friendly_page_for_unexpected_errors(settings, monkeypatch):
    with TestClient(create_app(settings), raise_server_exceptions=False) as c:
        import app.routes.lists as lists_routes

        def boom(*a, **k):
            raise RuntimeError("broken")

        monkeypatch.setattr(lists_routes, "all_lists", boom)
        resp = c.get("/lists", headers=HTML)
        assert resp.status_code == 500 and "Something went wrong" in resp.text and "broken" not in resp.text


def test_icons_and_manifest(client):
    html = client.get("/").text
    assert 'rel="manifest"' in html and 'rel="apple-touch-icon"' in html
    manifest = client.get("/static/manifest.webmanifest").json()
    for icon in manifest["icons"]:
        resp = client.get(icon["src"])
        assert resp.status_code == 200, icon["src"]
    assert client.get("/static/icons/icon-512.png").content.startswith(b"\x89PNG")


def test_app_page_panes_and_switches(client, settings, parent):
    html = client.get("/portal/app").text
    assert "Change My Passcode" in html and 'href="/portal/members/1"' in html
    assert "Privacy Policy" in html and "Version " in html
    for word in ("GitHub", "commit", "branch"):
        assert word not in html
    # The switches save as soon as they change.
    assert html.count("data-autosubmit") >= 3
    client.post("/portal/backups/usb", data={})
    client.post("/portal/updates/overnight", data={"on": "1"})
    with sqlite3.connect(settings.database_url.removeprefix("sqlite:///")) as con:
        assert con.execute("SELECT backup_to_usb, auto_update FROM household").fetchall() == [(0, 1)]
    # A bad night-mode time comes back on the App page, on the Wall Screen pane.
    resp = client.post("/portal/screen", data={"enabled": "1", "start": "06:00", "end": "06:00"})
    assert resp.status_code == 400 and "Pick a different time" in resp.text and 'id="screen"' in resp.text


def test_parents_home_flags_an_old_backup(client, settings, parent):
    import os
    import time

    assert "No backup for 2 days" not in client.get("/portal").text  # a new calendar: first backup tonight
    path = make_backup(settings.database_url, backup_dir(settings), MANUAL, keep=5)
    old = time.time() - 3 * 86400
    stamp = time.strftime("%Y-%m-%d-%H%M%S", time.localtime(old))
    os.rename(path, path.with_name(f"family-{stamp}-manual.db"))
    html = client.get("/portal").text
    assert "No backup for 2 days" in html
    assert "No Backup for 2 Days" in client.get("/portal/app").text


# ---------- Send Feedback ----------

def test_send_feedback_goes_to_the_maintainer_unless_turned_off(client, settings, parent):
    from app import feedback

    assert feedback.FEEDBACK_EMAIL and "Send Feedback" in client.get("/portal/app").text
    settings.feedback_email = "off"
    html = client.get("/portal/app").text
    assert "Send Feedback" not in html and "feedback-pop" not in html
    assert client.post("/portal/feedback/qr", data={"face": "🙂"}).status_code == 404


def test_send_feedback_pop_up_and_wall_qr_code(client, settings, parent):
    settings.feedback_email = "help@example.com"
    html = client.get("/portal/app").text
    assert "Send Feedback" in html and "How's It Going?" in html
    for face in ("😍", "🙂", "😐", "😟", "🐞"):
        assert f'value="{face}"' in html
    assert 'data-to="help@example.com"' in html and "Parents → App" in html
    assert "data-wall" not in html  # a phone or computer opens the mail app instead
    resp = client.post("/portal/feedback/qr", data={"face": "🐞", "text": "The alarm is quiet"})
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in resp.text


def test_feedback_email_reads_well():
    from app import feedback
    link = feedback.mailto("help@example.com", "🐞", "The alarm is quiet", "0.9.0", "Parents → App")
    assert link.startswith("mailto:help@example.com?subject=Family%20Calendar%20feedback%200.9.0&body=")
    text = feedback.body("🐞", "The alarm is quiet", "0.9.0", "Parents → App")
    assert text.startswith("🐞 Something's Broken\n\nThe alarm is quiet\n")
    assert "Version: 0.9.0" in text and "Screen: Parents → App" in text
