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
    check = Updater(app, install_packages=[]).check()
    assert check.current.subject == "First version"
    assert check.new_changes == [] and not check.can_update


def test_finds_and_installs_new_versions(repos, monkeypatch):
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.delenv("FC_RESTARTS_ITSELF", raising=False)
    dev, app = repos
    commit(dev, "app.txt", "v2", "Second version")
    commit(dev, "app.txt", "v3", "Third version")
    git(dev, "push", "-q", "origin", "main")

    restarts = []
    updater = Updater(app, install_packages=["true"], restart=lambda: restarts.append(1))
    check = updater.check()
    assert [c.subject for c in check.new_changes] == ["Third version", "Second version"]
    assert check.can_update
    assert (app / "app.txt").read_text() == "v1"  # checking never changes anything

    assert updater.start_install()
    wait_for(updater)
    assert updater.state == "done" and "Restart the app" in updater.message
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
    updater = Updater(app, install_packages=[], restart=lambda: restarts.append(1))
    updater.start_install()
    wait_for(updater)
    assert updater.state == "restarting" and "Restarting" in updater.message
    assert restarts == [1]


def test_refuses_when_this_copy_has_its_own_changes(repos):
    dev, app = repos
    commit(dev, "app.txt", "v2", "Second version")
    git(dev, "push", "-q", "origin", "main")
    (app / "app.txt").write_text("edited by hand")
    updater = Updater(app, install_packages=[], restart=lambda: None)
    check = updater.check()
    assert check.new_changes and not check.can_update and "changes of its own (app.txt)" in check.problem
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

    updater = Updater(app, install_packages=[], restart=lambda: None)
    check = updater.check()
    assert check.can_update and sorted(check.set_aside) == [".env.example", "docs/setup.md", "uv.lock"]
    assert updater.start_install()
    wait_for(updater)
    assert updater.state == "done", updater.message
    assert "were saved in data/update-backups/" in updater.message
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
    updater = Updater(app, install_packages=[], restart=lambda: None)
    check = updater.check()
    assert "(app.txt)" in check.problem and "uv.lock" not in check.problem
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
    check = Updater(app, install_packages=[]).check()
    assert not check.can_update and "GitHub doesn't" in check.problem


def test_refuses_on_another_branch(repos):
    dev, app = repos
    git(app, "checkout", "-q", "-b", "experiment")
    commit(dev, "app.txt", "v2", "Second version")
    git(dev, "push", "-q", "origin", "main")
    check = Updater(app, install_packages=[]).check()
    assert not check.can_update and "experiment" in check.problem


def test_package_install_failure_is_reported(repos, monkeypatch):
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    dev, app = repos
    commit(dev, "app.txt", "v2", "Second version")
    git(dev, "push", "-q", "origin", "main")
    updater = Updater(app, install_packages=["false"], restart=lambda: None)
    updater.start_install()
    wait_for(updater)
    assert updater.state == "failed" and FINISH_BY_HAND in updater.message


def test_github_unreachable(repos):
    _, app = repos
    git(app, "remote", "set-url", "origin", str(app.parent / "missing.git"))
    with pytest.raises(UpdateError, match="Couldn't reach GitHub"):
        Updater(app, install_packages=[]).check()


def test_not_a_git_copy(tmp_path):
    with pytest.raises(UpdateError, match="wasn't downloaded with git"):
        Updater(tmp_path, install_packages=[]).check()
    assert Updater(tmp_path, install_packages=[]).current() is None


def test_source_never_shows_a_password(repos):
    _, app = repos
    git(app, "remote", "set-url", "origin", "https://someone:secret-token@github.com/family/calendar.git")
    assert Updater(app, install_packages=[]).source() == "github.com/family/calendar"


def test_only_one_update_at_a_time(repos):
    _, app = repos
    updater = Updater(app, install_packages=["sleep", "1"], restart=lambda: None)
    updater._lock.acquire()
    try:
        assert updater.start_install() is False
    finally:
        updater._lock.release()


# ---------- The Updates page ----------

@pytest.fixture
def app_client(settings, repos, monkeypatch):
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    dev, app = repos
    updater = Updater(app, install_packages=[], restart=lambda: None)
    with TestClient(create_app(settings, updater=updater)) as c:
        c.post("/setup", data={"household_name": "T", "name": "Alex", "color": GREEN,
                               "passcode": CODE, "passcode_confirm": CODE})
        yield c, dev, app, updater


def test_updates_page(app_client):
    client, dev, app, updater = app_client
    html = client.get("/portal/updates").text
    assert "First version" in html and "Check for Updates" in html
    assert "You're up to date" in client.post("/portal/updates/check").text

    commit(dev, "app.txt", "v2", "Second version")
    git(dev, "push", "-q", "origin", "main")
    html = client.post("/portal/updates/check").text
    assert "Second version" in html and "Update now" in html

    resp = client.post("/portal/updates/install", follow_redirects=False)
    assert resp.headers["location"] == "/portal/updates"
    wait_for(updater)
    assert client.get("/portal/updates/status").json()["state"] == "done"
    assert (app / "app.txt").read_text() == "v2"
    assert "Restart the app" in client.get("/portal/updates").text


def test_updates_need_the_portal(app_client):
    client, dev, app, updater = app_client
    commit(dev, "app.txt", "v2", "Second version")
    git(dev, "push", "-q", "origin", "main")
    client.post("/portal/lock")
    for method, url in [("get", "/portal/updates"), ("post", "/portal/updates/check"),
                        ("post", "/portal/updates/install"), ("get", "/portal/updates/status")]:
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
