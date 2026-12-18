// Today's person tiles: tap a face to make that tile big on the left, with everyone else as
// small tiles down the right (tap one to swap it in). After a minute with no touches it goes back
// to the full set. Routine steps and chores keep working: only the face/header area enlarges.
// The big tile survives the page reloading after a tap (sessionStorage), until the minute is up.
(function () {
  const IDLE_MS = 60 * 1000; // back to everyone after this long without a touch
  const KEY = "today-big-tile";
  const board = document.querySelector(".sticker-board.tiles");
  if (!board) return;
  const tiles = Array.from(board.querySelectorAll(".sticker[data-person]"));
  if (tiles.length < 2) return;
  const small = window.matchMedia("(max-width: 700px), (max-height: 500px)"); // phones stack instead
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");
  let timer;

  const animate = (change) => {
    if (still.matches || !document.startViewTransition) change();
    else document.startViewTransition(change);
  };
  const current = () => board.querySelector(".sticker.is-big");

  function show(tile, opts) {
    const change = () => {
      tiles.forEach((t) => t.classList.toggle("is-big", t === tile));
      board.classList.toggle("has-big", !!tile);
      const others = tiles.length - 1;
      // Three or more small tiles go two across (on a wide screen), like the mockup.
      board.classList.toggle("minis-2", others >= 3);
      board.style.setProperty("--others", others);
      board.style.setProperty("--others-2", Math.ceil(others / 2));
      if (tile) tile.scrollTop = 0;
    };
    if (opts && opts.instant) change();
    else animate(change);
    if (tile) remember(tile.dataset.person);
    else sessionStorage.removeItem(KEY);
  }

  function remember(id) {
    sessionStorage.setItem(KEY, JSON.stringify({ id: id, at: Date.now() }));
    clearTimeout(timer);
    timer = setTimeout(() => show(null), IDLE_MS);
  }

  board.addEventListener("click", (e) => {
    if (small.matches) return;
    const tile = e.target.closest(".sticker[data-person]");
    if (!tile) return;
    if (e.target.closest(".tile-close")) {
      show(null);
      return;
    }
    const big = current();
    // A small tile in the side column: the whole tile swaps it into the big spot.
    if (big && tile !== big) {
      e.preventDefault();
      show(tile);
      return;
    }
    // In the full set, the face and name make the tile big (the big tile's header opens their page).
    if (!big && e.target.closest(".sticker-head")) {
      e.preventDefault();
      show(tile);
    }
  });

  // Any touch keeps the big tile up.
  ["pointerdown", "keydown"].forEach((ev) =>
    window.addEventListener(ev, () => {
      const big = current();
      if (big) remember(big.dataset.person);
    }, { passive: true })
  );

  // Back after a reload (tapping a step or chore reloads the page)?
  try {
    const saved = JSON.parse(sessionStorage.getItem(KEY) || "null");
    const left = saved ? IDLE_MS - (Date.now() - saved.at) : 0;
    const tile = saved && tiles.find((t) => t.dataset.person === String(saved.id));
    if (tile && left > 0 && !small.matches) {
      show(tile, { instant: true });
      clearTimeout(timer);
      timer = setTimeout(() => show(null), left);
    } else sessionStorage.removeItem(KEY);
  } catch (err) {
    sessionStorage.removeItem(KEY);
  }
})();
