"""A new version is tried before it replaces the old one, and update.sh goes back if it must.

These run the real deploy/pi/update.sh and really start the app, in temp folders. Only the
service (systemctl), its answer (curl), the package installer (uv) and sudo are stand-ins.
"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app.migrate import upgrade_database
from app.update_trial import Trial
from app.updater import UpdateError, Updater
from tests.test_updates import git, wait_for

fcntl = pytest.importorskip("fcntl", reason="update.sh is for the Pi, not for Windows")

ROOT = Path(__file__).parent.parent
STAND_INS = {
    # Makes a .venv that uses this test's own packages. A file called no-packages breaks it.
    "uv": f'''[ -e no-packages ] && echo "no such package" >&2 && exit 1
[ -e no-packages-for-real ] && case "$PWD" in */update-trial/*) ;; *) exit 1 ;; esac
mkdir -p .venv/bin && printf '#!/bin/sh\\nexec "{sys.executable}" "$@"\\n' > .venv/bin/python && chmod +x .venv/bin/python''',
    "sudo": '''[ "$1" = -u ] && shift 2; [ "$1" = -H ] && shift; exec "$@"''',
    # Starting the service upgrades the database if the new version came with a "upgrades" file.
    "systemctl": '''echo "$1" >> "$STAND_IN/service"
[ "$1" = restart ] && [ -e upgrades ] && "$REAL_PYTHON" -c "import sqlite3; c = sqlite3.connect('data/family.db'); c.execute('UPDATE alembic_version SET version_num = 1'); c.commit()"
exit 0''',
    "curl": "[ ! -e doesnt-answer ]",
    "sleep": "exit 0",
}


class Pi:
    def __init__(self, tmp: Path):
        self.dev, self.app, self.tmp = tmp / "dev", tmp / "app", tmp
        self.bin = tmp / "bin"
        self.bin.mkdir()
        for name, script in STAND_INS.items():
            (self.bin / name).write_text("#!/bin/bash\n" + script + "\n")
            (self.bin / name).chmod(0o755)
        github = tmp / "github.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(github)], check=True)
        subprocess.run(["git", "clone", "-q", str(github), str(self.dev)], check=True, capture_output=True)
        git(self.dev, "checkout", "-q", "-b", "main")
        for name in ["app", "migrations", "deploy"]:
            shutil.copytree(ROOT / name, self.dev / name, ignore=shutil.ignore_patterns("__pycache__"))
        for name in ["alembic.ini", "pyproject.toml", "uv.lock", ".gitignore"]:
            shutil.copy(ROOT / name, self.dev / name)
        self.push("First", release="1.0.0")
        subprocess.run(["git", "clone", "-q", str(github), str(self.app)], check=True, capture_output=True)
        self.db = self.app / "data" / "family.db"
        self.db.parent.mkdir()
        upgrade_database(f"sqlite:///{self.db}")
        subprocess.run([str(self.bin / "uv")], cwd=self.app, check=True)
        self.first = self.at()

    def push(self, message: str, release: str | None = None, **files: str) -> None:
        for name, text in files.items():
            (self.dev / name.replace("__", "/")).write_text(text)
        if release:
            (self.dev / "app/version.py").write_text(f'VERSION = "{release}"\n')
            (self.dev / "app/release_notes.json").write_text(json.dumps([{"version": release, "notes": ["New."]}]))
        git(self.dev, "add", "-A")
        git(self.dev, "commit", "-q", "--allow-empty", "-m", message)
        if release:
            git(self.dev, "tag", f"v{release}")
        git(self.dev, "push", "-q", "--tags", "origin", "main")

    def update(self, *args: str) -> subprocess.CompletedProcess:
        env = os.environ | {"PATH": f"{self.bin}:{os.environ['PATH']}", "STAND_IN": str(self.tmp), "REAL_PYTHON": sys.executable}
        return subprocess.run([str(self.app / "deploy/pi/update.sh"), *args], capture_output=True, text=True, env=env, timeout=120)

    def at(self) -> str:
        return git(self.app, "rev-parse", "HEAD")

    def service(self) -> list[str]:
        log = self.tmp / "service"
        return log.read_text().split() if log.exists() else []

    def data(self) -> list[str]:
        with sqlite3.connect(self.db) as db:
            return list(db.iterdump())

    def untouched(self) -> bool:
        return self.at() == self.first and self.service() == [] and git(self.app, "status", "--porcelain") == ""


@pytest.fixture
def pi(tmp_path):
    return Pi(tmp_path)


def test_a_good_version_is_tried_and_then_installed(pi):
    before = pi.data()
    (pi.app / "data/update-trial/code").mkdir(parents=True)  # the power went out during the last trial
    pi.push("Better", release="1.1.0")
    done = pi.update()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Trying the new version" in done.stdout and "Updated and running" in done.stdout
    assert pi.at() == git(pi.dev, "rev-parse", "v1.1.0") and pi.service() == ["restart"]
    assert pi.data() == before and not (pi.app / "data/update-trial").exists()
    assert len(git(pi.app, "worktree", "list").splitlines()) == 1


BAD_MIGRATION = '''revision = "bad"
down_revision = "{head}"
def upgrade():
    from alembic import op
    op.execute("DELETE FROM household")
    raise RuntimeError("broken upgrade")
'''


@pytest.mark.parametrize("what", ["start", "wall", "packages", "database"])
def test_a_broken_version_changes_nothing(pi, what):
    files = {"start": {"app__main.py": "raise RuntimeError('broken')\n"},
             "wall": {"app__routes__wall.py": (ROOT / "app/routes/wall.py").read_text().replace(
                 '@router.get("/")', '@router.get("/not-the-wall")')},
             "packages": {"no-packages": ""}}
    with sqlite3.connect(pi.db) as db:
        head = db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    files["database"] = {"migrations__versions__bad.py": BAD_MIGRATION.format(head=head)}
    before = pi.data()
    pi.push("Broken", release="1.1.0", **files[what])
    done = pi.update()
    assert done.returncode == 1 and "Nothing was changed" in done.stdout, done.stdout + done.stderr
    assert pi.untouched() and pi.data() == before and not (pi.app / "data/update-trial").exists()


def test_unfinished_changes_wait_for_a_version_unless_you_ask(pi):
    pi.push("Not finished")
    done = pi.update()
    assert done.returncode == 0 and "no newer version yet" in done.stdout and pi.untouched()

    assert pi.update("--newest").returncode == 0
    ahead = pi.at()
    assert ahead == git(pi.dev, "rev-parse", "main") != pi.first
    done = pi.update()  # now newer than the last finished version: it stays, and never goes backwards
    assert "no newer version yet" in done.stdout and pi.at() == ahead

    pi.push("Finished", release="1.1.0")
    assert pi.update().returncode == 0 and pi.at() == git(pi.dev, "rev-parse", "v1.1.0")


def test_one_update_at_a_time(pi):
    pi.push("Better", release="1.1.0")
    for held in ["deploy/pi", ".git"]:  # by another update.sh, and by the app's own Install button
        fd = os.open(pi.app / held, os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
        done = pi.update()
        os.close(fd)
        assert done.returncode == 1 and "already running" in done.stdout and pi.untouched()


def test_goes_back_if_it_doesnt_answer_after_the_restart(pi):
    pi.push("Only works in the trial", release="1.1.0", **{"doesnt-answer": ""})
    done = pi.update()
    assert done.returncode == 1 and "the one you had is back and running" in done.stderr, done.stderr
    assert pi.at() == pi.first and pi.service() == ["restart", "stop", "start"]
    done = pi.update()  # not again, also not overnight
    assert done.returncode == 1 and "waits for the next one" in done.stdout and pi.at() == pi.first
    (pi.dev / "doesnt-answer").unlink()
    pi.push("Fixed", release="1.1.1")
    assert pi.update().returncode == 0 and pi.at() == git(pi.dev, "rev-parse", "v1.1.1")


def test_never_puts_old_code_on_an_upgraded_database(pi):
    pi.push("Upgrades the data, then stops answering", release="1.1.0", **{"doesnt-answer": "", "upgrades": ""})
    done = pi.update()
    assert done.returncode == 1 and "already upgraded" in done.stderr and "before-upgrade.db" in done.stderr
    assert pi.at() == git(pi.dev, "rev-parse", "v1.1.0") and pi.service() == ["restart", "stop", "start"]


def test_packages_that_fail_for_real_bring_the_old_version_back(pi, monkeypatch):
    monkeypatch.setenv("PATH", f"{pi.bin}:{os.environ['PATH']}")
    pi.push("Better", release="1.1.0", **{"no-packages-for-real": ""})
    updater = Updater(pi.app, trial=Trial(f"sqlite:///{pi.db}"), restart=lambda: pytest.fail("restarted"))
    assert updater.start_install()
    wait_for(updater, 60)
    assert updater.state == "failed" and "stays on the one it had" in updater.message
    assert pi.untouched()


def test_the_trial_has_no_key_and_only_answers_this_computer(pi, monkeypatch):
    monkeypatch.setenv("PATH", f"{pi.bin}:{os.environ['PATH']}")
    (pi.app / "data/secret.key").write_text("the real key")
    started = []
    real = subprocess.Popen

    def popen(command, *args, **kwargs):
        if "uvicorn" in command:
            started.append((command, kwargs["env"], sorted(p.name for p in Path(kwargs["cwd"]).parent.iterdir())))
        return real(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", popen)
    Trial(f"sqlite:///{pi.db}")(pi.app, "HEAD")
    [(command, env, files)] = started
    assert "127.0.0.1" in command and env["FC_GOOGLE_SYNC_MINUTES"] == "0" and env["FC_BACKUP_KEEP"] == "0"
    assert "update-trial" in env["FC_DATABASE_URL"] and "secret.key" not in files
    with pytest.raises(UpdateError):
        Trial(f"sqlite:///{pi.db}", wait=0)(pi.app, "HEAD")  # too slow counts as not working
