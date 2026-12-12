// The wall screen stays on: ask the browser not to dim or lock the screen while the wall is
// showing, and ask again whenever it comes back into view (browsers drop the lock when the
// page is hidden). Needs a secure page (https, or localhost); elsewhere it does nothing, and
// the tablet's own "stay awake" setting does the job.
(function () {
  if (!("wakeLock" in navigator)) return;
  let lock = null;
  async function keepAwake() {
    if (document.visibilityState !== "visible" || lock) return;
    try {
      lock = await navigator.wakeLock.request("screen");
      lock.addEventListener("release", () => (lock = null));
    } catch (e) {
      lock = null; // e.g. battery saver on: try again next time the page shows
    }
  }
  document.addEventListener("visibilitychange", keepAwake);
  window.addEventListener("pointerdown", keepAwake, { passive: true });
  keepAwake();
})();
