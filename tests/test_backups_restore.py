"""Backups with the key, USB sticks, download, restore (from a backup or a file), status,
and the nightly follow-ups (USB copy, overnight updates)."""

import io
import os
import sqlite3
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import backup
from app.backup import (
    BEFORE_RESTORE,
    MANUAL,
    NIGHTLY,
    RestoreError,
    backup_dir,
    copy_to_usb,
    list_backups,
    make_backup,
    read_upload,
)
from tests.test_system import CODE, GREEN, rows


@pytest.fixture
def parent(client):
    client.post("/setup", data={"household_name": "Testers", "name": "Alex", "color": GREEN,
                                "passcode": CODE, "passcode_confirm": CODE})


def key_file(settings) -> Path:
    return Path(settings.database_url.removeprefix("sqlite:///")).parent / "secret.key"


def add_member(client, name):
    client.post("/portal/members/new", data={"name": name, "role": "kid", "color": "#2563eb"})


def names(settings):
    return [r[0] for r in rows(settings, "SELECT name FROM member ORDER BY id")]


def test_backups_keep_the_key_beside_them(client, settings, parent):
    key = key_file(settings)
    if not key.exists():
        key.write_bytes(b"k" * 44)
    path = make_backup(settings.database_url, backup_dir(settings), NIGHTLY, keep=14)
    saved = path.parent / "secret.key"
    assert saved.read_bytes() == key.read_bytes() and oct(saved.stat().st_mode & 0o777) == "0o600"
    assert [b.name for b in list_backups(path.parent)] == [path.name]  # the key isn't listed as a backup


def test_restore_a_backup_saves_today_first(client, settings, parent):
    add_member(client, "Sam")
    old = make_backup(settings.database_url, backup_dir(settings), NIGHTLY, keep=14)
    add_member(client, "Kim")
    assert names(settings) == ["Alex", "Sam", "Kim"]
    version = rows(settings, "SELECT data_version FROM household")[0][0]

    resp = client.post(f"/portal/backups/{old.name}/restore", follow_redirects=False)
    assert resp.headers["location"] == "/portal/app?notice=restored#backups"
    assert names(settings) == ["Alex", "Sam"]
    assert rows(settings, "SELECT data_version FROM household")[0][0] != version  # the walls reload
    [safety] = [b for b in list_backups(backup_dir(settings)) if b.kind == BEFORE_RESTORE]
    with sqlite3.connect(safety.path) as conn:
        assert [r[0] for r in conn.execute("SELECT name FROM member ORDER BY id")] == ["Alex", "Sam", "Kim"]
    assert "Restored." in client.get("/portal/app?notice=restored").text
    assert "Before a restore" in client.get("/portal/backups").text
    assert client.get("/").status_code == 200 and client.get("/portal").status_code == 200  # the app still works on the restored data

    # And back again, from the safety copy.
    client.post(f"/portal/backups/{safety.name}/restore")
    assert names(settings) == ["Alex", "Sam", "Kim"]


def test_download_a_copy_and_restore_it_from_a_file(client, settings, parent):
    add_member(client, "Sam")
    resp = client.get("/portal/backups/download")
    assert resp.status_code == 200 and resp.headers["content-type"] == "application/zip"
    assert 'filename="family-calendar-' in resp.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
        members = z.namelist()
    assert any(n.endswith("-manual.db") for n in members)
    zipped = resp.content

    add_member(client, "Kim")
    resp = client.post("/portal/backups/restore-file", files={"file": ("copy.zip", zipped, "application/zip")},
                       follow_redirects=False)
    assert resp.status_code == 303 and names(settings) == ["Alex", "Sam"]

    # A bare .db works too.
    newest = list_backups(backup_dir(settings))[0]
    resp = client.post("/portal/backups/restore-file", files={"file": ("x.db", newest.path.read_bytes())},
                       follow_redirects=False)
    assert resp.status_code == 303


def test_a_zip_from_another_device_brings_its_key(client, settings, parent, tmp_path):
    key = key_file(settings)
    key.write_bytes(b"old-key")
    path = make_backup(settings.database_url, backup_dir(settings), MANUAL, keep=5)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.write(path, path.name)
        z.writestr("secret.key", b"new-key")
    resp = client.post("/portal/backups/restore-file", files={"file": ("copy.zip", data.getvalue())},
                       follow_redirects=False)
    assert resp.status_code == 303
    assert key.read_bytes() == b"new-key" and os.stat(key).st_mode & 0o077 == 0
    [kept] = list(key.parent.glob("secret.key.before-restore-*"))
    assert kept.read_bytes() == b"old-key"


@pytest.mark.parametrize("data, says", [
    (b"hello", "isn't a calendar backup"),
    (b"SQLite format 3\x00" + b"\x00" * 200, "damaged"),
])
def test_files_that_arent_backups_are_refused(client, settings, parent, data, says):
    add_member(client, "Sam")
    resp = client.post("/portal/backups/restore-file", files={"file": ("x.db", data)})
    assert resp.status_code == 400 and says in resp.text.replace("&#39;", "'")
    assert names(settings) == ["Alex", "Sam"]
    assert not [b for b in list_backups(backup_dir(settings)) if b.kind == BEFORE_RESTORE]
    assert not list(backup_dir(settings).glob("upload-*"))


def test_another_sqlite_file_is_refused(client, settings, parent, tmp_path):
    other = tmp_path / "other.db"
    with sqlite3.connect(other) as conn:
        conn.execute("CREATE TABLE notes (x)")
    resp = client.post("/portal/backups/restore-file", files={"file": ("x.db", other.read_bytes())})
    assert resp.status_code == 400 and "isn't a calendar backup" in resp.text.replace("&#39;", "'")


