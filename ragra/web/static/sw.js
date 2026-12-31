/* Ragra service worker: makes the app installable and shows push alerts while the app is closed,
   and shows a clear page when there is no internet. Nothing else is kept on the device. */
var CACHE = "ragra-offline-1", OFFLINE = "/static/offline.html";

self.addEventListener("install", function (event) {
  self.skipWaiting();
  event.waitUntil(caches.open(CACHE).then(function (cache) {
    return cache.add(new Request(OFFLINE, { cache: "reload" }));
  }).catch(function () {}));   // alerts must still work if this file could not be fetched
});
self.addEventListener("activate", function (event) {
  event.waitUntil(Promise.all([
    self.clients.claim(),
    // Lets the page request start at once instead of waiting for this worker to wake up.
    self.registration.navigationPreload ? self.registration.navigationPreload.enable() : null,
    caches.keys().then(function (names) {
      return Promise.all(names.filter(function (n) { return n !== CACHE; }).map(function (n) { return caches.delete(n); }));
    }),
  ]));
});
// Only opening a page is handled, and pages always come from the network.
self.addEventListener("fetch", function (event) {
  if (event.request.mode !== "navigate" || event.request.method !== "GET") return;
  event.respondWith(Promise.resolve(event.preloadResponse).then(function (early) {
    return early || fetch(event.request);
  }).catch(function () {
    return caches.match(OFFLINE).then(function (page) { return page || Response.error(); });
  }));
});

self.addEventListener("push", function (event) {
  var data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = { body: event.data ? event.data.text() : "" }; }
  var title = data.title || "Ragra";
  event.waitUntil(self.registration.showNotification(title, {
    body: data.body || "You have a new update.",
    icon: "/static/icons/icon-192.png?v=5",
    badge: "/static/icons/badge-96.png",
    data: { url: data.url || "/chat" },
    tag: data.tag || undefined,
  }));
});

self.addEventListener("notificationclick", function (event) {
  event.notification.close();
  var target = (event.notification.data && event.notification.data.url) || "/chat";
  event.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(function (list) {
    for (var i = 0; i < list.length; i++) {
      if ("focus" in list[i]) { list[i].navigate(target); return list[i].focus(); }
    }
    return self.clients.openWindow(target);
  }));
});
