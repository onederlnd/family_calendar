// First-run passcode: tap it on the big keypad, then tap it again to be sure.
// Without this script the page still works: two ordinary passcode boxes and a Create button.
(function () {
  const form = document.getElementById("passcode-form");
  if (!form) return;
  const first = document.getElementById("pin-1");
  const second = document.getElementById("pin-2");
  const keys = document.getElementById("setup-keys");
  const title = document.getElementById("pin-title");
  const lede = document.getElementById("pin-lede");
  const message = document.getElementById("pin-message");
  const original = { title: title.textContent, lede: lede.textContent };
  let current = first;

  form.classList.add("pin-steps");
  keys.hidden = false;
  // On the wall the keypad is the keyboard: keep a tablet's own one from popping up.
  if (document.documentElement.classList.contains("kiosk")) [first, second].forEach((f) => f.setAttribute("inputmode", "none"));
  first.value = second.value = "";

  function stage(which) {
    current = which;
    form.classList.toggle("again", which === second);
    if (which === second) {
      title.textContent = "Type it again";
      lede.textContent = "Just to be sure.";
    } else {
      title.textContent = original.title;
      lede.textContent = original.lede;
    }
  }

  function go() {
    if (current === first) {
      if (!/^\d{4,8}$/.test(first.value)) {
        message.textContent = "Use 4 to 8 numbers.";
        return;
      }
      message.textContent = "";
      stage(second);
      return;
    }
    if (second.value !== first.value) {
      message.textContent = "Those didn't match. Let's start again.";
      first.value = second.value = "";
      stage(first);
      return;
    }
    form.submit();
  }

  keys.addEventListener("click", (e) => {
    const k = e.target.closest("[data-pin]")?.dataset.pin;
    if (!k) return;
    if (k === "go") return go();
    if (k === "back") current.value = current.value.slice(0, -1);
    else if (current.value.length < 8) current.value += k;
    if (k !== "back") message.textContent = message.textContent.startsWith("Those") ? message.textContent : "";
  });

  // A real keyboard works too: digits, Backspace, Enter.
  [first, second].forEach((f) => f.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); go(); }
  }));
  form.addEventListener("submit", (e) => {
    if (current === first || second.value !== first.value) { e.preventDefault(); go(); }
  });
})();