def test_read_upload_rules():
    with pytest.raises(RestoreError):
        read_upload(b"PK\x03\x04 not really a zip")
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("../evil.db", b"SQLite format 3\x00")
    with pytest.raises(RestoreError):
        read_upload(data.getvalue())
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("a.db", b"SQLite format 3\x00")
        z.writestr("b.db", b"SQLite format 3\x00")
    with pytest.raises(RestoreError):
        read_upload(data.getvalue())


def test_restore_needs_the_portal(client, settings, parent):
    old = make_backup(settings.database_url, backup_dir(settings), NIGHTLY, keep=14)
    client.post("/portal/lock")
    for method, url in [("post", f"/portal/backups/{old.name}/restore"), ("post", "/portal/backups/restore-file"),
                        ("get", "/portal/backups/download"), ("get", "/portal/backups/status"),
                        ("post", "/portal/backups/usb"), ("post", "/portal/updates/overnight")]:
        resp = getattr(client, method)(url, follow_redirects=False)
        assert resp.status_code == 303 and resp.headers["location"].startswith("/portal/unlock"), url
    assert len(list_backups(backup_dir(settings))) == 1


def test_unknown_backup_names_are_404(client, settings, parent):
    assert client.post("/portal/backups/..%2Fsecret.key/restore").status_code == 404
    assert client.post("/portal/backups/family-2020-01-01-000000-manual.db/restore").status_code == 404


# ---------- USB sticks and status ----------


def test_copy_to_a_usb_stick_keeps_the_last_ones(settings, tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    (folder / "secret.key").write_bytes(b"k")
    stick = tmp_path / "STICK"
    stick.mkdir()
    for day in range(1, 5):
        p = folder / f"family-2027-01-0{day}-030000-nightly.db"
        p.write_bytes(b"db")
        assert copy_to_usb(p, keep=2, drives=[stick]) == stick / "Family Calendar Backups"
    kept = sorted(p.name for p in (stick / "Family Calendar Backups").iterdir())
    assert kept == ["family-2027-01-03-030000-nightly.db", "family-2027-01-04-030000-nightly.db", "secret.key"]
    assert copy_to_usb(folder / "family-2027-01-04-030000-nightly.db", keep=2, drives=[]) is None


def test_status_and_the_usb_switch(client, settings, parent, monkeypatch, tmp_path):
    stick = tmp_path / "KINGSTON"
    stick.mkdir()
    monkeypatch.setattr(backup, "usb_drives", lambda: [stick])
    s = client.get("/portal/backups/status").json()
    assert s["last"] is None and s["stale"] and s["usb_on"] and s["usb_drive"] == "KINGSTON"

    client.post("/portal/backups/now")
    s = client.get("/portal/backups/status").json()
    assert s["last"] and not s["stale"] and s["usb_last"] and s["recent"][0]["kind"] == MANUAL
    assert len(list((stick / "Family Calendar Backups").glob("*.db"))) == 1

    client.post("/portal/backups/usb", data={"on": ""})
    assert rows(settings, "SELECT backup_to_usb FROM household") == [(0,)]
    client.post("/portal/backups/now")
    assert len(list((stick / "Family Calendar Backups").glob("*.db"))) == 1  # off: not copied
    assert client.get("/portal/backups/status").json()["usb_on"] is False
    client.post("/portal/backups/usb", data={"on": "1"})
    assert rows(settings, "SELECT backup_to_usb FROM household") == [(1,)]

    monkeypatch.setattr(backup, "usb_drives", lambda: [])
    assert client.get("/portal/backups/status").json()["usb_drive"] is None


def test_stale_after_two_days(settings, tmp_path):
    folder = backup_dir(settings)
    folder.mkdir(parents=True)
    (folder / "family-2027-01-01-030000-nightly.db").write_bytes(b"x")
    (folder / "family-2027-01-05-030000-before-upgrade.db").write_bytes(b"x")  # doesn't count
    assert not backup.status(settings, True, now=datetime(2027, 1, 2, 9))["stale"]
    assert backup.status(settings, True, now=datetime(2027, 1, 3, 4))["stale"]


def test_usb_drives_never_fails(monkeypatch):
    assert isinstance(backup.usb_drives(), list)


# ---------- After the nightly backup ----------


class FakeUpdater:
    def __init__(self, can):
        self.can, self.installs = can, 0
        self.state, self.message, self.last_check, self.last_checked = "idle", "", None, None

    def check(self):
        return type("C", (), {"can_update": self.can})()

    def start_install(self):
        self.installs += 1
        return True

    def current(self):
        return None


def test_overnight_updates_only_when_on_and_at_night(settings, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app import main as main_mod
    from app.main import create_app

    fake = FakeUpdater(can=True)
    copied = []
    monkeypatch.setattr(main_mod, "copy_to_usb", lambda path, keep: copied.append(path))
    with TestClient(create_app(settings, updater=fake)) as client:
        client.post("/setup", data={"household_name": "T", "name": "Alex", "color": GREEN,
                                    "passcode": CODE, "passcode_confirm": CODE})
        after = client.app.state.after_nightly
        at = {"hour": 3}

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2027, 1, 2, at["hour"], 10, tzinfo=tz)

        monkeypatch.setattr(main_mod, "datetime", Clock)
        after(tmp_path / "x.db")
        assert fake.installs == 0 and len(copied) == 1  # overnight updates are off by default

        client.post("/portal/updates/overnight", data={"on": "1"})
        assert rows(settings, "SELECT auto_update FROM household") == [(1,)]
        after(tmp_path / "x.db")
        assert fake.installs == 1
        at["hour"] = 14  # the app just started in the afternoon: no surprise update
        after(tmp_path / "x.db")
        assert fake.installs == 1
        fake.can, at["hour"] = False, 4
        after(tmp_path / "x.db")
        assert fake.installs == 1

