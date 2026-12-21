import json
import re
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import GoogleAccount, GoogleCalendar
from app.updater import FINISH_BY_HAND, UpdateError, Updater

GREEN, BLUE = "#2f6f5e", "#2563eb"
CODE = "246810"
GIT_ID = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *GIT_ID, *args], check=True, capture_output=True, text=True).stdout.strip()


def commit(repo: Path, name: str, text: str, message: str) -> None:
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", message)


def release(dev: Path, version: str, notes: list[str], tag: bool = True) -> None:
    """Make a release in the developer's copy: bump app/version.py, add notes, tag, push."""
    (dev / "app").mkdir(exist_ok=True)
    path = dev / "app" / "release_notes.json"
    old = json.loads(path.read_text()) if path.exists() else []
    path.write_text(json.dumps([{"version": version, "date": "2027-01-02", "notes": notes}, *old]))
    commit(dev, "app/version.py", f'VERSION = "{version}"\n', f"Release {version}")
    git(dev, "add", "app/release_notes.json")
    git(dev, "commit", "-q", "--amend", "--no-edit")
    if tag:
        git(dev, "tag", f"v{version}")
    git(dev, "push", "-q", "--tags", "origin", "main")


@pytest.fixture
def repos(tmp_path):
    """A stand-in GitHub (bare repo), a developer's copy that pushes to it, and the app's copy."""
    github = tmp_path / "github.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(github)], check=True)
    dev = tmp_path / "dev"
    subprocess.run(["git", "clone", "-q", str(github), str(dev)], check=True, capture_output=True)
    git(dev, "checkout", "-q", "-b", "main")
    commit(dev, "app.txt", "v1", "First version")
    git(dev, "push", "-q", "origin", "main")
    app = tmp_path / "app"
    subprocess.run(["git", "clone", "-q", str(github), str(app)], check=True, capture_output=True)
    return dev, app


def wait_for(updater: Updater, seconds: float = 10) -> None:
    end = time.time() + seconds
    while updater.state == "running" and time.time() < end:
        time.sleep(0.05)


def test_up_to_date(repos):
    _, app = repos
    check = Updater(app, channel="main", install_packages=[]).check()
    assert check.current.notes == ["Improvements and fixes."]  # not what each change was called
    assert check.new_changes == [] and not check.can_update


def test_finds_and_installs_new_versions(repos, monkeypatch):
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.delenv("FC_RESTARTS_ITSELF", raising=False)
    dev, app = repos
    commit(dev, "app.txt", "v2", "Second version")
    commit(dev, "app.txt", "v3", "Third version")
    git(dev, "push", "-q", "origin", "main")

    restarts = []
    updater = Updater(app, channel="main", install_packages=["true"], restart=lambda: restarts.append(1))
    check = updater.check()
    assert len(check.new_changes) == 2 and {c.notes[0] for c in check.new_changes} == {"Improvements and fixes."}
    assert check.can_update
    assert (app / "app.txt").read_text() == "v1"  # checking never changes anything

    assert updater.start_install()
    wait_for(updater)
    assert updater.state == "done" and "Restart the calendar" in updater.message
    assert (app / "app.txt").read_text() == "v3"
    assert restarts == []  # not run by systemd: asks for a restart instead


@pytest.mark.parametrize("env", [("INVOCATION_ID", "abc"), ("FC_RESTARTS_ITSELF", "1")], ids=["pi", "windows"])
def test_restarts_itself_when_something_starts_it_again(repos, monkeypatch, env):
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.setenv(*env)
    dev, app = repos
    commit(dev, "app.txt", "v2", "Second version")
    git(dev, "push", "-q", "origin", "main")
    restarts = []
    updater = Updater(app, channel="main", install_packages=[], restart=lambda: restarts.append(1))
    updater.start_install()
    wait_for(updater)
    assert updater.state == "restarting" and "Restarting" in updater.message
    assert restarts == [1]


def test_refuses_when_this_copy_has_its_own_changes(repos):
    dev, app = repos
    commit(dev, "app.txt", "v2", "Second version")
    git(dev, "push", "-q", "origin", "main")
    (app / "app.txt").write_text("edited by hand")
    updater = Updater(app, channel="main", install_packages=[], restart=lambda: None)
    check = updater.check()
    assert check.new_changes and not check.can_update and "changed on its computer" in check.problem
    assert "app.txt" not in check.problem and "app.txt" in check.details
    updater.start_install()
    wait_for(updater)
    assert updater.state == "failed"
    assert (app / "app.txt").read_text() == "edited by hand"


