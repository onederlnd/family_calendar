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

  // --- Confirm before destructive actions: pop.js asks, in the shared pop-up.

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

  // --- The event forms (Add, Edit, Copy), on their own page or in a pop-up: set up the parts
  // inside root. pop.js calls FCEventForm(dialog) for a form it opens as a pop-up.
  window.FCEventForm = function (root) {
    // The pop-up's "More Options" opens place, notes and all day (and closes them again).
    const moreBtn = root.querySelector("[data-qe-more]");
    const more = root.querySelector(".qe-more");
    if (moreBtn && more) {
      const label = () => { moreBtn.textContent = more.open ? "Fewer Options" : "More Options"; };
      moreBtn.addEventListener("click", () => { more.open = !more.open; label(); });
      label();
    }
    // --- New event: the calendar follows who's ticked. One person: their own Google calendar if
    // they have one. Nobody or several: the family calendar. Stops once someone picks by hand.
    const saveTo = root.querySelector("[data-auto-calendar]");
    if (saveTo) {
      let pickedByHand = false;
      const options = [...saveTo.querySelectorAll('input[name="calendar_id"]')];
      options.forEach((o) => o.addEventListener("change", () => (pickedByHand = true)));
      root.querySelectorAll('input[name="member_ids"]').forEach((box) =>
        box.addEventListener("change", () => {
          if (pickedByHand) return;
          const ticked = [...root.querySelectorAll('input[name="member_ids"]:checked')].map((b) => b.value);
          const own = ticked.length === 1 && options.find((o) => o.dataset.owner === ticked[0]);
          const family = options.find((o) => "family" in o.dataset);
          const choice = own || family;
          if (choice) choice.checked = true;
        })
      );
    }

    // --- Event form: show the day chips and "Ends" only for the repeat picked.
    const repeat = root.querySelector("[data-repeat]");
    if (repeat) {
      const show = () => {
        const how = repeat.querySelector('input[name="repeat"]:checked')?.value || "none";
        const ends = repeat.querySelector('input[name="ends"]:checked')?.value || "never";
        repeat.querySelectorAll(".repeat-part").forEach((el) => { el.hidden = !el.dataset.for.split(" ").includes(how); });
        repeat.querySelectorAll(".ends-part").forEach((el) => { el.hidden = el.dataset.for !== ends; });
      };
      repeat.addEventListener("change", show);
      show();
    }

    // --- Event form: "Auto" shows the picture the name picks (same words as event_icon in
    // app/kid_day.py).
    const eventPic = root.querySelector("[data-event-icon]");
    if (eventPic) {
      const title = eventPic.closest("form").querySelector('input[name="title"]');
      const autoDot = eventPic.querySelector("[data-auto-icon]");
      const now = eventPic.querySelector("[data-pic-now]");
      const radios = [...eventPic.querySelectorAll('input[name="icon"]')];
      const guess = () => {
        const text = title.value.toLowerCase();
        const hit = radios.find((r) => (r.dataset.words || "").split("|").some((w) => w && text.includes(w)));
        return hit ? hit.value : "📅";
      };
      const update = () => {
        autoDot.textContent = guess();
        const picked = radios.find((r) => r.checked);
        now.textContent = picked && picked.value ? picked.value : autoDot.textContent;
      };
      title.addEventListener("input", update);
      eventPic.addEventListener("change", update);
      update();
    }

    // --- Copy an event: count the days picked; nothing to copy until one is.
    const copyForm = root.querySelector("[data-copy-form]");
    if (copyForm) {
      const count = copyForm.querySelector("[data-copy-count]");
      const submit = copyForm.querySelector("[data-copy-submit]");
      const update = () => {
        const n = copyForm.querySelectorAll('input[name="dates"]:checked').length;
        count.textContent = n ? `· ${n} picked` : "";
        submit.disabled = !n;
        submit.textContent = n > 1 ? `Make ${n} Copies` : "Make Copy";
      };
      copyForm.addEventListener("change", update);
      update();
    }

    // --- Event form: hide the time fields for all-day events.
    const allDay = root.querySelector('input[name="all_day"]');
    if (allDay) {
      const sync = () => root.querySelectorAll(".time-input").forEach((el) => {
        el.hidden = allDay.checked;
      });
      allDay.addEventListener("change", sync);
      sync();
    }
  };
  window.FCEventForm(document);

  // --- Saving one time of a repeating event: ask which times the change is for.
  const repeating = document.querySelector("form[data-repeating]");
  const sheet = document.getElementById("scope-sheet");
  if (repeating && sheet && sheet.showModal) {
    const scope = repeating.querySelector('input[name="scope"]');
    repeating.addEventListener("submit", (e) => {
      if (!scope.value) { e.preventDefault(); window.FCPop ? FCPop.open(sheet, e.submitter) : sheet.showModal(); }
    });
    sheet.querySelectorAll("[data-scope]").forEach((btn) => btn.addEventListener("click", () => {
      const go = () => { if (btn.dataset.scope) { scope.value = btn.dataset.scope; repeating.requestSubmit(); } };
      window.FCPop ? FCPop.close(sheet, go) : (sheet.close(), go());
    }));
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

  // --- Section menu, like iPad Settings: a page's sections are listed down the left and the
  // chosen one fills the rest of the screen. The section is in the address (#wifi), so links,
  // saves, Back and refresh all land on it. On a phone the menu is a full-screen list; a
  // section opens full screen with a back arrow to the list.
  document.querySelectorAll("[data-pager]").forEach((row) => {
    // A form that spans several sections sits in the row as a .pager-group (display: contents),
    // so each of its sections is listed on its own and they still save together.
    const pages = Array.from(row.children)
      .flatMap((el) => (el.classList.contains("pager-group") ? Array.from(el.children) : [el]))
      .filter((el) => !el.matches("input[type=hidden], script, template"));
    if (pages.length < 2) return;
    const name = (page, i) => {
      const h = page.querySelector("h2");
      return page.dataset.tab || (h ? h.textContent.trim() : "Section " + (i + 1));
    };
    pages.forEach((p, i) => {
      if (!p.id) p.id = "s-" + name(p, i).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    });
    const wrap = document.createElement("div");
    wrap.className = "settings";
    row.parentNode.insertBefore(wrap, row);
    const nav = document.createElement("nav");
    nav.className = "settings-menu";
    nav.setAttribute("aria-label", row.getAttribute("aria-label") || "Sections");
    const title = document.querySelector(".touch-page .touch-head h1");
    const back = document.createElement("button");
    back.type = "button";
    back.className = "back settings-back";
    back.innerHTML = "&lsaquo; ";
    back.append(title ? title.textContent.trim() : "Back");
    wrap.append(nav, row);
    // On a phone, inside a section, this takes the place of the page's own back link and title.
    const head = title && title.parentNode;
    if (head) head.insertBefore(back, head.firstChild);
    else wrap.insertBefore(back, row);

    let group = null;
    const items = pages.map((page, i) => {
      if (page.dataset.group && page.dataset.group !== group) {
        group = page.dataset.group;
        const g = document.createElement("div");
        g.className = "settings-group";
        g.textContent = group;
        nav.appendChild(g);
      }
      const b = document.createElement("button");
      b.type = "button";
      b.className = "settings-item";
      const icon = document.createElement("span");
      icon.className = "settings-icon";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = page.dataset.icon || "";
      const label = document.createElement("span");
      label.className = "settings-name";
      label.textContent = name(page, i);
      b.append(icon, label);
      if (page.dataset.count && page.dataset.count !== "0") {
        const c = document.createElement("span");
        c.className = "settings-count";
        c.textContent = page.dataset.count;
        b.appendChild(c);
      }
      const chev = document.createElement("span");
      chev.className = "settings-chev";
      chev.setAttribute("aria-hidden", "true");
      chev.innerHTML = "&rsaquo;";
      b.appendChild(chev);
      b.addEventListener("click", () => open(i, true));
      nav.appendChild(b);
      return b;
    });

    const phone = () => window.innerWidth < 760;
    let current = -1;
    const show = (i, target) => {
      current = i;
      pages.forEach((p, n) => p.classList.toggle("is-current", n === i));
      items.forEach((b, n) => b.setAttribute("aria-current", n === i ? "true" : "false"));
      wrap.classList.toggle("show-list", i < 0);
      wrap.classList.toggle("show-section", i >= 0);
      row.scrollTop = 0;
      const inner = target && target !== pages[i];
      // On a phone a section opens at the top (the browser would jump to the #section itself).
      if (phone() && !inner) { window.scrollTo(0, 0); requestAnimationFrame(() => window.scrollTo(0, 0)); }
      if (inner) target.scrollIntoView({ block: "start" });
    };
    // Open section i and put it in the address; a new history entry, so Back returns.
    const open = (i, push, target) => {
      const url = location.pathname + location.search + "#" + (target ? target.id : pages[i].id);
      fromList = push && current < 0;
      if (push) history.pushState(null, "", url);
      else history.replaceState(null, "", url);
      show(i, target);
    };
    const fromHash = () => {
      const id = decodeURIComponent(location.hash.slice(1));
      const target = id && document.getElementById(id);
      const i = target ? pages.findIndex((p) => p === target || p.contains(target)) : -1;
      return { i, target: i >= 0 ? target : null };
    };
    // Back to the list: the browser's own Back if the list is the page before this one.
    let fromList = false;
    back.addEventListener("click", () => {
      if (fromList) { fromList = false; history.back(); return; }
      history.pushState(null, "", location.pathname + location.search);
      show(-1);
    });
    window.addEventListener("popstate", () => {
      const { i, target } = fromHash();
      show(i >= 0 ? i : phone() ? -1 : 0, target);
    });
    // A link to a section on the same page (Add a Step) opens it.
    document.addEventListener("click", (e) => {
      const a = e.target.closest('a[href^="#"]');
      const id = a && a.getAttribute("href").slice(1);
      const target = id && document.getElementById(id);
      const i = target ? pages.findIndex((p) => p === target || p.contains(target)) : -1;
      if (i < 0) return;
      e.preventDefault();
      open(i, true, target);
    });

    // The menu and the section fill the screen below the title, so the page itself doesn't
    // scroll; a long section scrolls inside itself. (Not on a phone: there the page scrolls.)
    const fit = () => {
      wrap.classList.toggle("phone", phone());
      if (phone()) return;
      const osk = document.body.classList.contains("osk-open") && document.querySelector(".osk");
      const room = window.innerHeight - (osk ? osk.offsetHeight : 0);
      let h = room - (wrap.getBoundingClientRect().top + window.scrollY);
      wrap.style.setProperty("--pager-height", h + "px");
      h -= Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
      wrap.style.setProperty("--pager-height", Math.max(280, h) + "px");
    };
    const refresh = () => {
      fit();
      if (current < 0 && !phone()) show(0);
    };
    window.addEventListener("resize", refresh);
    new MutationObserver(fit).observe(document.body, { attributes: true, attributeFilter: ["class"] });
    // Open where the address points (#wifi); a form that came back with a problem opens on the
    // section that has it. With neither, a phone starts on the list and a tablet on the first.
    let { i, target } = fromHash();
    const err = pages.findIndex((p) => p.querySelector(".field-error"));
    if (err >= 0) { i = err; target = null; }
    fit();
    if (i >= 0) open(i, false, target);
    else show(phone() ? -1 : 0);
  });

  // --- Switches and file pickers that save as soon as they change (Parents -> App).
  document.addEventListener("change", (e) => {
    const el = e.target.closest && e.target.closest("[data-autosubmit]");
    if (!el || !el.form) return;
    if (el.type === "file" && !el.files.length) return;
    el.form.requestSubmit();
  });

})();

