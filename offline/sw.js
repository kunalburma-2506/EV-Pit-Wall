// sw.js - the "service worker": a tiny script the browser keeps for this site.
// It saves ONE page (offline.html). When the site can't be reached, the browser
// shows that page. Nothing else is saved, so nothing else works offline.
const CACHE = "ev-pit-wall-offline-v3";
const OFFLINE_PAGE = "/offline.html";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.add(OFFLINE_PAGE)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  // Remove old versions of the saved page.
  event.waitUntil(caches.keys().then((keys) =>
    Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))));
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  // Only page loads are handled; everything else goes to the network as normal.
  if (event.request.mode !== "navigate") return;
  event.respondWith(fetch(event.request).catch(() => caches.match(OFFLINE_PAGE)));
});
