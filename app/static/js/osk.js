// A big-key on-screen keyboard for touch screens with nothing plugged in (the wall).
// On by default on the wall screen (html.kiosk); the ⌨ button turns it on or off anywhere else,
// remembered in this browser. While it's on, the device's own keyboard is kept out of the way.
(function () {
  const STORE = "fc-osk";
  const toggle = document.getElementById("osk-toggle");
  const kiosk = document.documentElement.classList.contains("kiosk");
  const saved = localStorage.getItem(STORE);
  let enabled = saved === null ? kiosk : saved === "1";
  let target = null;
  let shift = false;
  let symbols = false;

  const fields = () => document.querySelectorAll('input[type="text"], input[type="search"], input:not([type])');

  const ROWS = {
    letters: [
      ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p"],
      ["a", "s", "d", "f", "g", "h", "j", "k", "l"],
      ["shift", "z", "x", "c", "v", "b", "n", "m", "back"],
      ["symbols", "space", "'", "-", "enter"],
    ],
    symbols: [
      ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
      ["&", ".", ",", "!", "?", "(", ")", "/", "@"],
      ["#", "+", ":", ";", "\"", "é", "ñ", "ü", "back"],
      ["letters", "space", "'", "-", "enter"],
    ],
  };
  const LABELS = { shift: "⇧", back: "⌫", space: "space", enter: "Done", symbols: "123", letters: "ABC" };

  const board = document.createElement("div");
  board.className = "osk";
  board.setAttribute("aria-hidden", "true"); // the page's own fields stay usable with a real keyboard
  document.body.appendChild(board);

  function draw() {
    board.innerHTML = "";
    const enter = target && target.dataset.oskEnter === "submit" ? "Go" : "Done";
    for (const row of ROWS[symbols ? "symbols" : "letters"]) {
      const line = document.createElement("div");
      line.className = "osk-row";
      for (const k of row) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "osk-key osk-" + (k.length === 1 ? "char" : k);
        b.dataset.k = k;
        let label = LABELS[k] || (shift ? k.toUpperCase() : k);
        if (k === "enter") label = enter;
        b.textContent = label;
        if (k === "shift" && shift) b.classList.add("on");
        line.appendChild(b);
      }
      board.appendChild(line);
    }
  }

  // Capital letter at the start of a name ("data-caps=words": after each space too).
  function autoShift() {
    if (!target) return;
    const before = target.value.slice(0, target.selectionStart ?? target.value.length);
    shift = before === "" || (target.dataset.caps === "words" && /[\s-]$/.test(before));
  }

  function type(text) {
    const start = target.selectionStart ?? target.value.length;
    const end = target.selectionEnd ?? start;
    const max = target.maxLength > 0 ? target.maxLength : Infinity;
    if (text && target.value.length - (end - start) + text.length > max) return;
    target.setRangeText(text, start, end, "end");
    target.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function press(k) {
    if (!target) return;
    if (k === "shift") { shift = !shift; draw(); return; }
    if (k === "symbols" || k === "letters") { symbols = k === "symbols"; draw(); return; }
    if (k === "enter") {
      const submit = target.dataset.oskEnter === "submit" && target.form;
      close();
      if (submit) target.form.requestSubmit();
      return;
    }
    if (k === "back") {
      const s = target.selectionStart ?? target.value.length;
      const e = target.selectionEnd ?? s;
      if (s === e && s > 0) target.setSelectionRange(s - 1, e);
      type("");
    } else {
      type(k === "space" ? " " : shift ? k.toUpperCase() : k);
    }
    const wasShift = shift;
    autoShift();
    if (wasShift !== shift || k.length === 1) draw();
  }

  // pointerdown, not click: the field keeps focus (and its caret) while keys are tapped.
  board.addEventListener("pointerdown", (e) => {
    const key = e.target.closest(".osk-key");
    e.preventDefault();
    e.stopPropagation(); // the key is redrawn below, so the page mustn't take it for a tap outside
    if (key) press(key.dataset.k);
  });

  function open(field) {
    target = field;
    symbols = false;
    autoShift();
    draw();
    document.body.classList.add("osk-open");
    // Keep the field in sight above the keyboard.
    setTimeout(() => field.scrollIntoView({ block: "center", behavior: "smooth" }), 50);
  }

  function close() {
    document.body.classList.remove("osk-open");
    if (target) target.blur();
    target = null;
  }

  document.addEventListener("focusin", (e) => {
    if (enabled && e.target.matches && [...fields()].includes(e.target)) open(e.target);
  });
  document.addEventListener("pointerdown", (e) => {
    if (target && !board.contains(e.target) && e.target !== target) close();
  });
  // Tapping a field that already has focus (the page's first box, say) opens it too.
  document.addEventListener("click", (e) => {
    if (enabled && e.target !== target && [...fields()].includes(e.target)) open(e.target);
  });

  function apply() {
    // inputmode=none keeps a tablet's own keyboard from popping up on top of ours.
    fields().forEach((f) => {
      if (enabled) f.setAttribute("inputmode", "none");
      else f.removeAttribute("inputmode");
    });
    if (toggle) toggle.setAttribute("aria-pressed", String(enabled));
    if (!enabled) close();
    else if (document.activeElement && [...fields()].includes(document.activeElement)) open(document.activeElement);
  }

  if (toggle) {
    toggle.addEventListener("click", () => {
      enabled = !enabled;
      localStorage.setItem(STORE, enabled ? "1" : "0");
      apply();
    });
  }
  apply();
})();
