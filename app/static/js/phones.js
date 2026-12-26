// Parents -> App -> Phones -> Connect: count down the code, and move on when the phone does.
(function () {
  const box = document.querySelector("[data-pairing]");
  if (!box) return;
  const state = box.dataset.pairing;
  if (state !== "waiting" && state !== "found") return;

  // The page is made again by the server for each step, so there's one place that says what each looks like.
  const check = async () => {
    try {
      const res = await fetch(box.dataset.stateUrl, { headers: { Accept: "application/json" } });
      if (res.redirected || !res.ok) { location.reload(); return; }  // locked: back to the keypad
      if ((await res.json()).state !== state) location.reload();
    } catch {
      // The calendar is restarting, say. Try again next time.
    }
  };
  setInterval(check, 2000);

  const left = box.querySelector("[data-left]");
  if (!left) return;
  const ends = Date.now() + Number(box.dataset.seconds) * 1000;
  setInterval(() => {
    const s = Math.max(0, Math.round((ends - Date.now()) / 1000));
    left.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }, 1000);
})();