// --- Member Basics: the chosen picture's ring follows the color picked.
document.querySelectorAll(".basics-section").forEach((section) => {
  section.addEventListener("change", (e) => {
    if (e.target.name === "color") section.style.setProperty("--member-color", e.target.value);
  });
});

// --- Scroll fades: areas that scroll without a scroll bar fade at the edge that has more.
(() => {
  const areas = document.querySelectorAll(".settings .pager, .basics-pics, .basics-fields, .today-layout .sticker, .fam-scroll, .family-col");
  if (!areas.length) return;
  const update = (el) => {
    const scrolls = el.scrollHeight - el.clientHeight > 2 && getComputedStyle(el).overflowY !== "visible";
    el.classList.toggle("fade-top", scrolls && el.scrollTop > 2);
    el.classList.toggle("fade-bottom", scrolls && el.scrollTop < el.scrollHeight - el.clientHeight - 2);
  };
  const all = () => areas.forEach(update);
  areas.forEach((el) => el.addEventListener("scroll", () => update(el), { passive: true }));
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(all);
    areas.forEach((el) => { ro.observe(el); [...el.children].forEach((c) => ro.observe(c)); });
  }
  window.addEventListener("resize", all);
  window.addEventListener("popstate", () => requestAnimationFrame(all));
  document.addEventListener("click", () => requestAnimationFrame(all));
  all();
})();

