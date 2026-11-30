// Service worker Lewo: strony najpierw z sieci (zawsze aktualny stan prawa), a bez sieci z pamięci podręcznej;
// pliki /assets/ (wersjonowane parametrem ?v=) z pamięci podręcznej. Zapytania do /api/ i innych domen pomijamy.
const PAGES = "lewo-strony-v1";
const ASSETS = "lewo-pliki-v1";
const MAX_PAGES = 150;

self.addEventListener("install", (e) => {
  self.skipWaiting();
  e.waitUntil(caches.open(PAGES).then((c) => c.addAll(["/", "/ustawy"]).catch(() => {})));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== PAGES && k !== ASSETS).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

async function trim(cache) {
  const keys = await cache.keys();
  for (let i = 0; i < keys.length - MAX_PAGES; i++) await cache.delete(keys[i]);
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api/")) return;
  if (url.pathname.startsWith("/assets/")) {
    e.respondWith(caches.open(ASSETS).then(async (c) => {
      const hit = await c.match(req);
      if (hit) return hit;
      const res = await fetch(req);
      if (res.ok) c.put(req, res.clone());
      return res;
    }));
    return;
  }
  if (req.mode === "navigate" || (req.headers.get("accept") || "").includes("text/html")) {
    e.respondWith((async () => {
      const c = await caches.open(PAGES);
      try {
        const res = await fetch(req);
        if (res.ok) { c.put(req, res.clone()); trim(c); }
        return res;
      } catch (err) {
        return (await c.match(req)) || (await c.match("/")) || Response.error();
      }
    })());
  }
});
