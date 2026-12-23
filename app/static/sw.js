const VERSION = "lire-28";
const COVERS = "lire-covers-1";
const COVER_LIMIT = 400;
const SHELL = [
  "/",
  "/static/app.css?v=28",
  "/static/books.css?v=28",
  "/static/features.css?v=28",
  "/static/import.css?v=28",
  "/static/magazines.css?v=28",
  "/static/manual-import.css?v=28",
  "/static/ops.css?v=28",
  "/static/servarr.css?v=28",
  "/static/shelf.css?v=28",
  "/static/activity-tabs.js?v=28",
  "/static/app.js?v=28",
  "/static/books-i18n.js?v=28",
  "/static/books.js?v=28",
  "/static/dl-card.js?v=28",
  "/static/features.js?v=28",
  "/static/i18n.js?v=28",
  "/static/import-i18n.js?v=28",
  "/static/import.js?v=28",
  "/static/kinds.js?v=28",
  "/static/magazines-i18n.js?v=28",
  "/static/magazines.js?v=28",
  "/static/manual-import-i18n.js?v=28",
  "/static/manual-import.js?v=28",
  "/static/nav.js?v=28",
  "/static/ops-activity.js?v=28",
  "/static/ops-connect.js?v=28",
  "/static/ops-core.js?v=28",
  "/static/ops-i18n.js?v=28",
  "/static/ops-search.js?v=28",
  "/static/ops-settings.js?v=28",
  "/static/ops-system.js?v=28",
  "/static/ops.js?v=28",
  "/static/pop.js?v=28",
  "/static/rayon.js?v=28",
  "/static/servarr-i18n.js?v=28",
  "/static/servarr.js?v=28",
  "/static/settings-frame.js?v=28",
  "/static/shelf-i18n.js?v=28",
  "/static/shelf.js?v=28",
  "/static/fonts/archivo-latin-standard-normal.woff2",
  "/static/fonts/archivo-latin-ext-standard-normal.woff2",
  "/static/icon-180.png",
  "/static/icon-192.png",
  "/static/icon-512.png",
  "/static/icon-maskable-512.png",
  "/manifest.webmanifest",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(VERSION).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== VERSION && key !== COVERS).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

/** Keep the cover cache bounded: drop the oldest entries past the limit. */
async function trim(cache) {
  const keys = await cache.keys();
  await Promise.all(keys.slice(0, Math.max(0, keys.length - COVER_LIMIT)).map((key) => cache.delete(key)));
}

/* Covers are versioned in their URL (?v=...), so a cached copy never goes stale: cache first. */
function coverFirst(request) {
  return caches.open(COVERS).then((cache) => cache.match(request).then((hit) => hit || fetch(request).then((response) => {
    if (response.ok) cache.put(request, response.clone()).then(() => trim(cache));
    return response;
  })));
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  // AniList artwork is cross-origin (the worker's CSP only connects to 'self'): the HTTP cache keeps it for a month.
  if (url.origin !== self.location.origin) return;
  // Spines and lights cut from the covers (?s=) are many and tiny: the HTTP cache keeps them, not the 400 places here.
  if (url.searchParams.has("s") && url.pathname.startsWith("/api/cover/")) return;
  if (url.pathname.startsWith("/api/picks/cover/") || (url.pathname.startsWith("/api/cover/") && url.searchParams.get("v") && url.searchParams.get("v") !== "none")) {
    event.respondWith(coverFirst(request));
    return;
  }
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/kavita") || url.pathname.startsWith("/komga")) return;

  // Injected by the proxy into the readers' pages: always the server's copy (no-cache), never one kept here.
  if (["/static/kavita-overlay.js", "/static/kavita-overlay.css", "/static/reader-next.js"].includes(url.pathname)) return;
  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.match(request).then((hit) => hit || fetch(request).then((response) => {
        if (response.ok) {
          const copy = response.clone();
          caches.open(VERSION).then((cache) => cache.put(request, copy));
        }
        return response;
      })),
    );
    return;
  }

  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request)
        .then((response) => {
          const copy = response.clone();
          caches.open(VERSION).then((cache) => cache.put("/", copy));
          return response;
        })
        .catch(() => caches.match("/")),
    );
  }
});
