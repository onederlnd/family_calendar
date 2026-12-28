"""Updating the app, started by a parent from the portal.

Families get releases: the newest version tag (v1.2.3) on the `origin` remote this copy was
downloaded from, with short notes from app/release_notes.json. A developer can follow every
change on `main` instead with FC_UPDATE_CHANNEL=main.

The new version is tried first, apart from the running one (app/update_trial.py). If its packages
then don't install for real, the version from before comes back.

It only ever moves forward (a fast-forward), and refuses if this copy has changes of its own
to the code. Edits to files nobody needs to edit (the sample .env, uv.lock, the docs) are
copied to data/update-backups/ and put back first, so they never block an update. After
that, a copy run by systemd (the Pi) or the Windows loop restarts itself; the database
is backed up automatically when the new version upgrades it.

Everything a parent reads here says "update" and "version": never git, branches or commits.
"""

import json
import logging
import os
import re
import shutil
import signal
import subprocess
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows, where only the app itself updates
    fcntl = None

log = logging.getLogger(__name__)

BRANCH = "main"
BACKUPS = Path("data") / "update-backups"  # in the app's folder; git ignores data/
FAILED = Path("data") / "update-failed"  # the code of a version update.sh had to undo


def set_aside_ok(path: str) -> bool:
    """A file the app never needs edited: an edit to it is saved and undone, not a reason to stop."""
    return path in (".env.example", "uv.lock") or path.endswith(".md")


def changed_files(porcelain_z: str) -> list[str]:
    """The paths in `git status --porcelain -z` (a rename lists the old name too; skip it)."""
    entries, paths = porcelain_z.split("\0"), []
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        paths.append(entry[3:])
        if "R" in entry[:2] or "C" in entry[:2]:
            i += 1
    return paths


class UpdateError(Exception):
    """Something a parent should read: says what went wrong in plain words."""


RELEASE = "release"
MAIN = "main"
TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
VERSION_RE = re.compile(r'^VERSION\s*=\s*"([^"]+)"', re.MULTILINE)
NOTES_FILE = "app/release_notes.json"
GENERIC_NOTE = "Improvements and fixes."
# Why a calendar that was edited on its computer won't update (the files go to the log).
CHANGED_HERE = ("This calendar has been changed on its computer, so it won't update on its own. "
                "Ask whoever set it up to update it.")


def version_key(version: str) -> tuple[int, int, int] | None:
    m = TAG_RE.match("v" + version.removeprefix("v"))
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def notes_for(notes_json: str | None, version: str) -> tuple[str | None, list[str]]:
    """The date and the bullets one version's notes give, from release_notes.json."""
    try:
        for entry in json.loads(notes_json or "[]"):
            if entry.get("version") == version:
                return entry.get("date"), [str(n) for n in entry.get("notes", []) if str(n).strip()]
    except (ValueError, AttributeError, TypeError):
        log.warning("release_notes.json can't be read")
    return None, []


@dataclass
class Release:
    version: str  # "1.2.3"; on the main channel, a short code for the change
    date: str
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"version": self.version, "date": self.date, "notes": self.notes}


@dataclass
class CheckResult:
    current: Release
    newer: list[Release] = field(default_factory=list)  # newest first
    problem: str | None = None  # why it can't update, if it can't (plain words for the family)
    details: str | None = None  # the technical why, for the log and whoever looks after the app
    set_aside: list[str] = field(default_factory=list)  # edited files the update will save and undo
    target: str | None = None  # what to move to: a tag, or origin/main

    @property
    def newest(self) -> Release | None:
        return self.newer[0] if self.newer else None

    @property
    def new_changes(self) -> list[Release]:
        return self.newer

    @property
    def can_update(self) -> bool:
        return bool(self.newer) and self.problem is None

    def as_dict(self) -> dict:
        return {"current": self.current.as_dict(), "newest": self.newest.as_dict() if self.newest else None,
                "releases": [r.as_dict() for r in self.newer], "can_update": self.can_update,
                "problem": self.problem}


def find_uv() -> str | None:
    return shutil.which("uv") or next(
        (str(p) for p in [Path("/usr/local/bin/uv"), Path.home() / ".local/bin/uv", Path.home() / ".cargo/bin/uv"] if p.exists()), None
    )


# What to do by hand when installing the new version's packages fails.
FINISH_BY_HAND = (
    "Run deploy/pi/update.sh on the device to finish." if os.name != "nt"
    else "Open a command prompt in the app's folder, run: uv sync --frozen --no-dev, then restart the app."
)


def under_systemd() -> bool:
    return bool(os.environ.get("INVOCATION_ID"))


def starts_again_by_itself() -> bool:
    """Something starts the app again when it exits: systemd on the Pi, or the background
    loop on Windows (scripts/windows-run.ps1 sets FC_RESTARTS_ITSELF)."""
    return under_systemd() or os.environ.get("FC_RESTARTS_ITSELF") == "1"


