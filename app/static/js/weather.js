// Weather in the wall's header. Hidden when it's turned off or can't be reached.
(function () {
  const box = document.getElementById("weather");
  if (!box) return;
  const REFRESH_MS = 10 * 60 * 1000;

  async function load() {
    try {
      const resp = await fetch("/api/weather", { cache: "no-store" });
      const w = await resp.json();
      if (!w.ok) { box.hidden = true; return; }
      document.getElementById("weather-icon").textContent = w.emoji;
      document.getElementById("weather-head").textContent = w.headline;
      document.getElementById("weather-detail").textContent = w.detail;
      box.dataset.kind = w.kind;
      box.hidden = false;
    } catch (e) {
      // Keep showing the last reading; the next try may work.
    }
  }
  load();
  setInterval(load, REFRESH_MS);
})();
