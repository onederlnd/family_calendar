"""Tries a new version before it replaces the one that's running.

The new version gets its own folder (data/update-trial), its own packages and a copy of the
database, and starts there on a port only this computer can reach. If it doesn't install, start
or show the wall, the update stops and nothing real has changed. The copy has no key for the
saved Google sign-ins, and Google and backups are off, so a trial can't change anything.
"""

import logging
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from app.backup import database_file
from app.updater import UpdateError, find_uv

log = logging.getLogger(__name__)

FOLDER = Path("data") / "update-trial"  # in the app's folder; git ignores data/
START_WAIT = 300  # seconds: a Pi can be slow, and may have to upgrade the database first
DIDNT_START = "The new version didn't start in a test, so it wasn't installed. Nothing was changed."


class Trial:
    def __init__(self, database_url: str, wait: float = START_WAIT):
        self.database_url = database_url
        self.wait = wait

    def __call__(self, repo: Path, target: str) -> None:
        """Raises UpdateError if the version at `target` doesn't work here."""
        folder = repo / FOLDER
        self._clean(repo, folder)  # left over if the power went out during a trial
        folder.mkdir(parents=True, mode=0o700)
        try:
            code = folder / "code"
            self._run(["git", "-C", str(repo), "worktree", "add", "--quiet", "--detach", "--force", str(code), target], repo)
            uv = find_uv()
            if uv:
                self._run([uv, "sync", "--frozen", "--no-dev"], code)
            self._copy_database(folder / "family.db")
            self._start(folder, code)
        finally:
            self._clean(repo, folder)

    def _run(self, command: list[str], cwd: Path) -> None:
        try:
            done = subprocess.run(command, cwd=cwd, env=self._env(), capture_output=True, text=True, timeout=900, check=False)
        except subprocess.TimeoutExpired:
            raise UpdateError("Getting the new version ready took too long. Nothing was changed.")
        if done.returncode != 0:
            log.error("Trying the new version: %s failed: %s", " ".join(command[:2]), done.stderr.strip())
            raise UpdateError("The new version couldn't be made ready, so it wasn't installed. Nothing was changed.")

    def _env(self, **more: str) -> dict[str, str]:
        # Without VIRTUAL_ENV, so the packages go in the trial's own folder.
        return {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT")} | more

    def _copy_database(self, to: Path) -> None:
        source = database_file(self.database_url)
        if source is None or not source.exists():
            return
        src, dst = sqlite3.connect(source), sqlite3.connect(to)
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()

    def _start(self, folder: Path, code: Path) -> None:
        own = code / ".venv" / "bin" / "python"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        env = self._env(FC_DATABASE_URL=f"sqlite:///{folder / 'family.db'}", FC_BACKUP_DIR=str(folder / "backups"),
                        FC_BACKUP_KEEP="0", FC_GOOGLE_SYNC_MINUTES="0")
        output = folder / "output.txt"
        with output.open("w") as out:
            app = subprocess.Popen([str(own) if own.exists() else sys.executable, "-m", "uvicorn", "app.main:app",
                                    "--host", "127.0.0.1", "--port", str(port)], cwd=code, env=env, stdout=out, stderr=out)
        try:
            end = time.monotonic() + self.wait
            while app.poll() is None and time.monotonic() < end:
                if self._answers(port, "/healthz"):
                    if self._answers(port, "/"):  # the wall itself
                        return
                    break
                time.sleep(0.5)
            log.error("The new version didn't work in a trial. The end of what it said:\n%s", output.read_text()[-3000:])
            raise UpdateError(DIDNT_START)
        finally:
            app.terminate()
            try:
                app.wait(15)
            except subprocess.TimeoutExpired:
                app.kill()
                app.wait()

    @staticmethod
    def _answers(port: int, page: str) -> bool:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{page}", timeout=30) as r:
                return r.status == 200
        except (OSError, urllib.error.URLError):
            return False

    @staticmethod
    def _clean(repo: Path, folder: Path) -> None:
        shutil.rmtree(folder, ignore_errors=True)
        subprocess.run(["git", "-C", str(repo), "worktree", "prune"], capture_output=True, check=False)