def test_edits_to_the_sample_env_lock_and_docs_are_saved_and_undone(repos, monkeypatch):
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.delenv("FC_RESTARTS_ITSELF", raising=False)
    dev, app = repos
    (dev / "docs").mkdir()
    commit(dev, ".env.example", "FC_X=\n", "Sample settings")
    commit(dev, "uv.lock", "lock v1", "Lock")
    commit(dev, "docs/setup.md", "# Setup", "Docs")
    git(dev, "push", "-q", "origin", "main")
    git(app, "pull", "-q")
    commit(dev, "app.txt", "v2", "Second version")
    commit(dev, "uv.lock", "lock v2", "New packages")
    git(dev, "push", "-q", "origin", "main")
    (app / ".env.example").write_text("FC_X=mine\n")
    (app / "uv.lock").write_text("lock edited")
    (app / "docs/setup.md").write_text("# My notes")
    git(app, "add", "docs/setup.md")  # staged counts too

    updater = Updater(app, channel="main", install_packages=[], restart=lambda: None)
    check = updater.check()
    assert check.can_update and sorted(check.set_aside) == [".env.example", "docs/setup.md", "uv.lock"]
    assert updater.start_install()
    wait_for(updater)
    assert updater.state == "done", updater.message
    assert updater.saved_to.startswith("data/update-backups/") and "data/" not in updater.message
    assert (app / "app.txt").read_text() == "v2" and (app / "uv.lock").read_text() == "lock v2"
    assert (app / ".env.example").read_text() == "FC_X=\n" and git(app, "status", "--porcelain", "--untracked-files=no") == ""
    [backup] = (app / "data" / "update-backups").iterdir()
    assert (backup / ".env.example").read_text() == "FC_X=mine\n"
    assert (backup / "uv.lock").read_text() == "lock edited"
    assert (backup / "docs" / "setup.md").read_text() == "# My notes"


def test_a_code_edit_still_stops_it_and_nothing_is_set_aside(repos):
    dev, app = repos
    commit(dev, "uv.lock", "lock v1", "Lock")
    git(dev, "push", "-q", "origin", "main")
    git(app, "pull", "-q")
    commit(dev, "app.txt", "v2", "Second version")
    git(dev, "push", "-q", "origin", "main")
    (app / "app.txt").write_text("edited by hand")
    (app / "uv.lock").write_text("lock edited")
    updater = Updater(app, channel="main", install_packages=[], restart=lambda: None)
    check = updater.check()
    assert "app.txt" in check.details and "uv.lock" not in check.details
    updater.start_install()
    wait_for(updater)
    assert updater.state == "failed" and (app / "uv.lock").read_text() == "lock edited"
    assert not (app / "data").exists()


def test_changed_files_reads_renames_and_spaces():
    from app.updater import changed_files, set_aside_ok

    z = " M app/x.py\0R  new name.md\0old name.md\0M  uv.lock\0"
    assert changed_files(z) == ["app/x.py", "new name.md", "uv.lock"]
    assert set_aside_ok(".env.example") and set_aside_ok("docs/a.md") and set_aside_ok("README.md")
    assert not set_aside_ok("app/x.py") and not set_aside_ok(".env") and not set_aside_ok("scripts/run.ps1")


def test_refuses_when_this_copy_has_its_own_commits(repos):
    dev, app = repos
    commit(app, "local.txt", "x", "Local change")
    commit(dev, "app.txt", "v2", "Second version")
    git(dev, "push", "-q", "origin", "main")
    check = Updater(app, channel="main", install_packages=[]).check()
    assert not check.can_update and "changed on its computer" in check.problem


def test_refuses_on_another_branch(repos):
    dev, app = repos
    git(app, "checkout", "-q", "-b", "experiment")
    commit(dev, "app.txt", "v2", "Second version")
    git(dev, "push", "-q", "origin", "main")
    check = Updater(app, channel="main", install_packages=[]).check()
    assert not check.can_update and "set up for testing" in check.problem


def test_package_install_failure_is_reported(repos, monkeypatch):
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    dev, app = repos
    commit(dev, "app.txt", "v2", "Second version")
    git(dev, "push", "-q", "origin", "main")
    updater = Updater(app, channel="main", install_packages=["false"], restart=lambda: None)
    updater.start_install()
    wait_for(updater)
    assert updater.state == "failed" and "couldn't finish installing" in updater.message and "uv " not in updater.message


def test_github_unreachable(repos):
    _, app = repos
    git(app, "remote", "set-url", "origin", str(app.parent / "missing.git"))
    with pytest.raises(UpdateError, match="Couldn't reach the update server"):
        Updater(app, channel="main", install_packages=[]).check()


