// Night mode for the wall: between the parent-chosen times, cover the screen with black and a
// dim clock. A tap wakes it; it goes dark again after a couple of minutes untouched.
(function () {
  const WAKE_MS = 2 * 60 * 1000;
  let settings = null;
  let lastTouch = 0;

  const cover = document.createElement("div");
  cover.className = "night-cover";
  cover.hidden = true;
  cover.innerHTML = '<div class="night-clock"></div><div class="night-hint">Tap to wake</div>';
  document.body.appendChild(cover);
  const clock = cover.querySelector(".night-clock");

  // Taps that wake the screen shouldn't also press whatever is underneath.
  cover.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    e.stopPropagation();
    lastTouch = Date.now();
    update();
  });
  ["pointerdown", "keydown"].forEach((ev) =>
    window.addEventListener(ev, () => (lastTouch = Date.now()), { passive: true })
  );

  function minutesNow(tz) {
    const parts = new Intl.DateTimeFormat("en-US", { timeZone: tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
      .formatToParts(new Date());
    const get = (t) => parseInt(parts.find((p) => p.type === t).value, 10);
    return get("hour") * 60 + get("minute");
  }
  const toMinutes = (hhmm) => parseInt(hhmm.slice(0, 2), 10) * 60 + parseInt(hhmm.slice(3, 5), 10);

  function isNight() {
    if (!settings || !settings.night.enabled) return false;
    const now = minutesNow(settings.timezone);
    const start = toMinutes(settings.night.start);
    const end = toMinutes(settings.night.end);
    // 21:30 → 06:30 wraps past midnight.
    return start < end ? now >= start && now < end : now >= start || now < end;
  }

  function update() {
    const dark = isNight() && Date.now() - lastTouch > WAKE_MS;
    cover.hidden = !dark;
    document.documentElement.classList.toggle("night", dark);
    if (dark) {
      clock.textContent = new Intl.DateTimeFormat(undefined, {
        timeZone: settings.timezone, hour: "numeric", minute: "2-digit",
      }).format(new Date());
    }
  }

  async function load() {
    try {
      const resp = await fetch("/api/screen", { cache: "no-store" });
      if (resp.ok) settings = await resp.json();
    } catch (e) {
      // Keep the last settings if the server is briefly unreachable.
    }
    update();
  }

  load();
  setInterval(update, 15000);
  setInterval(load, 5 * 60 * 1000);
})();
