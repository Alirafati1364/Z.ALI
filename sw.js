/* سرویس‌ورکر «میز کار علی رأفتی» — کار آفلاین و اطلاع نسخهٔ جدید
   فقط درخواست‌های همین دامنه را می‌گیرد؛ APIها و فاویکون‌های بیرونی مستقیم رد می‌شوند */
var CACHE = 'mezkar-ali-v103';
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

/* مسابقه با زمان‌سنج: اگر p تا ms جواب نداد (یا خطا خورد) null برمی‌گرداند؛
   خودِ p رها می‌شود تا در پس‌زمینه به کارش ادامه دهد (نتیجه‌اش بعداً در کش می‌نشیند) */
function raceTimeout(p, ms) {
  return new Promise(function (res) {
    var fin = false;
    var t = setTimeout(function () { if (!fin) { fin = true; res(null); } }, ms);
    p.then(function (v) { if (!fin) { fin = true; clearTimeout(t); res(v); } },
           function () { if (!fin) { fin = true; clearTimeout(t); res(null); } });
  });
}

self.addEventListener('fetch', function (e) {
  if (e.request.method !== 'GET') return;
  var url = new URL(e.request.url);
  if (url.origin !== location.origin) return;   /* API و فاویکون‌های بیرونی: بدون دخالت */

  /* صفحهٔ اصلی — مسابقهٔ شبکه و کش برای باز شدنِ همیشه‌سریع:
     اگر شبکه تا ۲ ثانیه جواب بدهد، همیشه تازه‌ترین نسخه باز می‌شود (هر پاسخ تازه همان‌جا کش می‌شود)؛
     وگرنه فوراً از نسخهٔ کش‌شدهٔ آخر باز می‌شود و درخواستِ شبکه در پس‌زمینه ادامه می‌یابد تا کش
     برای باز شدنِ بعدی تازه شود. قبلاً «اول شبکه» بود و روی اینترنتِ کند یا قطع، مرورگر تا
     تایم‌اوتِ ۲۰-۳۰ ثانیه‌ای منتظر می‌ماند — همان دلیلِ باز شدنِ کُندِ برنامهٔ نصب‌شده */
  var basePath = new URL(self.registration.scope).pathname;
  if (url.pathname === basePath || url.pathname === basePath + 'index.html') {
    var netP = fetch(e.request).then(function (r) {
      if (r && r.ok) {
        var cp = r.clone();
        e.waitUntil(caches.open(CACHE).then(function (c) { return c.put('./index.html', cp); }).catch(function () {}));
      }
      return r;
    });
    e.respondWith(
      raceTimeout(netP, 2000).then(function (r) {
        if (r && r.ok) return r;                              /* شبکه سریع بود: تازه‌ترین نسخه */
        return caches.match('./index.html').then(function (c) {
          if (c) {
            e.waitUntil(netP.catch(function () {}));          /* تازه‌سازی بی‌صدا برای باز شدن بعدی */
            return c;                                         /* شبکه کُند/قطع: باز شدن فوری از کش */
          }
          return netP.catch(function () { return Response.error(); });   /* کش خالی: اولین نصب */
        });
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
