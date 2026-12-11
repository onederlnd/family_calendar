"""Runs Google sync in the background: every few minutes, and soon after a change here."""

import asyncio
import logging
import threading

import httpx2

from app.config import Settings
from app.google.sync import SyncReport, sync_all

log = logging.getLogger(__name__)


class SyncRunner:
    def __init__(self, settings: Settings, session_factory, http: httpx2.Client):
        self.settings = settings
        self.session_factory = session_factory
        self.http = http
        self._lock = threading.Lock()  # one sync at a time
        self._wake: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task | None = None

    def sync_now(self) -> SyncReport:
        """Run a sync in the calling thread (waits if one is already running)."""
        with self._lock, self.session_factory() as db:
            return sync_all(db, self.http, self.settings)

    def trigger(self) -> None:
        """Ask the background loop to sync soon. Safe to call from any thread."""
        if self._loop and self._wake:
            self._loop.call_soon_threadsafe(self._wake.set)

    def start(self) -> None:
        if not self.settings.google_configured or self.settings.google_sync_minutes <= 0:
            return
        self._loop = asyncio.get_running_loop()
        self._wake = asyncio.Event()
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        interval = self.settings.google_sync_minutes * 60
        await asyncio.sleep(2)  # let the app finish starting
        while True:
            try:
                report = await asyncio.to_thread(self.sync_now)
                if report.errors:
                    log.warning("Google sync problems: %s", "; ".join(report.errors))
            except Exception:  # never let one bad sync stop future ones
                log.exception("Google sync failed")
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=interval)
                await asyncio.sleep(1)  # gather a burst of quick edits into one sync
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
