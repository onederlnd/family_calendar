// The pet room: play with the pet (your finger is your hand), drag things around the room
// (saved when you let go), and switch between Shop, My room and Dress up without reloading.
// Without this file the page still works: tabs are links, buying and using are forms.
(function () {
  const home = document.getElementById("pet-home");
  if (!home) return;
  const room = document.getElementById("pet-room");
  const pet = document.getElementById("room-pet");
  const say = document.getElementById("pet-say");
  const hand = document.getElementById("room-hand");
  const mood = document.getElementById("pet-mood");
  const ball = document.getElementById("fx-ball");
  const treat = document.getElementById("fx-treat");
  const memberId = home.dataset.member;
  const name = home.dataset.name;
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const MOODS = ["😐 okay", "🙂 content", "😊 happy", "🤩 so happy", "💖 overjoyed"];
  let happy = 2;
  let busyUntil = 0;
  let at = { x: 50, y: 84 };

  document.getElementById("pet-actions").hidden = false;
  document.getElementById("room-hint").hidden = false;

  // ---------- Tabs and the "Yours!" note ----------
  const tabs = document.querySelectorAll(".pet-tabs a");
  tabs.forEach((a) =>
    a.addEventListener("click", (e) => {
      e.preventDefault();
      tabs.forEach((t) => t.setAttribute("aria-current", t === a ? "page" : "false"));
      document.querySelectorAll(".pet-panel-box").forEach((p) => (p.hidden = p.dataset.panel !== a.dataset.tab));
      history.replaceState(null, "", "?tab=" + a.dataset.tab);
    })
  );
  // A gift was just opened: tap to put the surprise away; a reload shouldn't open it again.
  const reveal = document.getElementById("gift-reveal");
  if (reveal) {
    reveal.addEventListener("click", () => reveal.remove());
    setTimeout(() => reveal.remove(), 7000);
    history.replaceState(null, "", "?tab=" + (new URLSearchParams(location.search).get("tab") || "room"));
  }
  const toast = document.getElementById("pet-toast");
  if (toast.classList.contains("show")) {
    const wallet = document.getElementById("wallet");
    if (wallet && /got=/.test(location.search)) { wallet.classList.add("bump"); setTimeout(() => wallet.classList.remove("bump"), 300); }
    setTimeout(() => toast.classList.remove("show"), 1800);
    const tab = new URLSearchParams(location.search).get("tab") || "shop";
    history.replaceState(null, "", "?tab=" + tab); // a reload shouldn't say it again
  }

  // ---------- The pet ----------
  // Each kind of pet plays its own way. A fish lives in its tank: its spots are inside the tank.
  const kind = home.dataset.kind;
  const space = document.getElementById("pet-space") || room;
  const fish = kind === "fish";
  const AREA = fish ? { x0: 16, x1: 84, y0: 34, y1: 92 } : { x0: 12, x1: 88, y0: 72, y1: 96 };
  const FRONT = fish ? { x: 50, y: 90 } : { x: 50, y: 95 };
  const NOISE = { puppy: ["🐾", "🦋", "😛"], kitten: ["😺", "🦋", "prr"], bunny: ["👃", "🌼", "🐾"],
                  fish: ["🫧", "blub", "🫧🫧"], dragon: ["✨", "🔥", "🦋"] }[kind] || ["🐾"];
  pet.classList.add("in-room");
  if (fish) at = { x: 50, y: 70 };

  const busy = (ms) => (busyUntil = Date.now() + ms);
  const later = (ms, fn) => setTimeout(fn, ms);
  function speak(text, ms = 1800) {
    say.textContent = text;
    say.classList.add("show");
    clearTimeout(speak.t);
    speak.t = setTimeout(() => say.classList.remove("show"), ms);
  }
  function cheer(n = 1) {
    happy = Math.max(0, Math.min(4, happy + n));
    mood.textContent = name + " is " + MOODS[happy];
    if (kind === "bunny" && n > 0 && happy >= 3 && !still) later(500, () => flash("binky", 700)); // a happy bunny jumps and twists
  }
  function flash(cls, ms = 1400) {
    pet.classList.add(cls);
    setTimeout(() => pet.classList.remove(cls), ms);
  }
  function wake() { pet.classList.remove("sleep"); }
  function moveTo(x, y, up) {
    x = Math.max(AREA.x0, Math.min(AREA.x1, x));
    y = Math.max(up ? 40 : AREA.y0, Math.min(AREA.y1, y));
    if (Math.abs(x - at.x) > 1) pet.classList.toggle("flip", x > at.x); // the drawings face left
    pet.classList.remove("front");
    const ms = still ? 0 : kind === "kitten" ? 1300 : 1000;
    pet.style.transitionDuration = ms + "ms";
    if (!still) { pet.classList.add("walk"); clearTimeout(moveTo.t); moveTo.t = setTimeout(() => pet.classList.remove("walk"), ms); }
    pet.style.left = x + "%";
    pet.style.top = y + "%";
    at = { x, y };
    return ms;
  }
  function comeHere() {
    const ms = moveTo(FRONT.x, FRONT.y);
    setTimeout(() => { pet.classList.add("front"); pet.classList.remove("flip"); }, ms);
    return ms;
  }
  function hearts(n = 4, pic = "💛", x = at.x, y = at.y - (fish ? 30 : 22)) {
    for (let i = 0; i < n; i++) {
      setTimeout(() => {
        const h = document.createElement("span");
        h.className = "room-heart";
        h.textContent = pic;
        h.style.left = x - 4 + Math.random() * 8 + "%";
        h.style.top = y + "%";
        space.appendChild(h);
        setTimeout(() => h.remove(), 1300);
      }, i * 160);
    }
  }
  function showHand(x, y, rub, ms = 1200) {
    hand.style.left = x + "%";
    hand.style.top = y + "%";
    hand.classList.add("show");
    hand.classList.toggle("rub", !!rub && !still);
    clearTimeout(showHand.t);
    showHand.t = setTimeout(() => hand.classList.remove("show", "rub"), ms);
  }
  // Something flying in to a spot: from the bottom edge (where you are), or dropped in from the top.
  function toss(el, x, y, fromTop) {
    el.style.transition = "none";
    el.style.left = (fromTop ? x : FRONT.x) + "%";
    el.style.top = fromTop ? "-4%" : "106%";
    void el.offsetWidth;
    el.style.transition = "";
    el.classList.add("show");
    setTimeout(() => { el.style.left = x + "%"; el.style.top = y + "%"; }, 40);
  }
  const rand = (a, b) => a + Math.random() * (b - a);
  const bedSpot = () => {
    const bed = room.querySelector('.room-thing[data-item="bed"]');
    return bed && { x: parseFloat(bed.style.left) + 4, y: parseFloat(bed.style.top) + 8 };
  };

  // Fetch / Yarn / Play / Toy / Catch: the toy comes in and the pet goes after it.
  function fetchBack(x, y, up) {
    const ms = comeHere();
    ball.style.left = FRONT.x + "%"; ball.style.top = FRONT.y - 6 + "%";
    later(ms, () => { flash("hop", 1000); hearts(3, "⭐"); speak("Again!"); cheer(); });
    later(ms + 1500, () => ball.classList.remove("show"));
  }
  const FETCH = {
    puppy() {
      const x = rand(15, 85), y = rand(76, 90);
      toss(ball, x, y - 4);
      later(300, () => { flash("wag", 2600); speak("❗"); moveTo(x, y); });
      later(still ? 400 : 1350, () => { speak("🎾"); fetchBack(); });
    },
    kitten() { // chases the yarn and bats it about, and doesn't bring it back
      let x = rand(20, 80), y = rand(78, 90);
      toss(ball, x, y - 4);
      later(300, () => { flash("pounce", 700); speak("❗"); moveTo(x, y); });
      [1500, 2900].forEach((t, i) => later(still ? 400 * (i + 1) : t, () => {
        x = Math.max(15, Math.min(85, x + (Math.random() < 0.5 ? -1 : 1) * rand(15, 30)));
        flash("pounce", 700); speak(i ? "😼" : "🐾");
        ball.style.left = x + "%";
        later(250, () => moveTo(x, y));
      }));
      later(still ? 1200 : 4300, () => { speak("😸 mine!"); hearts(2, "🧶"); cheer(); ball.classList.remove("show"); });
    },
    bunny() { // a balloon to nudge
      const x = rand(20, 80), y = rand(78, 90);
      toss(ball, x, y - 10);
      later(300, () => { speak("❗"); moveTo(x, y); });
      later(still ? 400 : 1400, () => { flash("hop", 1000); ball.style.top = y - 30 + "%"; speak("boing!"); });
      later(still ? 800 : 2600, () => { ball.classList.remove("show"); hearts(3, "⭐"); cheer(); });
    },
    fish() { // a little floating toy at the top of the water
      const x = rand(25, 75);
      toss(ball, x, 30, true);
      later(300, () => { speak("❗"); moveTo(x, 46); });
      later(still ? 400 : 1400, () => { flash("wiggle", 900); ball.style.left = x + (x < 50 ? 12 : -12) + "%"; speak("🫧"); });
      later(still ? 800 : 2400, () => { moveTo(x + (x < 50 ? 12 : -12), 48); });
      later(still ? 1200 : 3600, () => { ball.classList.remove("show"); hearts(3, "🫧"); speak("blub!"); cheer(); });
    },
    dragon() { // catches it in the air
      const x = rand(25, 75);
      toss(ball, x, 48);
      later(200, () => { pet.classList.add("fly"); speak("❗"); moveTo(x, 70, true); });
      later(still ? 400 : 1200, () => { ball.style.left = x + "%"; ball.style.top = "52%"; flash("hop", 600); speak("Got it!"); });
      later(still ? 800 : 2000, () => { pet.classList.remove("fly"); fetchBack(); });
    },
  };

  // Treat / Carrot / Flakes / Pepper.
  function eat(say = "😋 nom nom", pic) {
    treat.classList.remove("show"); speak(say); flash("wag", 1600); hearts(3, pic || treat.textContent); cheer();
  }
  const TREAT = {
    puppy() {
      later(comeHere(), () => {
        pet.classList.add("sit"); speak("🐶 sit!");
        showHand(FRONT.x + 6, 98, false, 1000);
        toss(treat, FRONT.x, FRONT.y - 14);
        later(900, () => { pet.classList.remove("sit"); eat(); });
      });
    },
    kitten() {
      later(comeHere(), () => {
        showHand(FRONT.x + 6, 98, false, 1000);
        toss(treat, FRONT.x, FRONT.y - 14);
        later(800, () => eat("😻 mrrp!"));
      });
    },
    bunny() {
      later(comeHere(), () => {
        showHand(FRONT.x + 6, 98, false, 1000);
        toss(treat, FRONT.x, FRONT.y - 14);
        later(800, () => { treat.classList.remove("show"); speak("🥕 crunch crunch"); flash("chew", 1400); later(1400, () => eat("😋")); });
      });
    },
    fish() { // flakes sprinkled on top; the fish swims up to eat them
      const x = rand(30, 70);
      for (let i = 0; i < 4; i++) later(i * 120, () => hearts(1, "✨", x - 6 + i * 4, 30));
      later(300, () => { speak("❗"); moveTo(x, 44); });
      later(still ? 400 : 1300, () => { flash("wiggle", 900); speak("😋 nom"); hearts(3, "🫧"); cheer(); });
    },
    dragon() { // eats a pepper, then puffs a little smoke and sparkles
      later(comeHere(), () => {
        showHand(FRONT.x + 6, 98, false, 1000);
        toss(treat, FRONT.x, FRONT.y - 14);
        later(800, () => { treat.classList.remove("show"); speak("😮 hot!"); flash("wiggle", 800); });
        later(1600, () => { flash("puff", 1200); hearts(3, "💨", at.x - 14, at.y - 30); hearts(4, "✨", at.x - 10, at.y - 34); cheer(); });
      });
    },
  };

  // Nap / Flop / Rest / Curl up.
  function napOn(spot, sleepy) {
    const ms = spot ? moveTo(spot.x, spot.y) : 0;
    later(ms, () => { pet.classList.add("sleep"); speak(sleepy, 3000); });
  }
  const NAP = {
    puppy: () => napOn(bedSpot(), bedSpot() ? "💤" : "💤 a bed would be comfier!"),
    kitten: () => napOn(bedSpot() || { x: 78, y: 80 }, bedSpot() ? "💤" : "☀️ a sunny spot… 💤"),
    bunny: () => napOn(bedSpot(), "💤 flop!"),
    fish: () => napOn({ x: at.x, y: 92 }, "💤 shh…"),
    dragon: () => napOn(bedSpot(), "💤 curled up"),
  };

  const COME = { puppy: "🐾🐾", kitten: "😺", bunny: "🐇💨", fish: "🫧🫧", dragon: "🐉✨" };
  const pick = (table) => table[kind] || table.puppy;
  const play = {
    fetch() { busy(5000); wake(); pick(FETCH)(); },
    treat() { busy(4000); wake(); pick(TREAT)(); },
    come() {
      busy(3000); wake(); speak(pick(COME));
      if (kind === "dragon" && !still) { pet.classList.add("fly"); later(900, () => pet.classList.remove("fly")); }
      later(comeHere(), () => flash("wag", 1500));
    },
    nap() { busy(9000); pick(NAP)(); },
  };

  const TOYS = { ball: play.fetch, bed: play.nap, teddy: "🧸🤗", tv: "📺👀", piano: "🎵", guitar: "🎸🎵",
                 duck: "🦆 squeak!", tent: "🏕️", castle: "🏰👑", rocket: "🚀✨", books: "📖", plant: "🌱👃" };
  function useThing(el) {
    if (fish) { busy(2000); speak("🫧 " + (TOYS[el.dataset.item] && typeof TOYS[el.dataset.item] === "string" ? TOYS[el.dataset.item] : "👀")); flash("wiggle", 900); return; }
    const what = TOYS[el.dataset.item];
    if (typeof what === "function") return what();
    busy(3000); wake();
    const ms = moveTo(parseFloat(el.style.left) + 6, Math.max(parseFloat(el.style.top) + 10, 74));
    setTimeout(() => { speak(what || "😊"); flash("wag"); cheer(); }, ms);
  }

  document.getElementById("pet-actions").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (b) play[b.dataset.act]();
  });

  // Rub the pet with your finger (a fish: rub the glass, and bubbles come up).
  let rubbing = null;
  const RUB = { kitten: () => hearts(2, "prr"), fish: () => hearts(2, "🫧") };
  const rubTarget = fish ? space : pet;
  rubTarget.addEventListener("pointerdown", (e) => {
    e.stopPropagation();
    rubTarget.setPointerCapture(e.pointerId);
    rubbing = { n: 0, lx: e.clientX, sx: e.clientX, sy: e.clientY };
    busy(4000); wake();
    speak(fish ? "🫧" : kind === "kitten" ? "prrr…" : "🥰");
    flash("wiggle", 1000);
    (RUB[kind] || (() => hearts(3)))();
    cheer();
    rubAt(e);
  });
  function rubAt(e) {
    const r = room.getBoundingClientRect();
    showHand(((e.clientX - r.left) / r.width) * 100, ((e.clientY - r.top) / r.height) * 100, true, 800);
  }
  rubTarget.addEventListener("pointermove", (e) => {
    if (!rubbing) return;
    rubAt(e);
    busy(3000);
    if (Math.abs(e.clientX - rubbing.lx) > 25) {
      rubbing.lx = e.clientX;
      if (++rubbing.n % 3 === 0) { (RUB[kind] || (() => hearts(1)))(); flash("wag", 900); if (rubbing.n % 9 === 0) cheer(); }
    }
  });
  ["pointerup", "pointercancel"].forEach((ev) => rubTarget.addEventListener(ev, (e) => {
    // A fish: a tap on the water (not a rub) calls it there.
    if (fish && rubbing && rubbing.n === 0 && Math.abs(e.clientX - rubbing.sx) + Math.abs(e.clientY - rubbing.sy) < 8 && ev === "pointerup") {
      const r = space.getBoundingClientRect();
      moveTo(((e.clientX - r.left) / r.width) * 100, ((e.clientY - r.top) / r.height) * 100 + 10);
    }
    rubbing = null;
  }));

  // Drag things around the room; a tap (no drag) makes the pet go and use it.
  let drag = null;
  room.addEventListener("pointerdown", (e) => {
    const el = e.target.closest(".room-thing");
    if (!el) return;
    drag = { el, sx: e.clientX, sy: e.clientY, moved: false };
    el.setPointerCapture(e.pointerId);
  });
  room.addEventListener("pointermove", (e) => {
    if (!drag) return;
    if (!drag.moved && Math.abs(e.clientX - drag.sx) + Math.abs(e.clientY - drag.sy) < 8) return;
    drag.moved = true;
    drag.el.classList.add("dragging");
    const r = room.getBoundingClientRect();
    const box = drag.el.getBoundingClientRect();
    const x = Math.max(0, Math.min(92, ((e.clientX - r.left - box.width / 2) / r.width) * 100));
    const y = Math.max(0, Math.min(88, ((e.clientY - r.top - box.height / 2) / r.height) * 100));
    drag.el.style.left = x.toFixed(1) + "%";
    drag.el.style.top = y.toFixed(1) + "%";
  });
  room.addEventListener("pointerup", () => {
    if (!drag) return;
    const { el, moved } = drag;
    drag = null;
    el.classList.remove("dragging");
    if (!moved) return useThing(el);
    const body = new URLSearchParams({ item: el.dataset.item, x: parseFloat(el.style.left), y: parseFloat(el.style.top) });
    fetch("/pets/" + memberId + "/move", { method: "POST", body }).catch(() => {});
  });

  // Tap the floor: the pet runs there.
  room.addEventListener("click", (e) => {
    if (fish || e.target.closest(".room-thing, .room-pet, button")) return;
    const r = room.getBoundingClientRect();
    const x = ((e.clientX - r.left) / r.width) * 100, y = ((e.clientY - r.top) / r.height) * 100;
    if (y < 64) return;
    busy(3000); wake(); speak("🐾");
    moveTo(x, y + 6);
  });

  // Left alone, the pet wanders, and now and then comes up to look at you.
  if (!still) {
    setInterval(() => {
      if (Date.now() < busyUntil || drag || rubbing || pet.classList.contains("sleep")) return;
      const r = Math.random();
      if (r < 0.55) {
        if (kind === "dragon" && Math.random() < 0.4) { pet.classList.add("fly"); later(1000, () => pet.classList.remove("fly")); }
        moveTo(rand(AREA.x0 + 3, AREA.x1 - 3), rand(AREA.y0 + 2, AREA.y1 - 4));
      } else if (r < 0.8) setTimeout(() => { flash("wag"); speak(["🥺", "❓", NOISE[2]][Math.floor(Math.random() * 3)]); }, comeHere());
      else speak(NOISE[Math.floor(Math.random() * 3)]);
    }, 4000);
  }
  setInterval(() => { if (Date.now() > busyUntil + 30000) cheer(-1); }, 45000); // misses you a little
})();
