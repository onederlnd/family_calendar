// Stars: when a kid taps a chore or routine step that earns stars, show a "+2⭐" burst with
// confetti where they tapped (and a soft chime, except during night hours), then send the tap.
// Without this script the forms still work; there's just no celebration.
(function () {
  let settings = null;
  fetch("/api/screen", { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : null))
    .then((s) => (settings = s))
    .catch(() => {});

  const quietNow = () => {
    if (!settings || !settings.star_sound) return true;
    const n = settings.night;
    if (!n || !n.enabled) return false;
    const parts = new Intl.DateTimeFormat("en-US", { timeZone: settings.timezone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
      .formatToParts(new Date());
    const get = (t) => parseInt(parts.find((p) => p.type === t).value, 10);
    const now = get("hour") * 60 + get("minute");
    const mins = (hhmm) => parseInt(hhmm.slice(0, 2), 10) * 60 + parseInt(hhmm.slice(3, 5), 10);
    const start = mins(n.start), end = mins(n.end);
    return start < end ? now >= start && now < end : now >= start || now < end;
  };

  let audio = null;
  function chime() {
    if (quietNow()) return;
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      const t0 = audio.currentTime;
      [1046.5, 1318.5, 1568].forEach((freq, i) => {
        const osc = audio.createOscillator();
        const gain = audio.createGain();
        osc.type = "sine";
        osc.frequency.value = freq;
        const t = t0 + i * 0.09;
        gain.gain.setValueAtTime(0.0001, t);
        gain.gain.exponentialRampToValueAtTime(0.12, t + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.35);
        osc.connect(gain).connect(audio.destination);
        osc.start(t);
        osc.stop(t + 0.4);
      });
    } catch (e) {
      // No sound is fine.
    }
  }

  const COLORS = ["#d4537e", "#378add", "#639922", "#ef9f27", "#7f77dd", "#d85a30"];
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function burst(x, y, stars) {
    const box = document.createElement("div");
    box.className = "star-burst";
    box.style.left = x + "px";
    box.style.top = y + "px";
    box.setAttribute("aria-hidden", "true");
    const label = document.createElement("span");
    label.className = "star-burst-label";
    label.textContent = "+" + stars + "⭐";
    box.appendChild(label);
    if (!still) {
      for (let i = 0; i < 14; i++) {
        const bit = document.createElement("i");
        const angle = (Math.PI * 2 * i) / 14 + Math.random() * 0.4;
        const dist = 50 + Math.random() * 40;
        bit.style.setProperty("--dx", Math.cos(angle) * dist + "px");
        bit.style.setProperty("--dy", Math.sin(angle) * dist + "px");
        bit.style.background = COLORS[i % COLORS.length];
        box.appendChild(bit);
      }
    }
    document.body.appendChild(box);
    setTimeout(() => box.remove(), 1200);
  }

  document.addEventListener("submit", (e) => {
    const form = e.target;
    if (!(form instanceof HTMLFormElement) || !form.dataset.stars) return;
    if (form.dataset.celebrate === "go") return; // the real submit, after the burst
    e.preventDefault();
    if (form.dataset.celebrate === "wait") return; // a second tap during the burst
    form.dataset.celebrate = "wait";
    const button = e.submitter || form.querySelector("button");
    const rect = (button || form).getBoundingClientRect();
    burst(rect.left + rect.width / 2, rect.top + rect.height / 2, form.dataset.stars);
    chime();
    setTimeout(() => {
      form.dataset.celebrate = "go";
      if (form.requestSubmit) form.requestSubmit(button || undefined);
      else form.submit();
    }, 750);
  }, true);
})();
