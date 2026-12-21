// One pop-up for the whole app, the weather's: it grows as a circle out of what was tapped,
// sits on a soft dimmed backdrop, and shrinks back when closed (the X, a tap outside, Escape,
// or a minute of quiet on the wall). Used by every <dialog class="pop">, by "Are you sure?"
// prompts, and on the wall by events: tapping one opens its page as a pop-up instead of leaving.
(() => {
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const wide = matchMedia("(min-width: 701px)");
  const IDLE_MS = 60000;
  const SHRINK_MS = 460;
  let lastTap = null;

  let downOn = null; // where the tap started: only a tap that starts and ends outside the card closes it
  document.addEventListener("pointerdown", (e) => { lastTap = { x: e.clientX, y: e.clientY }; downOn = e.target; }, true);

  function aim(dialog, from) {
    const r = dialog.getBoundingClientRect();
    let x = r.width / 2, y = r.height / 2;
    const p = from && from.getBoundingClientRect ? (() => {
      const b = from.getBoundingClientRect();
      return { x: b.left + b.width / 2, y: b.top + b.height / 2 };
    })() : lastTap;
    if (p) { x = p.x - r.left; y = p.y - r.top; }
    dialog.style.setProperty("--pop-x", x + "px");
    dialog.style.setProperty("--pop-y", y + "px");
  }

  function open(dialog, from) {
    if (!dialog.showModal) { dialog.setAttribute("open", ""); return; }
    clearTimeout(dialog._popShrink);
    if (!dialog.open) dialog.showModal();
    aim(dialog, from);
    void dialog.offsetWidth; // start from the tap, then grow
    dialog.classList.add("is-open");
    nudge(dialog);
  }

  function close(dialog, then) {
    if (!dialog.open) { if (then) then(); return; }
    clearTimeout(dialog._popIdle);
    dialog.classList.remove("is-open");
    const done = () => {
      dialog.close();
      if (dialog.dataset.popTemp) dialog.remove();
      if (then) then();
    };
    if (calm.matches) done();
    else dialog._popShrink = setTimeout(done, SHRINK_MS);
  }

  function nudge(dialog) {
    if (!document.body.dataset.idleSeconds && !document.querySelector(".wall-header, .today-layout")) return;
    clearTimeout(dialog._popIdle);
    dialog._popIdle = setTimeout(() => close(dialog), IDLE_MS);
  }

  // A tap on the backdrop (the dialog itself, outside its card) closes it; Escape shrinks it too.
  document.addEventListener("click", (e) => {
    const d = e.target;
    if (d instanceof HTMLDialogElement && d.classList.contains("pop") && (downOn === d || !downOn)) {
      const r = d.getBoundingClientRect();
      const inside = e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
      if (!inside) close(d);
    }
    const closer = e.target.closest("[data-pop-close]");
    if (closer) { e.preventDefault(); close(closer.closest("dialog")); }
    const opener = e.target.closest("[data-open-dialog], [data-opens]");
    if (opener) {
      const d2 = document.getElementById(opener.dataset.openDialog || opener.dataset.opens);
      if (d2 && d2.classList.contains("pop")) { e.preventDefault(); open(d2, opener); }
    }
  });
  document.addEventListener("cancel", (e) => {
    if (e.target.classList && e.target.classList.contains("pop")) { e.preventDefault(); close(e.target); }
  }, true);
  document.addEventListener("pointerdown", (e) => {
    const d = e.target.closest && e.target.closest("dialog.pop[open]");
    if (d) nudge(d);
  });

  // "Are you sure?" in the same pop-up. Resolves true or false.
  function ask(message, yes = "Yes", danger = true) {
    return new Promise((resolve) => {
      const d = document.createElement("dialog");
      d.className = "pop pop-small";
      d.dataset.popTemp = "1";
      d.setAttribute("aria-labelledby", "pop-ask-title");
      d.innerHTML = '<h2 id="pop-ask-title" class="pop-ask"></h2><div class="pop-choices">'
        + '<button class="btn ghost" type="button" data-answer="">Cancel</button>'
        + `<button class="btn ${danger ? "danger" : "primary"}" type="button" data-answer="1"></button></div>`;
      d.querySelector("h2").textContent = message;
      d.querySelector('[data-answer="1"]').textContent = yes;
      let answered = false;
      d.addEventListener("click", (e) => {
        const b = e.target.closest("[data-answer]");
        if (!b) return;
        answered = true;
        close(d, () => resolve(!!b.dataset.answer));
      });
      d.addEventListener("close", () => { if (!answered) resolve(false); });
      document.body.appendChild(d);
      open(d);
      d.querySelector('[data-answer="1"]').focus({ preventScroll: true });
    });
  }

  function yesWord(message) {
    const m = /^(Delete|Remove|Clear|Reset|Cancel|Disconnect|Turn off|Approve|Undo)\b/i.exec(message.trim());
    return m ? m[1][0].toUpperCase() + m[1].slice(1) : "Yes";
  }

  // Forms and buttons marked data-confirm / data-confirm-button ask first (anywhere, also in
  // pop-ups filled in later).
  document.addEventListener("submit", (e) => {
    const form = e.target;
    const btn = e.submitter;
    const message = (btn && btn.dataset.confirmButton) || form.dataset.confirm;
    if (!message) return;
    if (form.dataset.confirmed) { delete form.dataset.confirmed; return; }
    e.preventDefault();
    ask(message, form.dataset.confirmYes || yesWord(message)).then((ok) => {
      if (!ok) return;
      form.dataset.confirmed = "1";
      form.requestSubmit(btn || undefined);
    });
  }, true);

  // Birthday confetti, once, when an event page or pop-up opens.
  function confetti(root) {
    root.querySelectorAll("[data-confetti]").forEach((box) => {
      if (calm.matches || box.childElementCount) return;
      const colors = ["#f43f5e", "#f59e0b", "#22c55e", "#3b82f6", "#a855f7"];
      for (let i = 0; i < 40; i++) {
        const bit = document.createElement("i");
        bit.style.left = `${Math.random() * 100}%`;
        bit.style.background = colors[i % colors.length];
        bit.style.animationDelay = `${Math.random() * 0.8}s`;
        box.appendChild(bit);
      }
      setTimeout(() => box.replaceChildren(), 4000);
    });
  }

  // On the wall (and any wide screen), an event opens as a pop-up over the page you're on.
  // Add Event (/events/new) and Copy (/events/7/copy) open as the same pop-up, from /events/quick;
  // the full pages stay for phones and if the pop-up can't load.
  const EVENT_PAGE = /^\/events\/\d+$/;
  const QUICK_PAGE = /^\/events\/(new|(\d+)\/copy)$/;
  const popUrl = (url) => {
    if (EVENT_PAGE.test(url.pathname)) return url;
    const m = url.pathname.match(QUICK_PAGE);
    if (!m) return null;
    const quick = new URL("/events/quick" + url.search, url.origin);
    if (m[2]) quick.searchParams.set("copy", m[2]);
    return quick;
  };
  document.addEventListener("click", async (e) => {
    const a = e.target.closest("a[href]");
    if (!a || !wide.matches || e.defaultPrevented || e.metaKey || e.ctrlKey || e.shiftKey) return;
    const url = new URL(a.href, location.href);
    const fetchUrl = url.origin === location.origin && popUrl(url);
    if (!fetchUrl) return;
    // From an event's own pop-up, Copy swaps in; on an event's own page, links go as usual.
    const fromPop = a.closest("dialog.ev-pop");
    if (document.body.classList.contains("event-view-page") && !fromPop) return;
    e.preventDefault();
    e.stopPropagation();
    try {
      const resp = await fetch(fetchUrl);
      if (!resp.ok) throw new Error(resp.status);
      const page = new DOMParser().parseFromString(await resp.text(), "text/html");
      const sheet = page.querySelector(".ev-sheet, [data-pop-sheet]");
      if (!sheet) throw new Error("no sheet");
      document.querySelectorAll("dialog.ev-pop, dialog.ev-pop-extra").forEach((d) => d.remove());
      const d = document.createElement("dialog");
      d.className = "pop ev-pop";
      d.dataset.popTemp = "1";
      d.setAttribute("aria-labelledby", sheet.getAttribute("aria-labelledby") || "ev-title");
      sheet.removeAttribute("role");
      const x = sheet.querySelector(".ev-close, .pop-close");
      if (x) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = x.className;
        btn.setAttribute("aria-label", "Close");
        btn.dataset.popClose = "";
        btn.innerHTML = x.innerHTML;
        x.replaceWith(btn);
      }
      // Delete, Edit and the like come back to this page.
      const here = location.pathname + location.search;
      sheet.querySelectorAll('input[name="next"]').forEach((i) => { i.value = here; });
      d.appendChild(document.adoptNode(sheet));
      page.querySelectorAll("dialog").forEach((extra) => {
        extra.classList.add("ev-pop-extra");
        extra.dataset.popTemp = "1";
        extra.querySelectorAll('input[name="next"]').forEach((i) => { i.value = here; });
        document.body.appendChild(document.adoptNode(extra));
      });
      document.body.appendChild(d);
      if (window.FCEventForm) window.FCEventForm(d);
      open(d, a);
      confetti(d);
    } catch (err) {
      location.href = url.href;
    }
  });

  window.FCPop = { open, close, ask, confetti };
  // A pop-up that opens by itself when the page loads (like the first-time Parents intro).
  document.querySelectorAll("dialog[data-pop-on-load]").forEach((d) => open(d));
  confetti(document);
})();