def test_not_a_git_copy(tmp_path):
    with pytest.raises(UpdateError, match="can update itself"):
        Updater(tmp_path, channel="main", install_packages=[]).check()
    assert Updater(tmp_path, channel="main", install_packages=[]).current() is None


def test_source_never_shows_a_password(repos):
    _, app = repos
    git(app, "remote", "set-url", "origin", "https://someone:secret-token@github.com/family/calendar.git")
    assert Updater(app, channel="main", install_packages=[]).source() == "github.com/family/calendar"


def test_only_one_update_at_a_time(repos):
    _, app = repos
    updater = Updater(app, channel="main", install_packages=["sleep", "1"], restart=lambda: None)
    updater._lock.acquire()
    try:
        assert updater.start_install() is False
    finally:
        updater._lock.release()


# ---------- Releases ----------


def test_releases_update_to_the_newest_tag_not_the_newest_change(repos, monkeypatch):
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.delenv("FC_RESTARTS_ITSELF", raising=False)
    dev, app = repos
    release(dev, "1.0.0", ["First."])
    git(app, "pull", "-q", "--tags")
    updater = Updater(app, install_packages=[], restart=lambda: None)
    assert updater.current().version == "1.0.0" and updater.current().notes == ["First."]
    assert updater.check().newer == []

    commit(dev, "app.txt", "unfinished", "Work in progress")  # on main, not released
    git(dev, "push", "-q", "origin", "main")
    assert updater.check().newer == []

    release(dev, "1.1.0", ["Second."])
    release(dev, "1.2.0", ["Third.", "Also this."])
    commit(dev, "app.txt", "after", "More work")
    release(dev, "1.10.0", [], tag=False)  # not tagged: not a release
    git(dev, "tag", "nightly")  # not a version tag
    git(dev, "push", "-q", "--tags", "origin", "main")
    check = updater.check()
    assert [r.version for r in check.newer] == ["1.2.0", "1.1.0"] and check.newest.notes == ["Third.", "Also this."]
    assert check.can_update and check.as_dict()["newest"]["version"] == "1.2.0"

    assert updater.start_install()
    wait_for(updater)
    assert updater.state == "done" and "version 1.2.0" in updater.message
    assert updater.current().version == "1.2.0" and (app / "app.txt").read_text() == "unfinished"
    assert updater.check().newer == []


def test_versions_compare_as_numbers_and_missing_notes_get_a_plain_line(repos):
    dev, app = repos
    release(dev, "1.9.0", ["Nine."])
    git(app, "pull", "-q", "--tags")
    commit(dev, "app/version.py", 'VERSION = "1.10.0"\n', "Release 1.10.0 with no notes")
    git(dev, "tag", "v1.10.0")
    git(dev, "push", "-q", "--tags", "origin", "main")
    check = Updater(app, install_packages=[]).check()
    assert [(r.version, r.notes) for r in check.newer] == [("1.10.0", ["Improvements and fixes."])]


def test_a_release_this_copy_cant_reach_by_moving_forward_is_refused(repos):
    dev, app = repos
    release(dev, "1.0.0", ["First."])
    git(app, "pull", "-q", "--tags")
    commit(app, "local.txt", "x", "Local change")
    release(dev, "1.1.0", ["Second."])
    check = Updater(app, install_packages=[]).check()
    assert check.newer and not check.can_update and "changed on its computer" in check.problem


def test_update_messages_never_mention_the_machinery():
    import app.updater as updater_module

    text = Path(updater_module.__file__).read_text()
    shown = re.findall(r'UpdateError\(\s*((?:f?"[^"]*"\s*)+)', text) + re.findall(r'problem = \(?\s*((?:f?"[^"]*"\s*)+)', text)
    shown += [updater_module.CHANGED_HERE, updater_module.GENERIC_NOTE]
    assert len(shown) >= 8
    for line in shown:
        for word in ("git", "GitHub", "commit", "branch", "by hand", "copy", "uv ", ".py", "folder"):
            assert word not in line, line


def test_release_notes_ship_for_this_version():
    from app.version import VERSION

    notes = json.loads((Path(__file__).parent.parent / "app" / "release_notes.json").read_text())
    assert notes[0]["version"] == VERSION and re.fullmatch(r"\d+\.\d+\.\d+", VERSION)
    pyproject = (Path(__file__).parent.parent / "pyproject.toml").read_text()
    assert f'version = "{VERSION}"' in pyproject
    for entry in notes:
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", entry["date"]) and 1 <= len(entry["notes"]) <= 8
        for note in entry["notes"]:
            assert len(note) <= 120 and not re.search(r"github|commit|branch|\bgit\b|[0-9a-f]{7}", note, re.IGNORECASE)