// --- Routines grid: a box gives a step to a kid or takes it away, with no page reload.
document.querySelectorAll("form[data-who]").forEach((form) => {
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const box = form.querySelector(".who-box");
    const was = box.getAttribute("aria-pressed") === "true";
    box.setAttribute("aria-pressed", String(!was));  // show it at once; put it back if the save fails
    try {
      const resp = await fetch(form.action, { method: "POST", body: new FormData(form), headers: { Accept: "application/json" } });
      if (!resp.ok) throw new Error(resp.status);
      const data = await resp.json();
      box.setAttribute("aria-pressed", String(data.on));
    } catch (err) {
      box.setAttribute("aria-pressed", String(was));
      if (String(err.message) === "401" || String(err.message) === "403") location.reload();
    }
  });
});

// --- Routines grid: drag ⋮⋮ to put the steps in a new order.
document.querySelectorAll(".who-grid").forEach((table) => {
  const body = table.tBodies[0];
  let row = null;
  const save = () => {
    const data = new URLSearchParams({ ids: [...body.rows].map((r) => r.dataset.step).join(",") });
    fetch("/portal/routines/order", { method: "POST", body: data, headers: { Accept: "application/json" } });
  };
  // While dragging, a lifted copy of the row follows the finger and the row's place shows as a gap.
  let ghost = null, offset = 0;
  const lift = (r, y) => {
    const box = r.getBoundingClientRect();
    ghost = document.createElement("table");
    ghost.className = table.className + " drag-ghost";
    ghost.setAttribute("aria-hidden", "true");
    const copy = r.cloneNode(true);
    [...copy.cells].forEach((c, i) => { c.style.width = r.cells[i].getBoundingClientRect().width + "px"; });
    ghost.createTBody().appendChild(copy);
    Object.assign(ghost.style, { left: box.left + "px", top: box.top + "px", width: box.width + "px" });
    document.body.appendChild(ghost);
    offset = y - box.top;
  };
  body.addEventListener("pointerdown", (e) => {
    const handle = e.target.closest("[data-drag]");
    if (!handle) return;
    e.preventDefault();
    row = handle.closest("tr");
    lift(row, e.clientY);
    row.classList.add("dragging");
    handle.setPointerCapture(e.pointerId);
  });
  body.addEventListener("pointermove", (e) => {
    if (!row) return;
    if (ghost) ghost.style.top = e.clientY - offset + "px";
    const over = [...body.rows].find((r) => {
      const b = r.getBoundingClientRect();
      return r !== row && e.clientY > b.top && e.clientY < b.bottom;
    });
    if (!over) return;
    const b = over.getBoundingClientRect();
    body.insertBefore(row, e.clientY < b.top + b.height / 2 ? over : over.nextSibling);
  });
  const drop = () => {
    if (!row) return;
    row.classList.remove("dragging");
    row = null;
    if (ghost) { ghost.remove(); ghost = null; }
    save();
  };
  body.addEventListener("pointerup", drop);
  body.addEventListener("pointercancel", drop);
  // Keyboard: arrow keys on the handle move the step up or down.
  body.addEventListener("keydown", (e) => {
    const handle = e.target.closest("[data-drag]");
    if (!handle || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
    e.preventDefault();
    const r = handle.closest("tr");
    if (e.key === "ArrowUp" && r.previousElementSibling) body.insertBefore(r, r.previousElementSibling);
    else if (e.key === "ArrowDown" && r.nextElementSibling) body.insertBefore(r.nextElementSibling, r);
    else return;
    handle.focus();
    save();
  });
});

// --- Routines grid: with many kids it scrolls sideways, fading at the side that has more.
document.querySelectorAll(".who-grid-wrap").forEach((wrap) => {
  const update = () => {
    const step = wrap.querySelector(".step-col");
    wrap.style.setProperty("--stick", (step ? step.offsetWidth : 0) + "px");
    const more = wrap.scrollWidth - wrap.clientWidth > 2;
    wrap.classList.toggle("fade-left", more && wrap.scrollLeft > 2);
    wrap.classList.toggle("fade-right", more && wrap.scrollLeft < wrap.scrollWidth - wrap.clientWidth - 2);
  };
  wrap.addEventListener("scroll", update, { passive: true });
  if (window.ResizeObserver) new ResizeObserver(update).observe(wrap);
  window.addEventListener("popstate", () => requestAnimationFrame(update));
  document.addEventListener("click", () => requestAnimationFrame(update));
  update();
});

// --- A routine's days: the day buttons show only for "Pick Days".
document.querySelectorAll(".day-picks").forEach((picks) => {
  const field = picks.closest("fieldset");
  const show = () => { picks.hidden = (field.querySelector("input[name=days]:checked") || {}).value !== "pick"; };
  field.addEventListener("change", show);
  show();
});

// --- Today: "in 25 min" on Right Now counts down; when it's time, the wall reloads to move on.
(() => {
  const spots = document.querySelectorAll("[data-starts]");
  if (!spots.length) return;
  const tick = () => spots.forEach((el) => {
    const mins = Math.floor((new Date(el.dataset.starts) - Date.now()) / 60000);
    if (mins >= 12 * 60) return;  // far off: it says "Tomorrow 8 AM" or the like already
    if (mins < 0) { location.reload(); return; }
    if (new Date(el.dataset.starts).toDateString() !== new Date().toDateString()) return;
    el.textContent = mins < 1 ? "now" : mins < 60 ? `in ${mins} min` : `in ${Math.floor(mins / 60)} hr${mins % 60 ? ` ${mins % 60} min` : ""}`;
  });
  setInterval(tick, 30000);
})();

/* ---------- Parents → School: page through the Days Off months, and pick whose days off ---------- */
(() => {
  document.querySelectorAll("[data-days-off]").forEach((form) => {
    const title = form.querySelector("[data-month-title]");
    let month = 0;
    const show = () => {
      const target = (form.querySelector('input[name="pick_for"]:checked') || {}).value || "all";
      form.querySelectorAll(".off-target").forEach((t) => { t.hidden = t.dataset.for !== target; });
      const grids = form.querySelectorAll('.off-target[data-for="all"] .off-grid');
      month = Math.max(0, Math.min(month, grids.length - 1));
      form.querySelectorAll(".off-grid").forEach((g) => { g.hidden = Number(g.dataset.month) !== month; });
      if (grids[month] && title) title.textContent = grids[month].dataset.title;
      form.querySelectorAll("[data-month-step]").forEach((b) => {
        b.disabled = (b.dataset.monthStep < 0 && month === 0) || (b.dataset.monthStep > 0 && month === grids.length - 1);
      });
    };
    form.querySelectorAll("[data-month-step]").forEach((b) => b.addEventListener("click", () => {
      month += Number(b.dataset.monthStep);
      show();
    }));
    form.querySelectorAll('input[name="pick_for"]').forEach((r) => r.addEventListener("change", show));
    show();
  });
})();

// Copy buttons beside read-only values (Google sign-in setup). The clipboard needs a secure
// page (localhost or https); elsewhere the value is selected, ready to copy by hand.
(() => {
  document.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-copy-btn]");
    if (!btn) return;
    const src = btn.parentElement.querySelector("[data-copy-src]");
    const range = document.createRange();
    range.selectNodeContents(src);
    getSelection().removeAllRanges();
    getSelection().addRange(range);
    let done = false;
    try { await navigator.clipboard.writeText(src.textContent.trim()); done = true; } catch { done = document.execCommand?.("copy"); }
    if (!done) return;
    btn.textContent = "Copied ✓";
    btn.classList.add("copied");
    setTimeout(() => { btn.textContent = "Copy"; btn.classList.remove("copied"); }, 1600);
  });
})();
