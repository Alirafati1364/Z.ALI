#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""کدال-پروکسی — واسطهٔ محلیِ رایگان برای فایلِ «بازدهی همهٔ نمادها» (نسخهٔ ۱۰۱)
════════════════════════════════════════════════════════════════════════════
کدال (codal.ir) به IPهایِ خارج از ایران پاسخ نمی‌دهد؛ این اسکریپتِ کوچک روی همان
کامپیوترِ تو اجرا می‌شود (IP ایران) و درخواست‌های فایل HTML را به کدال می‌رساند.
هیچ کلیدِ API و هیچ هزینه‌ای در کار نیست — فقط یک واسطهٔ ساده با کشِ محلی.

اجرا:
    python codal-proxy.py
بعد در فایل HTML، بخشِ ۲ (تحلیلِ بنیادی) → دکمهٔ «آزمونِ واسطه» → باید سبز شود.
برای استخراجِ گروهیِ همهٔ ۸۷۶ نماد به‌جای مرورگر از codal_extract.py استفاده کن.

تنظیمات (متغیرِ محیطی، اختیاری):
    CZ_PORT=8787            پورتِ واسطه (فایل HTML روی همین پورت گوش می‌دهد)
    CZ_INTERVAL=1.8         فاصلهٔ مؤدبانه بین دو درخواست به کدال (ثانیه)
    CZ_UPSTREAM=...         جایگزینِ پایهٔ کدال — فقط برای تست (سرِ ماک)
"""
import os, re, sys, json, time, hashlib, gzip, io
import urllib.request, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock

PORT = int(os.environ.get('CZ_PORT', '8787'))
INTERVAL = float(os.environ.get('CZ_INTERVAL', '1.8'))
UPSTREAM = os.environ.get('CZ_UPSTREAM', '').rstrip('/')
VERSION = 1

ALLOW = ('search.codal.ir', 'www.codal.ir', 'codal.ir')
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.codal_cache')
CACHE_TTL = 24 * 3600          # اطلاعیه‌های منتشرشده تغییر نمی‌کنند؛ پاسخِ جستجو هم یک روز
try:
    os.makedirs(CACHE_DIR, exist_ok=True)
except Exception:
    CACHE_DIR = None

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')
PAGE_HEADERS = {
    'User-Agent': UA,
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'fa-IR,fa;q=0.9,en;q=0.8',
    'Upgrade-Insecure-Requests': '1',
}
API_HEADERS = {
    'User-Agent': UA,
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'fa-IR,fa;q=0.9,en;q=0.8',
    'Referer': 'https://www.codal.ir/',
    'Origin': 'https://www.codal.ir',
}

_last_req = [0.0]
_lock = Lock()


def polite_wait():
    """فاصلهٔ مؤدبانه بین درخواست‌ها — همان ادبِ اسکرپرهایِ شناخته‌شدهٔ کدال (حدود ۲ ثانیه)"""
    with _lock:
        gap = INTERVAL - (time.time() - _last_req[0])
        if gap > 0:
            time.sleep(gap)
        _last_req[0] = time.time()


def cache_get(key):
    if not CACHE_DIR:
        return None
    p = os.path.join(CACHE_DIR, hashlib.sha1(key.encode('utf-8')).hexdigest() + '.txt')
    try:
        st = os.stat(p)
        if time.time() - st.st_mtime > CACHE_TTL:
            return None
        with open(p, 'rb') as f:
            return f.read().decode('utf-8', 'replace')
    except OSError:
        return None


def cache_put(key, body):
    if not CACHE_DIR:
        return
    p = os.path.join(CACHE_DIR, hashlib.sha1(key.encode('utf-8')).hexdigest() + '.txt')
    try:
        with open(p, 'wb') as f:
            f.write(body.encode('utf-8', 'replace'))
    except OSError:
        pass


def upstream_get(url, fresh=False):
    key = url
    if not fresh:
        hit = cache_get(key)
        if hit is not None:
            return 200, hit, True
    u = urllib.parse.urlsplit(url)
    if UPSTREAM:
        url = UPSTREAM + u.path + (('?' + u.query) if u.query else '')
    headers = dict(API_HEADERS if '/api/' in u.path else PAGE_HEADERS)
    if UPSTREAM:
        headers.pop('Referer', None); headers.pop('Origin', None)
    req = urllib.request.Request(url, headers=headers)
    polite_wait()
    code, body = 502, ''
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = r.read()
                if r.headers.get('Content-Encoding') == 'gzip':
                    try:
                        data = gzip.GzipFile(fileobj=io.BytesIO(data)).read()
                    except Exception:
                        pass
                body = data.decode('utf-8', 'replace')
                code = r.status
                break
        except urllib.error.HTTPError as e:
            code = e.code
            try:
                body = e.read().decode('utf-8', 'replace')
            except Exception:
                body = json.dumps({'czError': 'HTTP %d' % e.code}, ensure_ascii=False)
            if e.code in (429, 403):
                return code, json.dumps({'czError': 'کدال دسترسی را محدود کرده (HTTP %d) — چند دقیقه صبر کن' % e.code}, ensure_ascii=False), False
            if attempt == 0:
                time.sleep(2)
                continue
        except Exception as e:
            code = 502
            body = json.dumps({'czError': 'اتصال به کدال نشد: %s' % e}, ensure_ascii=False)
            if attempt == 0:
                time.sleep(2)
                continue
    if not fresh and 200 <= code < 300:
        cache_put(key, body)
    return code, body, False


class Handler(BaseHTTPRequestHandler):
    def _cors(self, code=200, ctype='application/json; charset=utf-8'):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', '*')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        try:
            if u.path == '/ping':
                self._cors()
                self.wfile.write(json.dumps({'ok': True, 'v': VERSION, 'interval': INTERVAL}, ensure_ascii=False).encode('utf-8'))
                return
            if u.path == '/fetch':
                qs = urllib.parse.parse_qs(u.query)
                target = (qs.get('url') or [''])[0]
                fresh = (qs.get('fresh') or ['0'])[0] == '1'
                tu = urllib.parse.urlsplit(target)
                if tu.scheme not in ('http', 'https') or tu.hostname not in ALLOW:
                    self._cors(400)
                    self.wfile.write(json.dumps({'czError': 'فقط دامنه‌های کدال مجازند'}, ensure_ascii=False).encode('utf-8'))
                    return
                code, body, hit = upstream_get(target, fresh)
                self._cors(code, 'application/json; charset=utf-8' if '/api/' in tu.path else 'text/html; charset=utf-8')
                self.wfile.write(body.encode('utf-8', 'replace'))
                return
            self._cors(404)
            self.wfile.write(b'not found')
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                self._cors(500)
                self.wfile.write(json.dumps({'czError': str(e)}, ensure_ascii=False).encode('utf-8'))
            except Exception:
                pass

    def log_message(self, fmt, *args):
        sys.stdout.write('· %s\n' % (fmt % args))
        sys.stdout.flush()


def main():
    print('کدال-پروکسی v%d — http://127.0.0.1:%d  (فاصلهٔ درخواست‌ها %.1fs، کش: %s)' % (
        VERSION, PORT, INTERVAL, CACHE_DIR or 'خاموش'))
    print('این پنجره را باز نگه دار؛ فایلِ HTML را باز کن و در بخشِ ۲ «آزمونِ واسطه» را بزن. توقف: Ctrl+C')
    srv = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\nخاموش شد.')


if __name__ == '__main__':
    main()
