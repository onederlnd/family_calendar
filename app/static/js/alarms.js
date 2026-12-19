// Alarms and quick timers. On wall pages: the ⏰ circle in the header (Off, the next alarm's time,
// a timer counting down, or "Now!"), its pop-up, and, on the wall screen itself, the full-wall
// ringing with a sound made here (Web Audio, no sound files). On the alarm form: the ▲▼ time
// buttons, the chips, and ▶ sound previews.
(() => {
  const kiosk = document.documentElement.classList.contains("kiosk");
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const POLL_MS = 5000;
  const here = () => location.pathname + location.search;

  // ---------- Sounds ----------
  // Browsers (Brave above all) keep a page silent until someone taps it, and a reload makes it
  // silent again. So: start the sound engine on a tap, wake it again on every tap, and while it's
  // locked say so ("Tap to turn on sound") instead of ringing silently.
  let ctx = null;
  function audio() {
    if (!ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      try { ctx = new AC(); } catch (e) { return null; }
      ctx.addEventListener("statechange", soundChanged);
    }
    if (ctx.state !== "running") ctx.resume().catch(() => {});
    return ctx;
  }
  const unlocked = () => !!ctx && ctx.state === "running";
  function tone(a, at, freq, len, type = "sine", vol = 0.25, to = null) {
    const o = a.createOscillator();
    const g = a.createGain();
    o.type = type;
    o.frequency.setValueAtTime(freq, at);
    if (to) o.frequency.exponentialRampToValueAtTime(to, at + len);
    g.gain.setValueAtTime(0.0001, at);
    g.gain.exponentialRampToValueAtTime(vol, at + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, at + len);
    o.connect(g).connect(a.destination);
    o.start(at);
    o.stop(at + len + 0.05);
  }
  // Each plays once and says how long it lasts (seconds); a ring plays it again and again.
  const SOUNDS = {
    rooster(a, t) { // a cheerful "cock-a-doodle-doo" made of rising and falling glides
      tone(a, t, 520, 0.16, "triangle", 0.22, 760);
      tone(a, t + 0.2, 620, 0.14, "triangle", 0.22, 880);
      tone(a, t + 0.38, 700, 0.16, "triangle", 0.22, 990);
      tone(a, t + 0.6, 990, 0.7, "triangle", 0.24, 620);
      return 2.2;
    },
    bells(a, t) { // three soft bells
      [1046.5, 1318.5, 1568].forEach((f, i) => {
        tone(a, t + i * 0.32, f, 1.1, "sine", 0.22);
        tone(a, t + i * 0.32, f * 2.01, 0.6, "sine", 0.05);
      });
      return 2.0;
    },
    tune(a, t) { // a short happy tune
      const notes = [523.3, 659.3, 784, 1046.5, 784, 880, 1046.5];
      notes.forEach((f, i) => tone(a, t + i * 0.18, f, 0.22, "square", 0.08));
      return 1.9;
    },
    pet(a, t) { // "woof woof", or something like it
      [0, 0.3].forEach((d) => {
        tone(a, t + d, 300, 0.16, "sawtooth", 0.18, 150);
        tone(a, t + d, 600, 0.08, "square", 0.05, 260);
      });
      return 1.6;
    },
  };
  let loop = null;
  let wanted = null; // the sound that should be playing ({name, once}), even while locked
  function play(name, once = false) {
    stopSound();
    wanted = { name, once };
    const a = audio();
    if (!a) return;
    const go = () => {
      if (!wanted) return;
      // Locked: don't pile up notes that would all blare at once later; try again shortly.
      if (a.state !== "running") { loop = setTimeout(go, 500); return; }
      const len = (SOUNDS[name] || SOUNDS.bells)(a, a.currentTime + 0.05);
      if (once) wanted = null;
      else loop = setTimeout(go, len * 1000 + 600);
    };
    go();
  }
  function stopSound() { clearTimeout(loop); loop = null; wanted = null; }

  // "Tap to turn on sound": on the wall (where alarms ring) until the sound is on, and big on
  // the ringing screen. Every tap or key wakes the sound.
  const note = document.getElementById("sound-note");
  function soundChanged() {
    const on = unlocked();
    if (note && kiosk) note.hidden = on;
    document.querySelectorAll("[data-sound-locked]").forEach((el) => { el.hidden = on; });
  }
  ["pointerdown", "touchend", "keydown", "click"].forEach((ev) =>
    window.addEventListener(ev, () => { audio(); setTimeout(soundChanged, 150); }, { capture: true, passive: true }));
  // Some browsers (an "Allow sound/autoplay" site setting, or the Pi's kiosk) let it start untouched.
  setTimeout(() => { audio(); setTimeout(soundChanged, 300); }, 300);

  // ---------- Talking to the calendar ----------
  async function post(url, data = {}) {
    const body = new FormData();
    Object.entries(data).forEach(([k, v]) => body.append(k, v));
    const resp = await fetch(url, { method: "POST", body, headers: { Accept: "application/json" } });
    if (resp.redirected && new URL(resp.url).pathname.startsWith("/portal/unlock")) return { locked: true };
    if (!resp.ok) throw new Error(resp.status);
    return resp.json();
  }
  // Parent-only steps on a locked wall go through the passcode and come back here.
  function unlockFor(path) {
    location.href = path + (path.includes("?") ? "&" : "?") + "next=" + encodeURIComponent(here());
  }

  // ---------- The circle ----------
  const circle = document.getElementById("alarm-circle");
  const text = document.getElementById("alarm-text");
  let state = null;
  function mmss(ms) {
    const s = Math.max(0, Math.ceil(ms / 1000));
    return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
  }
  function drawCircle() {
    if (!circle || !state) return;
    const c = state.circle;
    circle.dataset.state = c.state;
    text.textContent = c.state === "timer" ? mmss(c.ends - Date.now()) : c.text;
    if (c.state === "next" || c.state === "timer") circle.dataset.badge = "soon"; else delete circle.dataset.badge;
    const words = { off: "No alarms set", next: "Next alarm " + c.text, timer: "Timer, " + text.textContent + " left", ring: "Ringing now" };
    circle.setAttribute("aria-label", "Alarms: " + words[c.state]);
  }
  function tick() {
    drawCircle();
    document.querySelectorAll("#alarm-body [data-ends]").forEach((el) => {
      el.textContent = mmss(+el.dataset.ends - Date.now()) + " left";
    });
  }

  // ---------- Ringing ----------
  const wall = document.getElementById("ring-wall");
  let ringing = null;
  const answered = new Set(); // rings answered here: never ring them again, even if a tap's message was lost
  function showRing(r) {
    if (ringing && ringing.key === r.key) return;
    ringing = r;
    wall.innerHTML = r.html;
    wall.classList.toggle("is-calm", calm.matches);
    wall.hidden = false;
    document.body.dataset.ringing = "1";
    play(r.sound);
    soundChanged();
    const left = r.until - Date.now();
    clearTimeout(wall._auto);
    wall._auto = setTimeout(() => hideRing(), Math.max(1000, left));
  }
  function hideRing() {
    stopSound();
    clearTimeout(wall._auto);
    if (wall) { wall.hidden = true; wall.replaceChildren(); }
    delete document.body.dataset.ringing;
    ringing = null;
  }
  if (wall) {
    wall.addEventListener("click", async (e) => {
      const b = e.target.closest("[data-ring]");
      if (!b || !ringing) return;
      const r = ringing;
      answered.add(r.key);
      hideRing();
      try {
        if (b.dataset.ring === "snooze") await post(`/alarms/${r.id}/snooze`);
        else if (b.dataset.ring === "stop") await post(`/alarms/timer/${r.id}/stop`);
        else {
          const out = await post(`/alarms/${r.id}/up`);
          if (out.go) { location.href = out.go; return; }
        }
      } catch (err) { /* the server will stop it after ten minutes anyway */ }
      poll();
    });
  }

  async function poll() {
    if (!circle) return;
    try {
      const resp = await fetch("/api/alarms", { cache: "no-store" });
      if (!resp.ok) return;
      state = await resp.json();
    } catch (e) { return; }
    tick();
    const r = state.ring;
    if (r && kiosk && wall && !answered.has(r.key)) showRing(r);
    else if (ringing && (!r || r.key !== ringing.key)) hideRing();
  }

  // ---------- The pop-up ----------
  const pop = document.getElementById("alarm-pop");
  const body = document.getElementById("alarm-body");
  async function loadPanel() {
    const resp = await fetch("/alarms/panel", { cache: "no-store" });
    if (!resp.ok) throw new Error(resp.status);
    body.innerHTML = await resp.text();
    tick();
  }
  if (circle && pop) {
    circle.addEventListener("click", async () => {
      try { await loadPanel(); } catch (e) { return; }
      window.FCPop.open(pop, circle);
    });
  }
  if (body && body.hasAttribute("data-load")) loadPanel().catch(() => {});

  // The alarm form, opened as a pop-up over the page (or the passcode first).
  async function openForm(path) {
    const resp = await fetch(path + "?next=" + encodeURIComponent(here()));
    if (resp.redirected && new URL(resp.url).pathname.startsWith("/portal/unlock")) return unlockFor(path);
    if (!resp.ok || !window.FCPop || !pop) { location.href = path + "?next=" + encodeURIComponent(here()); return; }
    const page = new DOMParser().parseFromString(await resp.text(), "text/html");
    const sheet = page.querySelector(".alarm-sheet");
    document.querySelectorAll("dialog.alarm-form-pop").forEach((d) => d.remove());
    const d = document.createElement("dialog");
    d.className = "pop alarm-form-pop";
    d.dataset.popTemp = "1";
    d.setAttribute("aria-label", sheet.querySelector("h1").textContent);
    const x = sheet.querySelector(".al-close");
    x.removeAttribute("href");
    x.dataset.popClose = "";
    x.setAttribute("role", "button");
    sheet.classList.remove("pop-card");
    d.appendChild(document.adoptNode(sheet));
    document.body.appendChild(d);
    setupForm(d);
    window.FCPop.close(pop, () => window.FCPop.open(d));
  }

  document.addEventListener("click", async (e) => {
    const t = e.target;
    const add = t.closest("[data-alarm-add]");
    const edit = t.closest("[data-alarm-edit]");
    const toggle = t.closest("[data-alarm-toggle]");
    const start = t.closest("[data-timer-start]");
    const stop = t.closest("[data-timer-stop]");
    if (t.closest("[data-test-sound]")) { audio(); play("bells", true); setTimeout(soundChanged, 300); return; }
    if (add) return openForm("/portal/alarms/new");
    if (edit) return openForm(`/portal/alarms/${edit.dataset.alarmEdit}/edit`);
    try {
      if (toggle) {
        const out = await post(`/portal/alarms/${toggle.dataset.alarmToggle}/toggle`);
        if (out.locked) return unlockFor("/portal/alarms");
      } else if (start) {
        await post("/alarms/timer", { minutes: start.dataset.timerStart });
        if (pop && pop.open) window.FCPop.close(pop);
      } else if (stop) {
        await post(`/alarms/timer/${stop.dataset.timerStop}/stop`);
      } else return;
    } catch (err) { return; }
    if (body) loadPanel().catch(() => {});
    poll();
  });

  // ---------- The alarm form ----------
  function setupForm(root) {
    const form = root.querySelector("#al-form");
    if (!form || form.dataset.ready) return;
    form.dataset.ready = "1";
    const field = (n) => form.querySelector(`input[name="${n}"]`);
    root.addEventListener("click", (e) => {
      const step = e.target.closest("[data-step]");
      if (step) {
        const which = step.dataset.step;
        const by = +step.dataset.by;
        let v = +field(which).value;
        if (which === "hour") v = ((v - 1 + by + 12) % 12) + 1;
        else v = (Math.round(v / 5) * 5 + by + 60) % 60;
        field(which).value = v;
        root.querySelector("#al-" + which).textContent = which === "hour" ? v : String(v).padStart(2, "0");
      }
      const prev = e.target.closest("[data-preview]");
      if (prev) play(prev.dataset.preview, true);
    });
    const other = form.querySelector(".al-other");
    const everyone = form.querySelector("[data-everyone]");
    const people = [...form.querySelectorAll('input[name="member_ids"]')];
    function show() {
      const pick = form.querySelector('input[name="pick"]:checked');
      other.hidden = !(pick && pick.value === "other");
      const days = (form.querySelector('input[name="days"]:checked') || {}).value;
      form.querySelectorAll("[data-for-days]").forEach((el) => { el.hidden = el.dataset.forDays !== days; });
    }
    form.addEventListener("change", (e) => {
      if (e.target === everyone && everyone.checked) people.forEach((p) => { p.checked = false; });
      if (people.includes(e.target)) everyone.checked = !people.some((p) => p.checked);
      show();
      if (e.target.name === "pick" && e.target.value === "other") other.focus();
    });
    show();
  }
  setupForm(document);

  if (circle) {
    poll();
    setInterval(poll, POLL_MS);
    setInterval(tick, 1000);
  }
})();