class Updater:
    def __init__(self, repo: Path, install_packages: list[str] | None = None, restart=None, channel: str = RELEASE,
                 trial=None):
        self.repo = repo
        self.trial = trial  # called with the folder and the new version; raises UpdateError if it doesn't work
        self.channel = MAIN if channel == MAIN else RELEASE
        # Install the new version's packages. --inexact keeps developer tools on a computer.
        uv = find_uv()
        self.install_packages = install_packages if install_packages is not None else (
            [uv, "sync", "--frozen", "--no-dev", "--inexact"] if uv else []
        )
        self.restart = restart if restart is not None else self._restart_self
        self._lock = threading.Lock()
        self._claimed: int | None = None  # the same, but between this app and update.sh
        self.state = "idle"  # idle | running | done | failed
        self.message = ""
        self.saved_to: str | None = None
        self.last_check: CheckResult | None = None
        self.last_checked: datetime | None = None  # when it last asked (this computer's time)

    # ---------- git (never named to a parent) ----------

    def _run(self, args: tuple[str, ...], timeout: int) -> subprocess.CompletedProcess:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
        try:
            return subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True,
                                  timeout=timeout, env=env, check=False)
        except FileNotFoundError:
            raise UpdateError("This device is missing a tool the updater needs. See the setup guide.")
        except subprocess.TimeoutExpired:
            raise UpdateError("The update server took too long to answer. Check the internet connection "
                              "and try again.")

    def _git(self, *args: str, timeout: int = 60, strip: bool = True) -> str:
        done = self._run(args, timeout)
        if done.returncode != 0:
            log.warning("git %s failed: %s", " ".join(args[:2]), done.stderr.strip())
            raise UpdateError("Something went wrong while updating. Nothing was changed.")
        return done.stdout.strip() if strip else done.stdout

    def _ok(self, *args: str) -> bool:
        return self._run(args, 60).returncode == 0

    def _show(self, ref: str, path: str) -> str | None:
        done = self._run(("show", f"{ref}:{path}"), 60)
        return done.stdout if done.returncode == 0 else None

    def _release_at(self, ref: str, version: str | None = None) -> Release:
        """The version at a ref (its app/version.py unless given), with its notes and date."""
        if version is None:
            m = VERSION_RE.search(self._show(ref, "app/version.py") or "")
            version = m[1] if m else "0.0.0"
        date, notes = notes_for(self._show(ref, NOTES_FILE), version)
        return Release(version, date or self._git("log", "-1", "--format=%cs", ref), notes)

    def source(self) -> str | None:
        """Where updates come from, without any password that might be in the address (for logs)."""
        try:
            url = self._git("remote", "get-url", "origin")
        except UpdateError:
            return None
        return re.sub(r"//[^/@]*@", "//", url).removesuffix(".git").removeprefix("https://")

    def current(self) -> Release | None:
        try:
            if self.channel == MAIN:
                code, date, _ = self._git("log", "-1", "--format=%h%x09%cs%x09%s", "HEAD").split("\t", 2)
                return Release(code, date, [GENERIC_NOTE])
            return self._release_at("HEAD")
        except UpdateError:
            return None

    def check(self) -> CheckResult:
        """Ask what's new. Never changes this copy."""
        if not (self.repo / ".git").exists():
            raise UpdateError("This calendar wasn't installed in a way that can update itself. "
                              "Ask whoever set it up to install it again from the setup guide.")
        try:
            if self.channel == MAIN:
                self._git("fetch", "--quiet", "origin", BRANCH, timeout=90)
            else:
                self._git("fetch", "--quiet", "--tags", "--force", "origin", timeout=90)
        except UpdateError:
            raise UpdateError("Couldn't reach the update server. Check the internet connection and try again.")
        result = self._check_main() if self.channel == MAIN else self._check_releases()
        self.last_checked = datetime.now()

        branch = self._git("rev-parse", "--abbrev-ref", "HEAD")
        changed = changed_files(self._git("status", "--porcelain", "-z", "--untracked-files=no", strip=False))
        code = [p for p in changed if not set_aside_ok(p)]
        result.set_aside = [p for p in changed if set_aside_ok(p)]
        if branch != BRANCH:
            result.problem = "This calendar is set up for testing, so it won't update on its own."
            result.details = f"On branch {branch}, not {BRANCH}."
        elif code:
            result.problem = CHANGED_HERE
            result.details = "Edited files: " + ", ".join(code[:10]) + (f" and {len(code) - 10} more" if len(code) > 10 else "")
        elif result.target and not self._ok("merge-base", "--is-ancestor", "HEAD", result.target):
            result.problem = CHANGED_HERE
            result.details = f"Local commits that {result.target} doesn't have."
        elif result.target and self._undone_before(result.target):
            result.problem = "The newest version didn't work on this device, so it waits for the next one."
        if result.details:
            log.warning("Can't update by itself: %s", result.details)
        self.last_check = result
        return result

    def _undone_before(self, target: str) -> bool:
        failed = self.repo / FAILED
        return failed.is_file() and failed.read_text().strip() == self._git("rev-parse", f"{target}^{{commit}}")

    def _check_main(self) -> CheckResult:
        current = self.current() or Release("?", "")
        lines = self._git("log", "--format=%h%x09%cs%x09%s", f"HEAD..origin/{BRANCH}")
        # The family sees "Improvements and fixes.", not what each change was called.
        newer = [Release(c, d, [GENERIC_NOTE]) for c, d, _ in (line.split("\t", 2) for line in lines.splitlines() if line)]
        return CheckResult(current, newer, target=f"origin/{BRANCH}" if newer else None)

    def _check_releases(self) -> CheckResult:
        current = self._release_at("HEAD")
        have = version_key(current.version) or (0, 0, 0)
        tags = sorted(((version_key(t), t) for t in self._git("tag", "--list", "v*").split() if TAG_RE.match(t)),
                      reverse=True)
        newer = []
        for key, tag in tags:
            if key <= have:
                break
            release = self._release_at(f"refs/tags/{tag}", tag[1:])
            newer.append(release if release.notes else Release(release.version, release.date, [GENERIC_NOTE]))
        return CheckResult(current, newer, target=f"refs/tags/{tags[0][1]}" if newer else None)

    # ---------- installing ----------

    def start_install(self) -> bool:
        """Install in the background. False if an update is already running."""
        if not self._lock.acquire(blocking=False):
            return False
        if not self._claim():
            self._lock.release()
            return False
        self.state, self.message = "running", "Downloading the new version…"
        threading.Thread(target=self._install, daemon=True).start()
        return True

    def _claim(self) -> bool:
        """False if another program is updating this copy. Let go by itself if the power goes out."""
        if fcntl is None or not (self.repo / ".git").exists():
            return True
        claimed = os.open(self.repo / ".git", os.O_RDONLY)
        try:
            fcntl.flock(claimed, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(claimed)
            return False
        self._claimed = claimed
        return True

    def _packages_problem(self) -> str | None:
        """Installs the packages this version needs. Says what went wrong, if anything did."""
        if not self.install_packages:
            return None
        try:
            done = subprocess.run(self.install_packages, cwd=self.repo, capture_output=True, text=True,
                                  timeout=900, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            return str(e)
        return None if done.returncode == 0 else done.stderr or "it gave no reason"

    def _install(self) -> None:
        try:
            check = self.check()
            if check.problem:
                raise UpdateError(check.problem)
            if not check.newer:
                self.state, self.message = "done", "Already up to date."
                return
            if self.trial:
                self.message = "Trying the new version…"
                self.trial(self.repo, check.target)
            saved = self._set_aside(check.set_aside)
            before = self._git("rev-parse", "HEAD")
            self._git("merge", "--ff-only", "--quiet", check.target)
            self.message = "Installing…"
            if problem := self._packages_problem():
                log.error("Package install failed: %s", problem)
                self._git("reset", "--quiet", "--hard", before)
                if problem := self._packages_problem():
                    log.error("The old version's packages failed too: %s. To finish: %s", problem, FINISH_BY_HAND)
                    raise UpdateError("The new version couldn't finish installing. Restart the "
                                      "computer, and if this keeps happening, ask whoever set it up.")
                raise UpdateError("The new version couldn't finish installing, so this calendar stays on the one it had.")
            new = self.current() or Release("?", "")
            self.last_check = CheckResult(new)
            self.saved_to = saved  # edited sample files, kept here (also in the log)
            if starts_again_by_itself():
                # "restarting" keeps the Updates page waiting until the new version answers.
                self.state, self.message = "restarting", f"Updated to version {new.version}. Restarting…"
                self.restart()
            else:
                self.state, self.message = "done", f"Updated to version {new.version}. Restart the calendar to use it."
        except UpdateError as e:
            self.state, self.message = "failed", str(e)
        except Exception:
            log.exception("Update failed")
            self.state, self.message = "failed", "The update didn't work. Nothing was changed if it stopped early."
        finally:
            if self._claimed is not None:
                os.close(self._claimed)
                self._claimed = None
            self._lock.release()

    def _set_aside(self, paths: list[str]) -> str | None:
        """Copy edited harmless files to a dated backup folder, then put GitHub's version back.
        Returns the folder (relative to the app), or None when there was nothing to do."""
        if not paths:
            return None
        folder = BACKUPS / datetime.now().strftime("%Y-%m-%d-%H%M%S")
        for path in paths:
            src = self.repo / path
            if src.is_file():
                dest = self.repo / folder / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
        self._git("checkout", "HEAD", "--", *paths)
        log.info("Saved and undid edits to %s before updating (backup in %s)", ", ".join(paths), folder)
        return folder.as_posix()

    @staticmethod
    def _restart_self() -> None:
        """systemd (Restart=always) or the Windows loop starts the app again once it exits."""
        threading.Timer(2.0, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()
