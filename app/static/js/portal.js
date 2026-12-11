// Parent portal behavior: on-screen keypad, idle auto-lock, and remove confirmations.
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
})();
