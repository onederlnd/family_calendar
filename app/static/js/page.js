// Shared page behavior: on-screen keypad, idle timeout, confirmations, all-day and chore-schedule toggles.
(function () {
  // --- Keypad: buttons type into the passcode field (phones can also type directly).
  const pin = document.getElementById("pin-input");
  document.querySelectorAll(".key[data-key]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.key;
      if (k === "back") pin.value = pin.value.slice(0, -1);
      else if (pin.value.length < 8) pin.value += k;
    });
  });

  // --- Idle: after N seconds without a touch or key, lock (portal) or go home (keypad).
  const body = document.body;
  const seconds = parseInt(body.dataset.idleSeconds || "0", 10);
  if (seconds > 0) {
    let timer;
    const onIdle = () => {
      const form = body.dataset.idleForm && document.getElementById(body.dataset.idleForm);
      if (form) form.submit();
      else if (body.dataset.idleHref) location.href = body.dataset.idleHref;
    };
    const reset = () => {
      clearTimeout(timer);
      timer = setTimeout(onIdle, seconds * 1000);
    };
    ["pointerdown", "keydown", "input", "scroll"].forEach((ev) =>
      window.addEventListener(ev, reset, { passive: true })
    );
    reset();
  }

  // --- Confirm before destructive actions.
  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (e) => {
      if (!confirm(form.dataset.confirm)) e.preventDefault();
    });
  });

  document.querySelectorAll("button[data-confirm-button]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      if (!confirm(btn.dataset.confirmButton)) e.preventDefault();
    });
  });

  // --- Chore form: show the day picker or date only for the matching schedule.
  const schedule = document.querySelector("[data-schedule]");
  if (schedule) {
    const syncSchedule = () => {
      const chosen = schedule.querySelector("input:checked")?.value;
      document.querySelectorAll(".schedule-part").forEach((el) => { el.hidden = el.dataset.for !== chosen; });
    };
    schedule.addEventListener("change", syncSchedule);
    syncSchedule();
  }

  // --- New event: "Save to" follows who's ticked. One person: their own Google calendar if
  // they have one. Nobody or several: the family calendar. Stops once someone picks by hand.
  const saveTo = document.querySelector("select[data-auto-calendar]");
  if (saveTo) {
    let pickedByHand = false;
    saveTo.addEventListener("change", () => (pickedByHand = true));
    const options = [...saveTo.options];
    document.querySelectorAll('input[name="member_ids"]').forEach((box) =>
      box.addEventListener("change", () => {
        if (pickedByHand) return;
        const ticked = [...document.querySelectorAll('input[name="member_ids"]:checked')].map((b) => b.value);
        const own = ticked.length === 1 && options.find((o) => o.dataset.owner === ticked[0]);
        const family = options.find((o) => "family" in o.dataset);
        const choice = own || family;
        if (choice) saveTo.value = choice.value;
      })
    );
  }

  // --- Routine step form: the picture follows the step's name ("Brush teeth" picks the
  // toothbrush) until a parent taps one by hand. Same rule as suggest_icon in app/routines.py.
  const iconPicker = document.querySelector("[data-icon-picker]");
  if (iconPicker) {
    const auto = iconPicker.querySelector('input[name="icon_auto"]');
    const title = iconPicker.closest("form").querySelector('input[name="title"]');
    const radios = [...iconPicker.querySelectorAll('input[name="icon"]')];
    const escape = (w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const suggest = (text) => {
      text = text.toLowerCase();
      let best = radios.find((r) => r.value === ""), bestLen = 0;
      radios.forEach((r) => (r.dataset.words || "").split("|").forEach((w) => {
        if (w && w.length > bestLen && new RegExp("\\b" + escape(w) + "\\b").test(text)) { best = r; bestLen = w.length; }
      }));
      return best;
    };
    radios.forEach((r) => r.addEventListener("change", () => (auto.value = "0")));
    title.addEventListener("input", () => {
      if (auto.value === "1") suggest(title.value).checked = true;
    });
    if (auto.value === "1" && title.value) suggest(title.value).checked = true;
  }

  // --- Event form: hide the time fields for all-day events.
  const allDay = document.getElementById("all-day");
  if (allDay) {
    const sync = () => document.querySelectorAll(".time-input").forEach((el) => {
      el.hidden = allDay.checked;
    });
    allDay.addEventListener("change", sync);
    sync();
  }
})();
