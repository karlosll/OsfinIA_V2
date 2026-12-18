// Service worker de Osfin: caché de archivos estáticos y página sin conexión.
// Nunca guarda en caché páginas con datos financieros.
const CACHE = "osfin-v1";
const ASSETS = ["/static/css/app.css", "/static/js/app.js", "/static/js/htmx.min.js", "/static/img/logo-mark.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(ASSETS)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))));
  self.clients.claim();
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/static/")) {
    e.respondWith(caches.match(e.request).then((r) => r || fetch(e.request)));
    return;
  }
  if (e.request.mode === "navigate") {
    e.respondWith(fetch(e.request).catch(() => new Response(
      "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>" +
      "<body style='background:#0B0C10;color:#EDEEF2;font-family:sans-serif;display:grid;place-items:center;height:100vh;text-align:center'>" +
      "<div><h1>Sin conexión</h1><p>Revisa tu internet. También puedes registrar tus gastos por WhatsApp.</p></div>",
      { headers: { "Content-Type": "text/html; charset=utf-8" } })));
  }
});