# ---------- The Updates page ----------

@pytest.fixture
def app_client(settings, repos, monkeypatch):
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    dev, app = repos
    release(dev, "1.0.0", ["The first version."])
    git(app, "pull", "-q", "--tags")
    updater = Updater(app, install_packages=[], restart=lambda: None)
    with TestClient(create_app(settings, updater=updater)) as c:
        c.post("/setup", data={"household_name": "T", "name": "Alex", "color": GREEN,
                               "passcode": CODE, "passcode_confirm": CODE})
        yield c, dev, app, updater


def test_updates_page(app_client):
    client, dev, app, updater = app_client
    assert client.get("/portal/updates", follow_redirects=False).headers["location"] == "/portal/app#updates"
    html = client.get("/portal/app").text
    assert "Version 1.0.0" in html and "Check Now" in html and "Last Checked" in html and "Never" in html
    html = client.post("/portal/updates/check").text
    assert "You're Up to Date" in html and "Install Now" not in html and "Today at" in html

    commit(dev, "app.txt", "v2", "Second version")
    release(dev, "1.1.0", ["Bigger buttons on the wall.", "Faster weather."])
    html = client.post("/portal/updates/check").text
    assert "A New Version Is Ready" in html and "Version 1.1.0 · You have 1.0.0" in html
    assert "What's New in 1.1.0" in html and "Bigger buttons on the wall." in html and "Install Now" in html
    for word in ("GitHub", "commit", "branch", "Second version"):
        assert word not in html
    info = client.get("/portal/updates/info").json()
    assert info["current"]["version"] == "1.0.0" and info["newest"]["version"] == "1.1.0"
    assert info["releases"][0]["notes"] == ["Bigger buttons on the wall.", "Faster weather."] and info["can_update"]

    resp = client.post("/portal/updates/install", follow_redirects=False)
    assert resp.headers["location"] == "/portal/app#updates"
    wait_for(updater)
    assert client.get("/portal/updates/status").json() == {
        "state": "done", "message": "Updated to version 1.1.0. Restart the calendar to use it.", "version": "1.1.0"}
    assert (app / "app.txt").read_text() == "v2"
    assert "Restart the calendar" in client.get("/portal/app").text


def test_updates_need_the_portal(app_client):
    client, dev, app, updater = app_client
    commit(dev, "app.txt", "v2", "Second version")
    git(dev, "push", "-q", "origin", "main")
    client.post("/portal/lock")
    for method, url in [("get", "/portal/updates"), ("post", "/portal/updates/check"),
                        ("post", "/portal/updates/install"), ("get", "/portal/updates/status"),
                        ("get", "/portal/updates/info")]:
        resp = getattr(client, method)(url, follow_redirects=False)
        assert resp.headers["location"].startswith("/portal/unlock"), url
    time.sleep(0.2)
    assert (app / "app.txt").read_text() == "v1"


# ---------- Family calendar ----------

def test_new_event_form_knows_the_family_and_personal_calendars(client, settings):
    client.post("/setup", data={"household_name": "T", "name": "Alex", "color": GREEN,
                                "passcode": CODE, "passcode_confirm": CODE})
    client.post("/portal/members/new", data={"name": "Sam", "role": "kid", "color": BLUE})
    with client.app.state.session_factory() as db:
        account = GoogleAccount(household_id=1, member_id=1, email="alex@example.invalid", refresh_token_enc="x")
        db.add(account)
        db.flush()
        db.add_all([
            GoogleCalendar(account_id=account.id, google_id="fam", name="Family", color="#000", writable=True,
                           enabled=True, is_default=True, member_id=None),
            GoogleCalendar(account_id=account.id, google_id="sam", name="Sam's", color="#000", writable=True,
                           enabled=True, is_default=False, member_id=2),
        ])
        db.commit()
    html = " ".join(client.get("/events/new").text.split())
    assert "data-auto-calendar" in html
    # Starts on the family calendar; from Sam's profile, on Sam's own.
    assert 'data-owner="" data-family checked' in html and 'data-owner="2" >' in html
    sam_form = " ".join(client.get("/events/new?who=2").text.split())
    assert 'data-owner="2" checked' in sam_form and 'data-family >' in sam_form
    # Editing an event never switches calendars on its own.
    client.post("/events/new", data={"title": "Picnic", "start_date": "2027-03-10", "start_time": "09:00",
                                     "end_date": "", "end_time": "", "calendar_id": "1", "next": "/"})
    assert "data-auto-calendar" not in client.get("/events/1/edit").text
