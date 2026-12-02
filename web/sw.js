/* PhoneController - service worker.
   Permite instalar el panel como app y muestra la ultima version guardada si el PC no responde.
   La API nunca se guarda en cache. */
const CACHE = "pc-shell-v3";
const SHELL = ["/", "/app.css", "/app.js", "/widgets.js", "/icons.js", "/i18n.js", "/lang-en.js", "/manifest.webmanifest", "/icon-192.png", "/icon-512.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).catch(() => undefined));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname === "/settings" || url.pathname.startsWith("/settings.")) return;
  const key = event.request.mode === "navigate" ? "/" : url.pathname;
  // Red primero (siempre la version mas nueva); cache solo si el PC no responde
  event.respondWith(
    fetch(event.request).then((res) => {
      if (res.ok && SHELL.includes(key)) {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(key, copy)).catch(() => undefined);
      }
      return res;
    }).catch(() => caches.match(key).then((hit) => hit || Response.error()))
  );
});
