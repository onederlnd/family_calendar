// A kid's page: keep the "Next up" countdown ticking ("in 1 hr 20 min").
(function () {
  const el = document.querySelector(".kd-count[data-at]");
  if (!el) return;
  const at = new Date(el.dataset.at).getTime();
  function tick() {
    const mins = Math.floor((at - Date.now()) / 60000);
    if (mins <= 0) { el.textContent = "now!"; return; }
    const h = Math.floor(mins / 60), m = mins % 60;
    el.textContent = "in " + (h ? h + " hr" + (m ? " " + m + " min" : "") : m + " min");
  }
  tick();
  setInterval(tick, 30000);
})();
