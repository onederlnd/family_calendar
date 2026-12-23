// Google calendars table (portal/_google_calendars.html): the Whose button opens a small face
// picker next to it. Picking a face sets who_<id>; Don't Show turns the row's Show switch off.
(function () {
  const pop = document.querySelector("[data-whose-pop]");
  if (!pop) return;
  let row = null;

  function close() {
    pop.hidden = true;
    if (row) row.querySelector("[data-whose-open]").setAttribute("aria-expanded", "false");
    row = null;
  }

  function place(btn) {
    const r = btn.getBoundingClientRect();
    const w = pop.offsetWidth, h = pop.offsetHeight, pad = 8;
    let left = Math.min(Math.max(pad, r.left), window.innerWidth - w - pad);
    let top = r.bottom + 6;
    if (top + h > window.innerHeight - pad) top = Math.max(pad, r.top - h - 6);  // open upward near the bottom
    pop.style.left = left + "px";
    pop.style.top = top + "px";
  }

  function open(btn) {
    row = btn.closest("tr");
    const who = row.querySelector('input[name^="who_"]').value;
    const shown = row.querySelector('input[name^="show_"]').checked;
    pop.querySelectorAll("[data-whose-pick]").forEach((t) => {
      t.classList.toggle("is-current", shown ? t.dataset.whosePick === who : t.dataset.whosePick === "hide");
    });
    pop.hidden = false;
    btn.setAttribute("aria-expanded", "true");
    place(btn);
    (pop.querySelector(".is-current") || pop.querySelector("[data-whose-pick]")).focus();
  }

  function fade(r) {
    r.classList.toggle("is-off", !r.querySelector('input[name^="show_"]').checked);
  }

  function pick(tile) {
    const value = tile.dataset.whosePick;
    const sw = row.querySelector('input[name^="show_"]');
    if (value === "hide") {
      sw.checked = false;
    } else {
      row.querySelector('input[name^="who_"]').value = value;
      sw.checked = true;
      const face = row.querySelector(".whose-face");
      face.replaceChildren();
      const pic = tile.querySelector(".avatar, .whose-round").cloneNode(true);
      if (pic.classList.contains("avatar")) pic.classList.add("sm");
      else { pic.className = "whose-emoji"; }
      face.append(pic, tile.querySelector("span:last-child").textContent);
    }
    fade(row);
    const btn = row.querySelector("[data-whose-open]");
    close();
    btn.focus();
  }

  document.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-whose-open]");
    if (btn) {
      const same = row === btn.closest("tr") && !pop.hidden;
      close();
      if (!same) open(btn);
      return;
    }
    const tile = e.target.closest("[data-whose-pick]");
    if (tile && row) return pick(tile);
    if (!pop.hidden && !pop.contains(e.target)) close();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !pop.hidden) close(); });
  document.addEventListener("change", (e) => {
    if (e.target.matches('[data-whose-table] input[name^="show_"]')) fade(e.target.closest("tr"));
  });
  window.addEventListener("resize", close);
  document.addEventListener("scroll", close, true);
})();
