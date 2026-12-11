// Live clock in the household's timezone (not the device's), updated every second.
(function () {
  const el = document.querySelector(".clock");
  if (!el) return;
  const tz = el.dataset.timezone;
  const timeEl = document.getElementById("clock-time");
  const dateEl = document.getElementById("clock-date");
  const timeFmt = new Intl.DateTimeFormat(undefined, { timeZone: tz, hour: "numeric", minute: "2-digit" });
  const dateFmt = new Intl.DateTimeFormat(undefined, { timeZone: tz, weekday: "long", month: "long", day: "numeric" });
  let lastDate = dateFmt.format(new Date());

  function tick() {
    const now = new Date();
    timeEl.textContent = timeFmt.format(now);
    const date = dateFmt.format(now);
    dateEl.textContent = date;
    // After midnight, reload so the week strip moves forward a day.
    if (date !== lastDate) location.reload();
  }
  tick();
  setInterval(tick, 1000);
})();
