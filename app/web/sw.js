// Keeps the clock page on the phone, so it opens without internet. Answers from /api/ are never kept here.
const KEEP = "attendance-1", FILES = ["/", "/style.css", "/clock.js", "/dom.js", "/icon.svg", "/app.webmanifest"];
self.addEventListener("install", (e) => e.waitUntil(caches.open(KEEP).then((c) => c.addAll(FILES)).then(() => self.skipWaiting())));
self.addEventListener("activate", (e) => e.waitUntil(caches.keys().then((all) => Promise.all(all.filter((k) => k !== KEEP).map((k) => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener("fetch", (e) => {
  const path = new URL(e.request.url).pathname;
  if (e.request.method !== "GET" || !FILES.includes(path)) return;
  e.respondWith((async () => {
    const c = await caches.open(KEEP);
    try {
      const r = await fetch(e.request, { signal: AbortSignal.timeout(4000) });
      if (r.ok) await c.put(path, r.clone());
      return r;
    } catch { return (await c.match(path)) ?? Response.error(); }
  })());
});
