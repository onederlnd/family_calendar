// Live clock and greeting in the household's timezone (not the device's), updated every second.
(function () {
  const el = document.querySelector(".clock");
  if (!el) return;
  const tz = el.dataset.timezone;
  const timeEl = document.getElementById("clock-time");
  const dateEl = document.getElementById("clock-date");
  const timeFmt = new Intl.DateTimeFormat(undefined, { timeZone: tz, hour: "numeric", minute: "2-digit" });
  const hourFmt = new Intl.DateTimeFormat("en-US", { timeZone: tz, hour: "numeric", hourCycle: "h23" });
  const greetEl = document.getElementById("greeting");
  const dateFmt = new Intl.DateTimeFormat(undefined, { timeZone: tz, weekday: "long", month: "long", day: "numeric" });
  let lastDate = dateFmt.format(new Date());
  const hmFmt = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

  // Trash night: show each pickup reminder only in its window, until someone taps "It's out".
  const banners = document.querySelectorAll(".pickup-banner");
  const doneKey = (b) => "fc-pickup-done-" + b.dataset.pickup;
  banners.forEach((b) => b.querySelector(".pickup-done").addEventListener("click", () => {
    try { localStorage.setItem(doneKey(b), "1"); } catch (e) {}
    b.hidden = true;
  }));
  function showBanners(now) {
    const hm = hmFmt.format(now);
    banners.forEach((b) => {
      let done = false;
      try { done = localStorage.getItem(doneKey(b)) === "1"; } catch (e) {}
      const from = b.dataset.showFrom, until = b.dataset.showUntil;
      b.hidden = done || (from && hm < from) || (until && hm >= until);
    });
  }

  function tick() {
    const now = new Date();
    timeEl.textContent = timeFmt.format(now);
    const date = dateFmt.format(now);
    dateEl.textContent = date;
    if (greetEl) {
      const h = parseInt(hourFmt.format(now), 10);
      greetEl.textContent = h < 4 || h >= 21 ? "Good night!" : h < 12 ? "Good morning!" : h < 17 ? "Good afternoon!" : "Good evening!";
    }
    showBanners(now);
    // After midnight, reload so the week strip moves forward a day.
    if (date !== lastDate) location.reload();
  }
  tick();
  setInterval(tick, 1000);
})();
