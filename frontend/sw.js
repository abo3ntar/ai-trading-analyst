/* Network-first for the app shell: a deploy must never be masked by a cached
   bundle. The cache is only the offline fallback. */
const CACHE = "ata-v3";
const SHELL = ["/", "/vendor/lightweight-charts.js", "/manifest.webmanifest", "/icons/icon-192.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET") return;
  if (url.pathname.startsWith("/api/")) {
    e.respondWith(fetch(e.request).catch(() => new Response(
      JSON.stringify({ error: true, message_ar: "مفيش اتصال بالإنترنت" }),
      { headers: { "Content-Type": "application/json" } })));
    return;
  }
  const isShell = e.request.mode === "navigate" || url.pathname === "/" || url.pathname.endsWith(".html");
  if (isShell) {
    e.respondWith(fetch(e.request, { cache: "no-store" }).catch(() => caches.match("/")));
    return;
  }
  e.respondWith(fetch(e.request).then((res) => {
    const copy = res.clone();
    caches.open(CACHE).then((c) => c.put(e.request, copy)).catch(() => {});
    return res;
  }).catch(() => caches.match(e.request).then((hit) => hit || caches.match("/index.html"))));
});
