// Keep the wall up to date: when anything changes (an event added from a phone, say),
// reload the page. Waits until nobody has touched the screen for a few seconds, and never
// throws away something half-typed.
//
// When the calendar can't be reached, the wall keeps showing the last page (the service worker
// keeps a copy), dims it a little and says so by the date: "Offline · Showing 9:42 AM", adding
// "Check the Wi-Fi" after 10 minutes. Taps that would need the calendar show a short note
// instead. When it answers again, the note fades and the page reloads.
(function () {
  const POLL_MS = 20000;
  const OFFLINE_POLL_MS = 10000;
  const QUIET_MS = 8000;
  const WIFI_AFTER_MS = 10 * 60 * 1000;
  const TOAST_MS = 5000;
  const current = document.body.dataset.version;
  const header = document.querySelector(".wall-header[data-rendered]");
  const rendered = header ? new Date(Number(header.dataset.rendered)) : new Date();
  const tz = (document.querySelector("[data-timezone]") || {}).dataset?.timezone;
  let lastTouch = 0;
  ["pointerdown", "keydown"].forEach((ev) =>
    window.addEventListener(ev, () => (lastTouch = Date.now()), { passive: true })
  );

  // By the date on the wall; a banner at the top on other pages.
  let pill = document.getElementById("offline-pill");
  if (!pill) {
    pill = document.createElement("div");
    pill.className = "offline-banner";
    pill.setAttribute("role", "status");
    pill.hidden = true;
    document.body.appendChild(pill);
  }

  const toast = document.createElement("div");
  toast.className = "offline-toast";
  toast.setAttribute("role", "alert");
  toast.textContent = "Can't reach the calendar. Trying again… Checking off is paused.";
  toast.hidden = true;
  document.body.appendChild(toast);
  let toastTimer = 0;
  function showToast() {
    toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (toast.hidden = true), TOAST_MS);
  }

  function clockTime(d) {
    try {
      return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", timeZone: tz || undefined });
    } catch (e) {
      return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    }
  }

  let failures = 0;
  let offlineSince = 0;
  let timer = 0;
  function isOffline() { return document.body.classList.contains("is-offline"); }

  function showOffline() {
    if (!offlineSince) offlineSince = Date.now();
    document.body.classList.add("is-offline");
    const long = Date.now() - offlineSince >= WIFI_AFTER_MS;
    pill.innerHTML = "";
    const dot = document.createElement("span");
    dot.className = "offline-dot";
    dot.setAttribute("aria-hidden", "true");
    pill.append(dot, `Offline · Showing ${clockTime(rendered)}${long ? " · Check the Wi-Fi" : ""}`);
    pill.hidden = false;
  }

  function offline(firstLook) {
    failures += 1;
    // A page that loaded from this device's copy is offline right away; a live page after two
    // missed checks (a server restart is only a few seconds).
    if (firstLook || failures >= 2) showOffline();
  }

  function typing() {
    return [...document.querySelectorAll("input[type=text], textarea")].some((el) => el.value.trim());
  }

  function backOnline() {
    pill.classList.add("is-fading");
    toast.hidden = true;
    setTimeout(() => location.reload(), 400);
  }

  async function check(firstLook) {
    try {
      const resp = await fetch("/api/version", { cache: "no-store" });
      if (!resp.ok) return offline(firstLook);
      const { version } = await resp.json();
      if (isOffline() || failures >= 2) {
        if (!typing()) return backOnline(); // back after an outage or update: load fresh
      }
      failures = 0;
      offlineSince = 0;
      pill.hidden = true;
      document.body.classList.remove("is-offline");
      if (document.body.dataset.ringing) return; // an alarm is ringing: reload after it's answered
      if (String(version) !== current && Date.now() - lastTouch > QUIET_MS && !typing()) location.reload();
    } catch (e) {
      offline(firstLook); // server restarting or network blip: try again soon
    }
  }

  function loop() {
    timer = setTimeout(async () => {
      await check(false);
      loop();
    }, isOffline() ? OFFLINE_POLL_MS : POLL_MS);
  }

  // While offline, taps that need the calendar (links to other pages, check-offs, saves) are
  // paused with a note, instead of landing on an error. Pop-ups like the weather still open.
  document.addEventListener("click", (e) => {
    if (!isOffline()) return;
    const a = e.target.closest("a[href]");
    const submit = e.target.closest("button:not([type=button]), input[type=submit], [data-needs-server]");
    const inForm = submit && submit.closest("form");
    const leaves = a && !a.getAttribute("href").startsWith("#");
    if (leaves || (submit && (inForm || submit.matches("[data-needs-server]")))) {
      e.preventDefault();
      e.stopPropagation();
      showToast();
    }
  }, true);
  document.addEventListener("submit", (e) => {
    if (!isOffline()) return;
    e.preventDefault();
    e.stopPropagation();
    showToast();
  }, true);

  // Look once right away: a page that came from this device's copy should say so at once.
  check(true).then(loop);
  window.addEventListener("online", () => check(false));
})();
