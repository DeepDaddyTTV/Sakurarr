// Keeps one small page on the device, for when Sakurarr cannot be reached.
// Everything else always comes from the server, so nothing here can be out of date.

const CACHE = "sakurarr-offline";
const PAGE = "/static/offline.html";
const FILES = [PAGE, "/static/styles.css", "/static/fonts/inter.woff2", "/static/js/offline.js", "/static/js/pose.js"];
// What a proxy answers while the server behind it is down. Cloudflare uses 520 to 530.
const isDown = (response) => [502, 503, 504].includes(response.status) || (response.status >= 520 && response.status <= 530);

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(FILES)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

async function answer(request, saved) {
  try {
    const response = await fetch(request);
    if (!isDown(response)) {
      if (saved !== PAGE && response.ok) {
        const copy = response.clone();
        void caches.open(CACHE).then((cache) => cache.put(saved, copy));
      }
      return response;
    }
    return (await caches.match(saved)) || response;
  } catch (error) {
    const kept = await caches.match(saved);
    if (kept) return kept;
    throw error;
  }
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const { origin, pathname } = new URL(request.url);
  if (request.method !== "GET" || origin !== location.origin) return;
  if (request.mode === "navigate" && ["/", "/login"].includes(pathname)) event.respondWith(answer(request, PAGE));
  else if (FILES.includes(pathname)) event.respondWith(answer(request, pathname));
});
