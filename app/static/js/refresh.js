// Keep the wall up to date: when anything changes (an event added from a phone, say),
// reload the page. Waits until nobody has touched the screen for a few seconds, and never
// throws away something half-typed.
(function () {
  const POLL_MS = 20000;
  const QUIET_MS = 8000;
  const current = document.body.dataset.version;
  let lastTouch = 0;
  ["pointerdown", "keydown"].forEach((ev) =>
    window.addEventListener(ev, () => (lastTouch = Date.now()), { passive: true })
  );

  // After two missed checks (about 40 seconds), say so instead of silently showing old data.
  let failures = 0;
  const banner = document.createElement("div");
  banner.className = "offline-banner";
  banner.setAttribute("role", "status");
  banner.textContent = "Can't reach the calendar right now. Trying again…";
  banner.hidden = true;
  document.body.appendChild(banner);
  function offline() {
    failures += 1;
    if (failures >= 2) banner.hidden = false;
  }

  function typing() {
    return [...document.querySelectorAll("input[type=text], textarea")].some((el) => el.value.trim());
  }

  async function check() {
    try {
      const resp = await fetch("/api/version", { cache: "no-store" });
      if (!resp.ok) return offline();
      const { version } = await resp.json();
      if (failures >= 2 && !typing()) return location.reload(); // back after an outage or update: load fresh
      failures = 0;
      banner.hidden = true;
      if (document.body.dataset.ringing) return; // an alarm is ringing: reload after it's answered
      if (String(version) !== current && Date.now() - lastTouch > QUIET_MS && !typing()) location.reload();
    } catch (e) {
      offline(); // server restarting or network blip: try again next time
    }
  }
  setInterval(check, POLL_MS);
})();
