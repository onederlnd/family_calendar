// A big-key on-screen keyboard for touch screens with nothing plugged in (the wall).
// On by default on the wall screen (html.kiosk); the ⌨ button turns it on or off anywhere else,
// remembered in this browser. While it's on, the device's own keyboard is kept out of the way.
//
// Fail-safe: the device's keyboard is only held back (inputmode="none") once ours has shown it
// works here: its styles loaded and a first draw succeeded. If ours ever fails to appear when a
// box is tapped, it turns itself off for this page and gives the box back to the device keyboard.
// If this file never runs at all, nothing holds the device keyboard back.
(function () {
  const STORE = "fc-osk";
  const toggle = document.getElementById("osk-toggle");
  const kiosk = document.documentElement.classList.contains("kiosk");
  const saved = localStorage.getItem(STORE);
  let enabled = saved === null ? kiosk : saved === "1";
  let target = null;
  let shift = false;
  let symbols = false;

  let working = false; // set once our keyboard has proved it can draw and show
  const SELECTOR = 'input[type="text"], input[type="search"], input[type="url"], input[type="email"], input[type="tel"], ' +
    'input[type="password"]:not(#pin-input), input:not([type])'; // the passcode keypad has its own keys
  const fields = () => document.querySelectorAll(SELECTOR);
  const isField = (el) => !!(el && el.matches && el.matches(SELECTOR) && !el.disabled && !el.readOnly);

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
      ["#", "+", ":", ";", "\"", "$", "%", "*", "_", "back"],
      ["=", "~", "^", "<", ">", "[", "]", "é", "ñ", "ü"],  // Wi-Fi passwords use all sorts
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

  // Capital letter at the start of a name ("data-caps=words": after each space too), but
  // never on its own in passwords and the like (data-caps="none").
  function autoShift() {
    if (!target) return;
    if (target.dataset.caps === "none") { shift = false; return; }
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
    if (!working) return;
    try {
      // In a pop-up (a modal <dialog>, which sits above the page), the keyboard goes inside it so it shows on top.
      const home = (field.closest && field.closest("dialog[open]")) || document.body;
      if (board.parentNode !== home) home.appendChild(board);
      target = field;
      symbols = false;
      autoShift();
      draw();
      document.body.classList.add("osk-open");
      if (!board.querySelector(".osk-key") || board.getBoundingClientRect().height < 40) throw new Error("not shown");
      // Wall pages shrink to fit above the keyboard (see body.wall.osk-open in css/setup.css).
      document.documentElement.style.setProperty("--osk-h", Math.ceil(board.getBoundingClientRect().height) + "px");
    } catch (err) {
      giveUp(field);
      return;
    }
    // Keep the field in sight above the keyboard.
    setTimeout(() => field.scrollIntoView({ block: "center", behavior: "smooth" }), 50);
  }

  // Ours didn't show: hand every box back to the device keyboard, and reopen this one so it shows.
  function giveUp(field) {
    working = false;
    document.body.classList.remove("osk-open");
    target = null;
    restore();
    if (toggle) toggle.hidden = true;
    if (field) { field.blur(); field.focus(); }
  }

  // Put back whatever inputmode a box had before (decimal, numeric...), or none at all.
  function restore() {
    fields().forEach((f) => {
      if (!("oskSaved" in f.dataset)) return;
      if (f.dataset.oskSaved) f.setAttribute("inputmode", f.dataset.oskSaved);
      else f.removeAttribute("inputmode");
      delete f.dataset.oskSaved;
    });
  }

  function hold() {
    fields().forEach((f) => {
      if (!("oskSaved" in f.dataset)) f.dataset.oskSaved = f.getAttribute("inputmode") || "";
      f.setAttribute("inputmode", "none");
    });
  }

  function close() {
    document.body.classList.remove("osk-open");
    if (target) target.blur();
    target = null;
  }

  document.addEventListener("focusin", (e) => {
    if (enabled && isField(e.target)) open(e.target);
  });
  document.addEventListener("pointerdown", (e) => {
    if (target && !board.contains(e.target) && e.target !== target) close();
  });
  // Tapping a field that already has focus (the page's first box, say) opens it too.
  document.addEventListener("click", (e) => {
    if (enabled && e.target !== target && isField(e.target)) open(e.target);
  });

  // Does our keyboard work here? Its stylesheet must be in (it sits fixed at the bottom) and a
  // draw must produce keys.
  function selfTest() {
    try {
      draw();
      return getComputedStyle(board).position === "fixed" && board.querySelectorAll(".osk-key").length > 20;
    } catch (err) {
      return false;
    }
  }

  function apply() {
    // inputmode=none keeps a tablet's own keyboard from popping up on top of ours, but only
    // while ours is on and has proved it works.
    if (enabled && working) hold();
    else restore();
    if (toggle) toggle.setAttribute("aria-pressed", String(enabled && working));
    if (!enabled || !working) { close(); return; }
    const box = isField(document.activeElement) ? document.activeElement : document.querySelector("[autofocus]");
    // A box the page focuses by itself (autofocus) gets our keyboard straight away.
    if (isField(box)) {
      if (document.activeElement !== box) box.focus({ preventScroll: true });
      if (target !== box) open(box);
    }
  }

  if (toggle) {
    toggle.addEventListener("click", () => {
      enabled = !enabled;
      localStorage.setItem(STORE, enabled ? "1" : "0");
      apply();
    });
  }
  working = selfTest();
  if (!working && toggle) toggle.hidden = true;
  apply();
  // Autofocus can land after this script runs; catch it once the page has settled.
  if (document.readyState !== "complete") window.addEventListener("load", () => enabled && working && apply(), { once: true });
})();
