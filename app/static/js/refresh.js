// Keep the wall up to date: when anything changes (an event added from a phone, say),
// reload the page. Waits until nobody has touched the screen for a few seconds.
(function () {
  const POLL_MS = 20000;
  const QUIET_MS = 8000;
  const current = document.body.dataset.version;
  let lastTouch = 0;
  ["pointerdown", "keydown"].forEach((ev) =>
    window.addEventListener(ev, () => (lastTouch = Date.now()), { passive: true })
  );

  async function check() {
    try {
      const resp = await fetch("/api/version", { cache: "no-store" });
      if (!resp.ok) return;
      const { version } = await resp.json();
      if (String(version) !== current && Date.now() - lastTouch > QUIET_MS) location.reload();
    } catch (e) {
      // Server restarting or network blip: try again next time.
    }
  }
  setInterval(check, POLL_MS);
})();
