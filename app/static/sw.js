// The service worker: makes the app installable on phones and tablets, and shows a friendly
// page when the calendar can't be reached. Served at /sw.js so it covers the whole site.
//
// - Pages and /api/ calls go to the network first, so the calendar is fresh whenever it can be.
// - The wall's own pages (Today, Week, a person's page...) keep their last good copy on this
//   device, so a Wi-Fi blip shows the last page (dimmed, "Offline · Showing 9:42 AM") instead
//   of a white screen. Parents pages, setup and sign-in are never stored. Anything else that
//   can't be reached shows offline.html.
// - Files under /static/ carry a version (?v=...) that changes when the file does, so they're
//   kept and served from the cache. A new version replaces the old copy of the same file.
const CACHE = "fc-static-1";
const PAGES = "fc-pages-1";
const OFFLINE = "/static/offline.html";
const WAIT_MS = 8000; // a server that doesn't answer counts as offline after this long
// Wall pages that are worth keeping a copy of. Never Parents (/portal), setup, sign-in or the API.
const KEEP = /^\/($|week$|chores$|lists$|lists\/\d+$|guests$|people\/\d+$|pets\/\d+$|day\/[\d-]+$)/;

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.add(OFFLINE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE && k !== PAGES).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== self.location.origin) return;

  if (req.mode === "navigate") {
    event.respondWith(KEEP.test(url.pathname) ? wallPage(req) : fetch(req).catch(() => caches.match(OFFLINE)));
  } else if (url.pathname.startsWith("/static/")) {
    event.respondWith(url.searchParams.has("v") ? cacheFirst(req, url) : networkFirst(req));
  }
  // Anything else (/api/..., /healthz) goes straight to the network as usual.
});

async function cacheFirst(req, url) {
  const cache = await caches.open(CACHE);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok) {
    // Drop older versions of the same file, then keep this one.
    for (const old of await cache.keys()) {
      const o = new URL(old.url);
      if (o.pathname === url.pathname && o.search !== url.search) await cache.delete(old);
    }
    await cache.put(req, res.clone());
  }
  return res;
}

async function networkFirst(req) {
  const cache = await caches.open(CACHE);
  try {
    const res = await fetch(req);
    if (res.ok) await cache.put(req, res.clone());
    return res;
  } catch (err) {
    const hit = await cache.match(req);
    if (hit) return hit;
    throw err;
  }
}

// A wall page: the network, and keep a copy of what came back. Offline (or no answer in a few
// seconds), the last copy of this page, else of Today, else offline.html.
async function wallPage(req) {
  const cache = await caches.open(PAGES);
  try {
    const res = await Promise.race([
      fetch(req),
      new Promise((_, no) => setTimeout(() => no(new Error("slow")), WAIT_MS)),
    ]);
    if (res.ok && !res.redirected && (res.headers.get("content-type") || "").includes("text/html")) {
      await cache.put(req.url.split("#")[0], res.clone());
    }
    return res;
  } catch (err) {
    return (await cache.match(req.url.split("#")[0])) || (await cache.match(new URL("/", req.url).href))
      || caches.match(OFFLINE);
  }
}
