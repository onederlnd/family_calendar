// Weather in the wall's header: a circle with the icon and temperature. Tapping it grows the
// forecast out of the circle; tapping outside, the close button, Escape, or a minute of quiet
// shrinks it back. Hidden when weather is turned off or can't be reached.
(function () {
  const box = document.getElementById("weather");
  const view = document.getElementById("weather-view");
  if (!box || !view) return;
  const REFRESH_MS = 10 * 60 * 1000;
  const IDLE_MS = 60 * 1000;
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  const $ = (id) => document.getElementById(id);
  let idleTimer = null;
  let closing = null;

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }

  function fill(w) {
    $("weather-icon").textContent = w.emoji;
    $("weather-temp").textContent = w.temp + "°";
    box.setAttribute("aria-label", w.headline + ". " + (w.detail ? w.detail + ". " : "") + "Show the forecast");
    box.dataset.kind = view.dataset.kind = w.kind;

    $("wx-icon").textContent = w.emoji;
    $("wx-place").textContent = w.place || "Weather";
    $("wx-temp").textContent = w.temp + "°";
    $("wx-word").textContent = w.word || "";
    const facts = $("wx-facts");
    facts.replaceChildren();
    const add = (label, value) => {
      if (value === null || value === undefined || value === "") return;
      const li = el("li");
      li.append(el("span", "", label), value);
      facts.append(li);
    };
    add("High", w.high + "°");
    add("Low", w.low + "°");
    if (w.feels !== null && w.feels !== undefined) add("Feels like", w.feels + "°");
    if (w.wind !== null && w.wind !== undefined) add("Wind", w.wind + " " + w.wind_unit);
    add("Sunrise", w.sunrise);
    add("Sunset", w.sunset);
    $("wx-tip").textContent = w.tip || "";
    $("wx-tip").hidden = !w.tip;
    warnings(w.alerts || [], w.heads_up || [], w);

    const hours = $("wx-hours");
    hours.replaceChildren(...(w.hours || []).map((h) => {
      const li = el("li");
      li.append(el("span", "", h.time), el("span", "wx-i", h.emoji), el("span", "wx-t", h.temp + "°"),
        el("span", "wx-rain", h.rain ? "💧" + h.rain + "%" : ""));
      return li;
    }));
    hours.previousElementSibling.hidden = hours.hidden = !(w.hours || []).length;

    const days = w.days || [];
    const lo = Math.min(...days.map((d) => d.low));
    const hi = Math.max(...days.map((d) => d.high));
    const span = Math.max(1, hi - lo);
    $("wx-days").replaceChildren(...days.map((d) => {
      const li = el("li");
      li.setAttribute("aria-label", `${d.name}: ${d.word}, ${d.low}° to ${d.high}°` + (d.rain ? `, ${d.rain}% chance of rain` : ""));
      const bar = el("span", "wx-bar");
      const fillBar = el("i");
      fillBar.style.left = ((d.low - lo) / span) * 100 + "%";
      fillBar.style.right = ((hi - d.high) / span) * 100 + "%";
      bar.append(fillBar);
      li.append(el("span", "", d.name), el("span", "wx-i", d.emoji), el("span", "wx-rain", d.rain ? "💧" + d.rain + "%" : ""),
        el("span", "wx-lo", d.low + "°"), bar, el("span", "wx-hi", d.high + "°"));
      return li;
    }));
    $("wx-days").previousElementSibling.hidden = $("wx-days").hidden = !days.length;
  }

  // Official warnings and "Wear a Coat!" heads-ups: a dot on the circle, a panel on Today,
  // and the full text in the forecast view.
  function warnings(alerts, heads, w) {
    const worst = alerts.length ? "alert" : heads.length ? "tip" : "";
    if (worst) box.dataset.badge = worst; else delete box.dataset.badge;
    const say = alerts.map((a) => a.event).concat(heads.map((h) => h.day + ": " + h.text));
    if (say.length) box.setAttribute("aria-label", box.getAttribute("aria-label") + ". " + say.join(". "));

    const full = $("wx-alerts");
    full.replaceChildren(...alerts.map((a) => {
      const d = el("details", "wx-alert");
      const s = el("summary");
      s.append(el("strong", "", a.event), el("span", "wx-sev", a.severity));
      d.append(s);
      if (a.headline) d.append(el("p", "wx-alert-head", a.headline));
      if (a.text) d.append(el("p", "wx-alert-text", a.text));
      return d;
    }));
    full.hidden = !alerts.length;
    const list = $("wx-heads");
    list.replaceChildren(...heads.map((h) => el("li", "wx-head-chip", h.emoji + " " + h.day + ": " + h.text)));
    list.hidden = !heads.length;
    if (heads.length) $("wx-tip").hidden = true;  // the heads-ups say it better

    const panel = $("fam-weather");
    if (!panel) return;
    $("fam-wx-icon").textContent = w.emoji;
    $("fam-wx-temp").textContent = w.temp + "°";
    $("fam-wx-hilo").textContent = "High " + w.high + "° · Low " + w.low + "°";
    $("fam-tips").replaceChildren(...heads.slice(0, 4).map((h) => {
      const c = el("span", "fam-chip");
      // After 5 PM they're all about tomorrow: say so. Today's need no label.
      if (h.day !== "Today") c.append(el("span", "fam-chip-day", h.day), " ");
      c.append(h.emoji + " " + h.text);
      return c;
    }));
    $("fam-alerts").replaceChildren(...alerts.slice(0, 2).map((a) => {
      const c = el("span", "fam-chip fam-alert sev-" + (a.severity || "").toLowerCase(), "⚠️ " + a.event);
      return c;
    }));
    panel.hidden = false;
    panel.setAttribute("aria-label", "Weather: " + w.temp + "°, high " + w.high + "°, low " + w.low + "°. " +
      (say.length ? say.join(". ") + ". " : "") + "Show the forecast");
  }

  async function load() {
    try {
      const resp = await fetch("/api/weather", { cache: "no-store" });
      const w = await resp.json();
      if (!w.ok) {
        box.hidden = true;
        if ($("fam-weather")) $("fam-weather").hidden = true;
        if (!view.hidden) close();
        return;
      }
      fill(w);
      box.hidden = false;
    } catch (e) {
      // Keep showing the last reading; the next try may work.
    }
  }

  function aim() {
    const r = box.getBoundingClientRect();
    view.style.setProperty("--wx-x", r.left + r.width / 2 + "px");
    view.style.setProperty("--wx-y", r.top + r.height / 2 + "px");
  }

  function nudge() {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(close, IDLE_MS);
  }

  function open() {
    if (closing) { clearTimeout(closing); closing = null; }
    aim();
    view.hidden = false;
    box.setAttribute("aria-expanded", "true");
    void view.offsetWidth; // start from the circle, then grow
    view.classList.add("is-open");
    $("wx-close").focus({ preventScroll: true });
    nudge();
  }

  function close() {
    if (view.hidden) return;
    clearTimeout(idleTimer);
    aim();
    view.classList.remove("is-open");
    box.setAttribute("aria-expanded", "false");
    const done = () => { view.hidden = true; closing = null; };
    if (calm.matches) done();
    else closing = setTimeout(done, 460);
    if (document.activeElement && view.contains(document.activeElement)) box.focus({ preventScroll: true });
  }

  box.setAttribute("aria-expanded", "false");
  box.addEventListener("click", open);
  if ($("fam-weather")) $("fam-weather").addEventListener("click", open);
  $("wx-close").addEventListener("click", close);
  view.addEventListener("click", (e) => { if (!e.target.closest(".wx-card")) close(); });
  view.addEventListener("pointerdown", nudge);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  window.FCWeather = { open, close };  // for the wall's own page scripts and tests

  load();
  setInterval(load, REFRESH_MS);
})();
