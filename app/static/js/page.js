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

  // --- "+" sheets: open as a dialog; close with ×, Escape (built in) or a tap outside the panel.
  document.querySelectorAll("a[data-opens]").forEach((link) => {
    const sheet = document.getElementById(link.dataset.opens);
    if (!sheet || typeof sheet.showModal !== "function") return; // falls back to the link's own page
    link.addEventListener("click", (e) => {
      e.preventDefault();
      sheet.showModal();
    });
    sheet.addEventListener("click", (e) => {
      if (e.target === sheet || e.target.closest("[data-closes]")) sheet.close();
    });
  });

  // --- Steppers: − and + change the number next to them, within its min and max.
  document.querySelectorAll("[data-stepper]").forEach((box) => {
    const input = box.querySelector("input");
    box.querySelectorAll("[data-step]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const min = Number(input.min || 0), max = Number(input.max || 99);
        const now = Number.parseInt(input.value, 10) || 0;
        const by = Number(input.step) || 1;
        input.value = Math.min(max, Math.max(min, now + Number(btn.dataset.step) * by));
        input.dispatchEvent(new Event("change", { bubbles: true }));
      });
    });
  });

  // --- Quick-fill pills: put a common value in a box ("$1").
  document.querySelectorAll("button[data-fill]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const box = document.getElementById(btn.dataset.fill);
      if (box) { box.value = btn.dataset.value; box.dispatchEvent(new Event("input", { bubbles: true })); }
    });
  });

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

  // --- Pager: each section of the page is one full screen; arrows, a swipe or the tabs on
  // top move between them. The pager fills the screen height so the page itself doesn't
  // scroll; a long section scrolls inside itself and fades out at the bottom.
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  document.querySelectorAll("[data-pager]").forEach((row) => {
    // A form that spans several sections sits in the row as a .pager-group (display: contents),
    // so each of its sections is a page of its own and they still save together.
    const pages = Array.from(row.children)
      .flatMap((el) => (el.classList.contains("pager-group") ? Array.from(el.children) : [el]))
      .filter((el) => !el.matches("input[type=hidden], script, template"));
    const wrap = document.createElement("div");
    wrap.className = "pager-wrap";
    row.parentNode.insertBefore(wrap, row);
    wrap.appendChild(row);
    // The section tabs sit in the page's title row (back link, title, tabs, any button), so
    // the sections get the height. If they don't fit there they fold into one button,
    // "Wi-Fi · 2 of 3", that opens the list.
    const nav = document.createElement("div");
    nav.className = "pager-nav";
    const menu = document.createElement("button");
    menu.type = "button";
    menu.className = "pager-menu";
    menu.setAttribute("aria-haspopup", "true");
    menu.setAttribute("aria-expanded", "false");
    const tabs = document.createElement("div");
    tabs.className = "pager-tabs";
    tabs.setAttribute("role", "tablist");
    nav.append(menu, tabs);
    const head = document.querySelector(".touch-page .touch-head");
    const title = head && head.querySelector("h1");
    if (title) title.after(nav);
    else wrap.parentNode.insertBefore(nav, wrap);
    const closeMenu = () => { nav.classList.remove("open"); menu.setAttribute("aria-expanded", "false"); };
    menu.addEventListener("click", () => {
      const open = !nav.classList.contains("open");
      nav.classList.toggle("open", open);
      menu.setAttribute("aria-expanded", open ? "true" : "false");
    });
    document.addEventListener("click", (e) => { if (!nav.contains(e.target)) closeMenu(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenu(); });
    const tabButtons = pages.map((page, i) => {
      const t = document.createElement("button");
      t.type = "button";
      t.className = "pager-tab";
      t.setAttribute("role", "tab");
      const h = page.querySelector("h2");
      t.textContent = page.dataset.tab || (h ? h.textContent.trim() : "Page " + (i + 1));
      t.addEventListener("click", () => { closeMenu(); go(i); });
      tabs.appendChild(t);
      return t;
    });
    const arrow = (cls, label, glyph) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "pager-arrow " + cls;
      b.setAttribute("aria-label", label);
      b.innerHTML = glyph;
      wrap.appendChild(b);
      return b;
    };
    const prev = arrow("prev", "Previous section", "&lsaquo;");
    const next = arrow("next", "Next section", "&rsaquo;");

    const current = () => Math.round(row.scrollLeft / (row.clientWidth || 1));
    // If a smooth slide stalls part-way (some browsers drop it when the screen is busy),
    // finish the move so the page never rests between two sections. A touch cancels this.
    let finishTimer = 0;
    const go = (i) => {
      i = Math.max(0, Math.min(pages.length - 1, i));
      const left = i * row.clientWidth;
      row.scrollTo({ left, behavior: reduceMotion.matches ? "auto" : "smooth" });
      clearTimeout(finishTimer);
      finishTimer = setTimeout(() => {
        if (Math.abs(row.scrollLeft - left) > 2) row.scrollTo({ left, behavior: "auto" });
      }, 700);
    };
    ["pointerdown", "touchstart", "wheel"].forEach((t) =>
      row.addEventListener(t, () => clearTimeout(finishTimer), { passive: true }));
    // A link to a section on the same page (Add a Step) slides there.
    document.addEventListener("click", (e) => {
      const a = e.target.closest('a[href^="#"]');
      const target = a && a.getAttribute("href").length > 1 && document.getElementById(a.getAttribute("href").slice(1));
      const i = target ? pages.findIndex((p) => p === target || p.contains(target)) : -1;
      if (i < 0) return;
      e.preventDefault();
      go(i);
    });
    prev.addEventListener("click", () => go(current() - 1));
    next.addEventListener("click", () => go(current() + 1));

    // Fold the tabs into the menu button when the title row has no room for them.
    const fold = () => {
      nav.classList.remove("folded");
      const overflowing = tabs.scrollWidth > tabs.clientWidth + 1 || window.innerWidth < 600;
      nav.classList.toggle("folded", overflowing);
    };
    const fit = () => {
      const osk = document.body.classList.contains("osk-open") && document.querySelector(".osk");
      const room = window.innerHeight - (osk ? osk.offsetHeight : 0);
      let h = room - (row.getBoundingClientRect().top + window.scrollY);
      row.style.setProperty("--pager-height", h + "px");
      // Take back whatever still makes the page scroll (the page's bottom padding).
      h -= Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
      row.style.setProperty("--pager-height", Math.max(280, h) + "px");
    };
    const update = () => {
      const i = current();
      prev.disabled = i <= 0;
      next.disabled = i >= pages.length - 1;
      prev.hidden = next.hidden = nav.hidden = pages.length < 2;
      tabButtons.forEach((t, n) => t.setAttribute("aria-selected", n === i ? "true" : "false"));
      if (tabButtons[i]) menu.textContent = tabButtons[i].textContent + " · " + (i + 1) + " of " + pages.length;
      pages.forEach((p) => p.classList.toggle("pager-more", p.scrollTop + p.clientHeight < p.scrollHeight - 4));
    };
    // Once the row comes to rest: pages out of view can't be tabbed into, and the tab bar
    // keeps the current tab in view. (Done here, not while sliding, so the slide isn't cut short.)
    let touching = false;
    row.addEventListener("pointerdown", () => { touching = true; }, { passive: true });
    window.addEventListener("pointerup", () => { touching = false; }, { passive: true });
    window.addEventListener("pointercancel", () => { touching = false; }, { passive: true });
    const settle = () => {
      const i = current();
      lastPage = i;
      // Something else (a field scrolling into view above the keyboard) can leave the row a
      // little off; line it back up with the page, unless a finger is still dragging it.
      if (!touching && Math.abs(row.scrollLeft - i * row.clientWidth) > 2) row.scrollTo({ left: i * row.clientWidth, behavior: "auto" });
      pages.forEach((p, n) => { p.inert = n !== i; });
    };
    // A mouse wheel over a section that doesn't scroll (or is at its end) turns the page.
    let wheelLock = 0;
    row.addEventListener("wheel", (e) => {
      if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY) || Math.abs(e.deltaY) < 20) return;
      const page = pages[current()];
      const atTop = page.scrollTop <= 0, atEnd = page.scrollTop + page.clientHeight >= page.scrollHeight - 2;
      if ((e.deltaY < 0 && !atTop) || (e.deltaY > 0 && !atEnd)) return;
      e.preventDefault();
      if (Date.now() < wheelLock) return;
      wheelLock = Date.now() + 600;
      go(current() + (e.deltaY > 0 ? 1 : -1));
    }, { passive: false });
    // Left and right arrow keys turn the page too, unless you're typing.
    document.addEventListener("keydown", (e) => {
      if (e.target.closest("input, textarea, select, [contenteditable]")) return;
      if (e.key === "ArrowRight") go(current() + 1);
      else if (e.key === "ArrowLeft") go(current() - 1);
    });
    row.addEventListener("scroll", update, { passive: true });
    pages.forEach((p) => p.addEventListener("scroll", update, { passive: true }));
    let lastPage = 0, restTimer = 0;
    row.addEventListener("scroll", () => { clearTimeout(restTimer); restTimer = setTimeout(settle, 150); }, { passive: true });
    const refresh = () => {
      if (!document.body.classList.contains("osk-open")) fold();
      fit();
      row.scrollTo({ left: lastPage * row.clientWidth, behavior: "auto" }); // stay on the same page
      update();
      settle();
    };
    window.addEventListener("resize", refresh);
    new MutationObserver(refresh).observe(document.body, { attributes: true, attributeFilter: ["class"] });
    // Open on the page the link points at (#stars), if any.
    // A form that came back with a problem opens on the section that has it.
    let start = pages.findIndex((p) => p.querySelector(".field-error"));
    if (start < 0) start = pages.findIndex((p) => location.hash && (p.id === location.hash.slice(1) || p.querySelector(location.hash.replace(/[^#\w-]/g, ""))));
    lastPage = Math.max(0, start);
    refresh();
  });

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
