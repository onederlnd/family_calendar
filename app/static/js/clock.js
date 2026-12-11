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

  function tick() {
    const now = new Date();
    timeEl.textContent = timeFmt.format(now);
    const date = dateFmt.format(now);
    dateEl.textContent = date;
    if (greetEl) {
      const h = parseInt(hourFmt.format(now), 10);
      greetEl.textContent = h < 4 || h >= 21 ? "Good night!" : h < 12 ? "Good morning!" : h < 17 ? "Good afternoon!" : "Good evening!";
    }
    // After midnight, reload so the week strip moves forward a day.
    if (date !== lastDate) location.reload();
  }
  tick();
  setInterval(tick, 1000);
})();
