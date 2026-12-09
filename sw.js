/* سرویس‌ورکر «میز کار علی رأفتی» — کار آفلاین و اطلاع نسخهٔ جدید
   فقط درخواست‌های همین دامنه را می‌گیرد؛ APIها و فاویکون‌های بیرونی مستقیم رد می‌شوند */
var CACHE = 'mezkar-ali-v53';
var ASSETS = [
  './',
  './index.html',
  './manifest.webmanifest',
  './icon-192.png',
  './icon-512.png',
  './icon-maskable-512.png',
  './apple-touch-icon.png'
];

self.addEventListener('install', function (e) {
  e.waitUntil(
    caches.open(CACHE).then(function (c) {
      /* هر فایل جداگانه؛ اگر یکی نبود، بقیهٔ کش خراب نمی‌شود */
      return Promise.all(ASSETS.map(function (u) {
        return c.add(new Request(u, { cache: 'reload' })).catch(function () {});
      }));
    }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (e) {
  e.waitUntil(
    caches.keys().then(function (keys) {
      var old = keys.filter(function (k) { return k !== CACHE; });
      return Promise.all(old.map(function (k) { return caches.delete(k); })).then(function () {
        return old.length > 0;   /* فقط وقتی نسخهٔ قبلی وجود داشت، «به‌روزرسانی» اعلام شود */
      });
    }).then(function (updated) {
      return self.clients.claim().then(function () {
        if (!updated) return;
        return self.clients.matchAll({ includeUncontrolled: true }).then(function (cs) {
          cs.forEach(function (c) { c.postMessage({ type: 'updated' }); });
        });
      });
    })
  );
});

self.addEventListener('fetch', function (e) {
  if (e.request.method !== 'GET') return;
  var url = new URL(e.request.url);
  if (url.origin !== location.origin) return;   /* API و فاویکون‌های بیرونی: بدون دخالت */

  /* صفحهٔ اصلی: اول شبکه تا برنامهٔ نصب‌شده همیشه تازه‌ترین نسخه را ببیند (قبلاً کش اول بود و
     نسخهٔ قدیمی یک باز شدن عقب می‌ماند)؛ هر پاسخ تازه در پس‌زمینه کش می‌شود و اگر اینترنت نبود،
     همان نسخهٔ کش‌شدهٔ آخر باز می‌شود تا برنامه همیشه آفلاین هم کار کند */
  var basePath = new URL(self.registration.scope).pathname;
  if (url.pathname === basePath || url.pathname === basePath + 'index.html') {
    e.respondWith(
      fetch(e.request).then(function (r) {
        if (r && r.ok) {
          var cp = r.clone();
          e.waitUntil(caches.open(CACHE).then(function (c) { return c.put('./index.html', cp); }).catch(function () {}));
        }
        return r;
      }).catch(function () {
        return caches.match('./index.html').then(function (c) { return c || Response.error(); });
      })
    );
    return;
  }

  /* بقیهٔ فایل‌های همین دامنه: اول کش، بعد شبکه */
  e.respondWith(
    caches.match(e.request).then(function (r) {
      if (r) return r;
      return fetch(e.request).then(function (resp) {
        if (resp.ok) {
          var cp = resp.clone();
          caches.open(CACHE).then(function (c) { c.put(e.request, cp); });
        }
        return resp;
      });
    })
  );
});
