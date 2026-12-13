"""Updating the app from GitHub, started by a parent from the portal.

Only ever fast-forwards the `main` branch from the `origin` remote this copy was cloned
from, and refuses if this copy has changes of its own. After installing, a copy run by
systemd (the Pi) restarts itself; the database is backed up automatically when the new
version upgrades it.
"""

import logging
import os
import re
import shutil
import signal
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

BRANCH = "main"


class UpdateError(Exception):
    """Something a parent should read: says what went wrong in plain words."""


@dataclass
class Version:
    commit: str
    date: str
    subject: str


@dataclass
class CheckResult:
    current: Version
    new_changes: list[Version] = field(default_factory=list)
    problem: str | None = None  # why it can't update, if it can't

    @property
    def can_update(self) -> bool:
        return bool(self.new_changes) and self.problem is None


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
    def __init__(self, repo: Path, install_packages: list[str] | None = None, restart=None):
        self.repo = repo
        # Install the new version's packages. --inexact keeps developer tools on a computer.
        uv = find_uv()
        self.install_packages = install_packages if install_packages is not None else (
            [uv, "sync", "--frozen", "--no-dev", "--inexact"] if uv else []
        )
        self.restart = restart if restart is not None else self._restart_self
        self._lock = threading.Lock()
        self.state = "idle"  # idle | running | done | failed
        self.message = ""
        self.last_check: CheckResult | None = None

    # ---------- git ----------

    def _git(self, *args: str, timeout: int = 60) -> str:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
        try:
            done = subprocess.run(
                ["git", "-C", str(self.repo), *args], capture_output=True, text=True, timeout=timeout, env=env
            )
        except FileNotFoundError:
            raise UpdateError("Git isn't installed on this device.")
        except subprocess.TimeoutExpired:
            raise UpdateError("GitHub took too long to answer. Check the internet connection and try again.")
        if done.returncode != 0:
            raise UpdateError(done.stderr.strip().splitlines()[-1] if done.stderr.strip() else f"git {args[0]} failed")
        return done.stdout.strip()

    def _version(self, ref: str) -> Version:
        commit, date, subject = self._git("log", "-1", "--format=%h%x09%cs%x09%s", ref).split("\t", 2)
        return Version(commit, date, subject)

    def source(self) -> str | None:
        """Where updates come from, without any password that might be in the address."""
        try:
            url = self._git("remote", "get-url", "origin")
        except UpdateError:
            return None
        return re.sub(r"//[^/@]*@", "//", url).removesuffix(".git").removeprefix("https://")

    def current(self) -> Version | None:
        try:
            return self._version("HEAD")
        except UpdateError:
            return None

    def check(self) -> CheckResult:
        """Ask GitHub what's new. Never changes this copy."""
        if not (self.repo / ".git").exists():
            raise UpdateError("This copy wasn't downloaded with git, so it can't update itself.")
        current = self._version("HEAD")
        try:
            self._git("fetch", "--quiet", "origin", BRANCH, timeout=90)
        except UpdateError as e:
            raise UpdateError(f"Couldn't reach GitHub ({e}). Check the internet connection and try again.")
        remote = f"origin/{BRANCH}"
        lines = self._git("log", "--format=%h%x09%cs%x09%s", f"HEAD..{remote}")
        new = [Version(*line.split("\t", 2)) for line in lines.splitlines() if line]
        result = CheckResult(current, new)

        branch = self._git("rev-parse", "--abbrev-ref", "HEAD")
        ahead = int(self._git("rev-list", "--count", f"{remote}..HEAD") or 0)
        changed = self._git("status", "--porcelain", "--untracked-files=no")
        if branch != BRANCH:
            result.problem = f"This copy is on the “{branch}” branch, not “{BRANCH}”, so it won't update itself."
        elif changed:
            result.problem = "This copy has changes of its own, so updating could lose them. Update it by hand."
        elif ahead:
            result.problem = "This copy has changes GitHub doesn't, so it won't update itself. Update it by hand."
        self.last_check = result
        return result

    # ---------- installing ----------

    def start_install(self) -> bool:
        """Install in the background. False if an update is already running."""
        if not self._lock.acquire(blocking=False):
            return False
        self.state, self.message = "running", "Downloading the new version…"
        threading.Thread(target=self._install, daemon=True).start()
        return True

    def _install(self) -> None:
        try:
            check = self.check()
            if check.problem:
                raise UpdateError(check.problem)
            if not check.new_changes:
                self.state, self.message = "done", "Already up to date."
                return
            self._git("merge", "--ff-only", "--quiet", f"origin/{BRANCH}")
            if self.install_packages:
                self.message = "Installing…"
                done = subprocess.run(
                    self.install_packages, cwd=self.repo, capture_output=True, text=True, timeout=900
                )
                if done.returncode != 0:
                    log.error("Package install failed: %s", done.stderr)
                    raise UpdateError("The new version downloaded, but installing its packages failed. "
                                      + FINISH_BY_HAND)
            new = self._version("HEAD")
            self.last_check = CheckResult(new)
            if starts_again_by_itself():
                # "restarting" keeps the Updates page waiting until the new version answers.
                self.state, self.message = "restarting", f"Updated to {new.commit}. Restarting…"
                self.restart()
            else:
                self.state, self.message = "done", f"Updated to {new.commit}. Restart the app to use it."
        except UpdateError as e:
            self.state, self.message = "failed", str(e)
        except Exception:
            log.exception("Update failed")
            self.state, self.message = "failed", "The update didn't work. Nothing was changed if it stopped early."
        finally:
            self._lock.release()

    @staticmethod
    def _restart_self() -> None:
        """systemd (Restart=always) or the Windows loop starts the app again once it exits."""
        threading.Timer(2.0, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()
