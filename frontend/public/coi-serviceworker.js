/*! coi-serviceworker v0.1.7 - Guido Zuidhof, licensed under MIT */
// This service worker intercepts all requests and adds COOP/COEP headers
// to enable SharedArrayBuffer (required for FFmpeg WASM).
if (typeof window === 'undefined') {
  self.addEventListener("install", () => self.skipWaiting());
  self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
  self.addEventListener("fetch", (e) => {
    if (e.request.cache === "only-if-cached" && e.request.mode !== "same-origin") return;
    e.respondWith(
      fetch(e.request).then((r) => {
        if (r.status === 0) return r;
        const headers = new Headers(r.headers);
        headers.set("Cross-Origin-Embedder-Policy", "credentialless");
        headers.set("Cross-Origin-Resource-Policy", "cross-origin");
        return new Response(r.body, { status: r.status, statusText: r.statusText, headers });
      }).catch((err) => console.error(err))
    );
  });
} else {
  (async () => {
    if (window.crossOriginIsolated !== false) return;
    const registration = await navigator.serviceWorker.register(window.document.currentScript.src);
    if (registration.active && !navigator.serviceWorker.controller) {
      window.location.reload();
    }
  })();
}