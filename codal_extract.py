#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""کدال-استخراج — ابزارِ همراهِ فایلِ «بازدهی همهٔ نمادها» (نسخهٔ ۱۰۱)
════════════════════════════════════════════════════════════════════════════
استخراجِ گروهیِ شاخص‌های بنیادی از صورت‌های مالیِ رسمیِ کدال برای همهٔ نمادهای فایل.
رایگان و بدونِ کلید — فقط از API عمومیِ خودِ کدال استفاده می‌کند (همان که سایتِ کدال صدا می‌زند).
خروجی: codal-extract.json → در فایل HTML بخشِ ۲ دکمهٔ «بارگذاریِ فایلِ استخراج».

اجرا (روی کامپیوترِ داخلِ ایران):
    python codal_extract.py --html bazdehi-hame-namadha.html
    python codal_extract.py --symbols فولاد,فملی        ← تستِ سریع
    python codal_extract.py --fast                      ← فاصلهٔ ۱٫۱ ثانیه (تندتر ولی پرریسک‌تر)
    python codal_extract.py --report                    ← در پایان جدولِ CSV هم می‌سازد
استخراج از نقطهٔ توقف ادامه می‌یابد: هر بار اجرا، اطلاعیه‌هایِ پردازش‌شده در codal_sweep.json و
codal-extract-partial.json ذخیره می‌شوند و دوباره دانلود نمی‌شوند.
"""
import os, re, sys, json, gzip, time, random, argparse, io
import urllib.request, urllib.parse, urllib.error

BASE_API = 'https://search.codal.ir/api/search/v2/q'
BASE_WWW = 'https://www.codal.ir'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')
API_HEADERS = {'User-Agent': UA, 'Accept': 'application/json, text/plain, */*',
               'Accept-Language': 'fa-IR,fa;q=0.9,en;q=0.8',
               'Referer': 'https://www.codal.ir/', 'Origin': 'https://www.codal.ir'}
PAGE_HEADERS = {'User-Agent': UA, 'Accept': 'text/html,application/xhtml+xml,*/*;q=0.8',
                'Accept-Language': 'fa-IR,fa;q=0.9,en;q=0.8', 'Upgrade-Insecure-Requests': '1'}
QFLAGS = ('Audited=true&AuditorRef=-1&Category=1&Childs=true&CompanyState=-1&CompanyType=-1'
          '&Consolidatable=true&IsNotAudited=false&Length=-1&LetterType=6&Mains=true&NotAudited=true'
          '&NotConsolidatable=true&Publisher=false&ReportingType=-1&TracingNo=-1&search=true')

DMAP = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '0123456789' * 2)


def nz(s):
    s = str(s or '')
    s = re.sub(r'[\u200e\u200f\u200d\u202a-\u202e]', '', s)
    s = s.replace('\u200c', ' ')
    s = s.replace('ي', 'ی').replace('ى', 'ی').replace('ك', 'ک').replace('أ', 'ا').replace('إ', 'ا').replace('ة', 'ه')
    return re.sub(r'\s+', ' ', s).strip()


def fold(s):
    return str(s or '').translate(DMAP)


def key_of(s):
    return nz(fold(s)).lower()


def to_num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return v if v == v else None
    s = nz(fold(v)).replace(',', '').replace('٬', '').replace('\u00a0', '').replace(' ', '')
    if not s or s in ('--', '-', '—'):
        return None
    neg = False
    if s.startswith('(') and s.endswith(')'):
        neg, s = True, s[1:-1]
    if '٪' in s or '%' in s:
        return None
    try:
        n = float(s)
    except ValueError:
        return None
    return -n if neg else n


def extract_datasource(html):
    i = html.find('var datasource = ')
    if i < 0:
        return None
    j = html.find('{', i)
    if j < 0:
        return None
    depth = 0; k = j; in_str = False; esc = False
    while k < len(html):
        c = html[k]
        if in_str:
            if esc:
                esc = False
            elif c == '\\':
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if not depth:
                break
        k += 1
    if depth:
        return None
    try:
        ds = json.loads(html[j:k + 1])
    except ValueError:
        return None
    out = {'ds': ds, 'unitNote': '', 'unit': 'mmr', 'sheets': []}
    m1 = re.search(r'id="ctl00_pPriceNote"[^>]*>([^<]*)<', html)
    if m1:
        out['unitNote'] = nz(m1.group(1))
        if 'میلیون ریال' in out['unitNote']:
            out['unit'] = 'mmr'
        elif 'میلیارد ریال' in out['unitNote']:
            out['unit'] = 'bmr'
        elif 'میلیون' not in out['unitNote']:
            out['unit'] = 'rr'
    m2 = re.search(r'name="ctl00\$ddlTable"[^>]*>(.*?)</select>', html, re.S)
    if m2:
        for v, n_ in re.findall(r'<option[^>]*value="(-?\d+)"[^>]*>([^<]*)', m2.group(1)):
            out['sheets'].append({'id': v, 'name': nz(n_)})
    return out


def sheet_tables(ds):
    out = []
    for sh in ds.get('sheets') or []:
        for t in sh.get('tables') or []:
            by_row = {}
            for c in t.get('cells') or []:
                by_row.setdefault(c.get('rowSequence') or 0, []).append(c)
            rows = []
            for rk in sorted(by_row):
                row = sorted(by_row[rk], key=lambda c: c.get('columnSequence') or 0)
                if not any(c.get('isVisible', True) for c in row):
                    continue
                rows.append(['' if c.get('value') is None else str(c.get('value')) for c in row])
            out.append({'title': nz(t.get('title_Fa') or sh.get('title_Fa') or ''), 'rows': rows})
    return out


DATERE = re.compile(r'(\d{4})/(\d{2})/(\d{2})')


def col_dates(t):
    best, best_n = None, -1
    for row in t['rows'][:4]:
        dates = []
        for cell in row:
            m = DATERE.search(str(cell))
            dates.append(m.group(0) if m else None)
        n = sum(1 for d in dates if d)
        if n > best_n:
            best_n, best = n, dates
    return best or []


def months_of(d):
    m = DATERE.match(str(d or ''))
    if not m:
        return None
    return int(m.group(1)) * 12 + int(m.group(2)) + int(m.group(3)) / 31.0


def row_pick(t, ri, want_date):
    if ri is None or ri < 0 or want_date is None:
        return None
    dates = t['_dates']
    row = t['rows'][ri]
    for ci in range(1, min(len(row), len(dates))):
        if dates[ci] == want_date:
            return to_num(row[ci])
    return None


def find_row(t, test, want_date=None):
    idx = -1
    for ri, row in enumerate(t['rows']):
        label = key_of(row[0])
        if not label or not test(label):
            continue
        if want_date is not None and row_pick(t, ri, want_date) is None:
            continue
        idx = ri
    return idx


def sheet_kind(title):
    s = key_of(title)
    if 'جریان' in s and 'نقد' in s:
        return 'cf'
    if 'وضعیت مالی' in s or 'تراز' in s:
        return 'bs'
    if 'سود و زیان' in s and 'جامع' not in s:
        return 'is'
    return None


def rev_test(l):
    if 'بهای تمام شده' in l:
        return False
    if 'سایر درآمد' in l or 'غیرعملیاتی' in l:
        return False
    return ('درآمد' in l and 'عملیات' in l) or 'درآمد حاصل از فروش' in l or 'فروش و ارائه خدمات' in l


def np_test(l):
    if 'سود' not in l or 'خالص' not in l or 'ناخالص' in l:
        return False
    return not any(w in l for w in ('هر سهم', 'انباشته', 'متوقف', 'پایه', 'تداوم', 'جامع', 'تفصیلی'))


def ocf_test(l):
    if 'عملیات' not in l:
        return False
    if 'نقد' not in l and 'جریان' not in l:
        return False
    return not any(w in l for w in ('سرمایه گذاری', 'تامین', 'مالیات', 'تسویه'))


def ta_test(l):
    return 'جمع دارایی' in l and 'جاری' not in l and 'غیرجاری' not in l and 'غیر جاری' not in l


def tl_test(l):
    return ('جمع بدهی' in l and 'جاری' not in l and 'غیرجاری' not in l and 'غیر جاری' not in l and 'مالکانه' not in l)


def eq_test(l):
    return 'حقوق مالکانه' in l and 'جمع' in l and 'بدهی' not in l


def letter_records(html):
    ex = extract_datasource(html)
    if not ex:
        return None
    ds = ex['ds']
    cur = ds.get('periodEndToDate')
    meta = {'tracingNo': ds.get('tracingNo'), 'unit': ex['unit'],
            'period': ds.get('period'), 'periodEnd': cur, 'audited': bool(ds.get('isAudited'))}
    kind = 'a' if meta['period'] == 12 else 'i'
    tables = sheet_tables(ds)
    dates_all = sorted({d for t in tables for d in (t.setdefault('_dates', col_dates(t)) or []) if d and d != cur})
    annual = dates_all[-1] if dates_all else None
    rec = {'d': cur, 'rev': None, 'np': None, 'ocf': None, 'ta': None, 'tl': None, 'eq': None, 'aud': meta['audited'], 'k': kind}
    rec_a = {'d': annual, 'rev': None, 'np': None, 'ocf': None, 'ta': None, 'tl': None, 'eq': None, 'aud': True, 'k': 'a'} if annual else None
    kk = None
    for t in tables:
        if not kk:
            kk = sheet_kind(t['title'])
    for t in tables:
        tk = sheet_kind(t['title']) or kk
        if not tk:
            continue
        if tk == 'is':
            ri = find_row(t, rev_test, cur)
            if ri >= 0:
                rec['rev'] = row_pick(t, ri, cur)
                if rec_a:
                    rec_a['rev'] = row_pick(t, ri, annual)
            rn = find_row(t, np_test, cur)
            if rn >= 0:
                rec['np'] = row_pick(t, rn, cur)
                if rec_a:
                    rec_a['np'] = row_pick(t, rn, annual)
        elif tk == 'bs':
            for key, tst in (('ta', ta_test), ('tl', tl_test), ('eq', eq_test)):
                ri = find_row(t, tst, cur)
                if ri >= 0:
                    rec[key] = row_pick(t, ri, cur)
                    if rec_a:
                        rec_a[key] = row_pick(t, ri, annual)
            if rec['ta'] is None:
                r1 = find_row(t, lambda l: 'جمع دارایی' in l and 'جاری' in l and 'غیر' not in l)
                r2 = find_row(t, lambda l: 'جمع دارایی' in l and 'غیر' in l)
                if r1 >= 0 and r2 >= 0:
                    v1, v2 = row_pick(t, r1, cur), row_pick(t, r2, cur)
                    if v1 is not None and v2 is not None:
                        rec['ta'] = v1 + v2
            if rec['tl'] is None and rec['ta'] is not None and rec['eq'] is not None and rec['ta'] - rec['eq'] >= 0:
                rec['tl'] = rec['ta'] - rec['eq']
        elif tk == 'cf':
            ro = find_row(t, ocf_test, cur)
            if ro >= 0:
                rec['ocf'] = row_pick(t, ro, cur)
                if rec_a:
                    rec_a['ocf'] = row_pick(t, ro, annual)
    def to_mmr(v, unit):
        if v is None:
            return None
        if unit == 'bmr':
            return v * 1000
        if unit == 'rr':
            return v / 1e6
        return v
    recs = []
    for r in (rec, rec_a):
        if not r or not r['d']:
            continue
        if all(r[f] is None for f in ('rev', 'np', 'ocf', 'ta')):
            continue
        for f in ('rev', 'np', 'ocf', 'ta', 'tl', 'eq'):
            r[f] = to_mmr(r[f], ex['unit'])
        recs.append(r)
    if not recs:
        return None
    return {'meta': meta, 'kind': kk, 'records': recs}


def fetch(url, headers, timeout=30):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
        if r.headers.get('Content-Encoding') == 'gzip':
            data = gzip.GzipFile(fileobj=io.BytesIO(data)).read()
        return data.decode('utf-8', 'replace')


def fetch_api(url, interval):
    time.sleep(max(0, interval - 0) + random.uniform(0, 0.3))
    for attempt in range(2):
        try:
            return json.loads(fetch(url, API_HEADERS))
        except urllib.error.HTTPError as e:
            if e.code in (429, 403) and attempt == 0:
                print('  ⚠ کدال محدود کرده (HTTP %d) — ۶۰ ثانیه صبر…' % e.code)
                time.sleep(60)
                continue
            if attempt == 0:
                time.sleep(3)
                continue
            raise
        except Exception:
            if attempt == 0:
                time.sleep(3)
                continue
            raise


def fetch_page(url, interval, cache):
    if url in cache:
        return cache[url]
    time.sleep(interval + random.uniform(0, 0.4))
    txt = None
    for attempt in range(2):
        try:
            txt = fetch(url, PAGE_HEADERS)
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 403) and attempt == 0:
                print('  ⚠ کدال محدود کرده (HTTP %d) — ۶۰ ثانیه صبر…' % e.code)
                time.sleep(60)
                continue
            if attempt == 0:
                time.sleep(3)
                continue
            raise
        except Exception:
            if attempt == 0:
                time.sleep(3)
                continue
            raise
    cache[url] = txt
    return txt


def classify(title):
    t = key_of(title)
    if 'سال مالی منتهی' in t:
        return 'a'
    if 'میاندوره' in t:
        return 'i'
    return None


def end_of(title):
    m = re.search(r'منتهی\s*به\s*(\d{4}/\d{2}/\d{2})', fold(str(title or '')))
    return m.group(1) if m else None


def period_of(title):
    m = re.search(r'دوره\s*(\d+)\s*ماهه', fold(str(title or '')))
    return int(m.group(1)) if m else 12


def pick_letters(letters):
    ann, itr = [], []
    for x in letters:
        if not x.get('HasHtml') or not x.get('Url') or not x.get('Title'):
            continue
        c = classify(x['Title'])
        if c == 'a':
            ann.append(x)
        elif c == 'i':
            itr.append(x)
    def dedup(arr):
        seen, out = {}, []
        for x in arr:
            e = end_of(x['Title']) or '?'
            if e in seen:
                continue
            same = [y for y in arr if (end_of(y['Title']) or '?') == e]
            cons = [y for y in same if 'تلفیقی' in key_of(y['Title'])]
            seen[e] = 1
            out.append(cons[0] if cons else same[0])
        return out
    ann.sort(key=lambda x: end_of(x['Title']) or '', reverse=True)
    itr.sort(key=lambda x: end_of(x['Title']) or '', reverse=True)
    ann, itr = dedup(ann), dedup(itr)
    picks = []
    if ann:
        picks.append({'letter': ann[0], 'deep': True})
        ea = end_of(ann[0]['Title'])
        ma = months_of(ea) if ea else None
        if ma is not None:
            for tgt in (36, 60):
                best, gap = None, 1e9
                for x in ann:
                    e = end_of(x['Title'])
                    me = months_of(e) if e else None
                    if me is None:
                        continue
                    sp = ma - me
                    if tgt - 7 <= sp <= tgt + 7 and abs(sp - tgt) < gap:
                        gap, best = abs(sp - tgt), x
                if best:
                    picks.append({'letter': best, 'deep': False})
    if itr:
        picks.append({'letter': itr[0], 'deep': True})
        e0 = end_of(itr[0]['Title'])
        m0 = months_of(e0) if e0 else None
        if m0 is not None:
            pm = period_of(itr[0]['Title'])
            prev, gap = None, 1e9
            for x in itr:
                if x is itr[0] or period_of(x['Title']) != pm:
                    continue
                e = end_of(x['Title'])
                me = months_of(e) if e else None
                if me is None:
                    continue
                g = abs(m0 - me - 12)
                if g < gap:
                    gap, prev = g, x
            if prev and gap <= 3:
                picks.append({'letter': prev, 'deep': False})
    seen, out = set(), []
    for p in picks:
        tn = p['letter'].get('TracingNo')
        if tn not in seen:
            seen.add(tn)
            out.append(p)
    return out


def grab_letter(letter, deep, interval, cache):
    url = BASE_WWW + letter['Url'] if letter['Url'].startswith('/') else letter['Url']
    out, ex = [], None
    def grab(u):
        nonlocal ex
        html = fetch_page(u, interval, cache)
        r = letter_records(html)
        ex = extract_datasource(html)
        if r:
            for rc in r['records']:
                rc['title'] = letter['Title']
                out.append(rc)
        return r
    grab(url)
    have_is = any(rc['rev'] is not None or rc['np'] is not None for rc in out)
    sheets = (ex or {}).get('sheets') or []
    def sid(kind):
        for s in sheets:
            if sheet_kind(s['name']) == kind:
                return s['id']
        return None
    if not have_is:
        s1 = sid('is')
        if s1 is not None:
            try:
                grab(url + '&sheetId=' + s1)
            except Exception:
                pass
    if deep:
        for kind in ('bs', 'cf'):
            s2 = sid(kind)
            if s2 is not None:
                try:
                    grab(url + '&sheetId=' + s2)
                except Exception:
                    pass
    return out


def merge_records(store, recs):
    for rc in recs:
        if not rc.get('d'):
            continue
        arr = store['a'] if rc['k'] == 'a' else store['i']
        row = [rc['d'], rc['rev'], rc['np'], rc['ocf'], rc['ta'], rc['tl'], rc['eq'], 1 if rc['aud'] else 0]
        found = next((x for x in arr if x[0] == rc['d']), None)
        if found:
            for f in range(1, 8):
                if row[f] is not None and (found[f] is None or rc['k'] == 'a'):
                    found[f] = row[f]
            if rc['aud']:
                found[7] = 1
        else:
            arr.append(row)
    store['a'].sort(key=lambda x: x[0])
    store['i'].sort(key=lambda x: x[0])
    if len(store['i']) > 4:
        store['i'] = store['i'][-4:]
    if len(store['a']) > 8:
        store['a'] = store['a'][-8:]


# ── متریک‌ها فقط برای گزارشِ CSV (محاسبهٔ اصلی داخلِ فایلِ HTML انجام می‌شود) ──
def cagr(v0, vt, months):
    if v0 is None or vt is None or months is None or months < 12 or v0 <= 0 or vt <= 0:
        return None
    return (pow(vt / v0, 12.0 / months) - 1) * 100


def metrics(store):
    a = sorted(store.get('a') or [], key=lambda x: x[0])
    i = sorted(store.get('i') or [], key=lambda x: x[0])
    m = {'rev3': None, 'rev5': None, 'np3': None, 'np5': None, 'roe': None, 'debt': None, 'cover': None, 'mom': None}
    base = next((e for e in reversed(a) if e[1] is not None and e[2] is not None), None)
    if base:
        bm = months_of(base[0])
        p3 = next((e for e in reversed(a) if e[1] is not None and bm - (months_of(e[0]) or -999) and 33 <= bm - months_of(e[0]) <= 39), None)
        p5 = next((e for e in reversed(a) if e[1] is not None and 57 <= bm - (months_of(e[0]) or -999) <= 63), None)
        if p3:
            m['rev3'] = cagr(p3[1], base[1], bm - months_of(p3[0]))
            m['np3'] = cagr(p3[2], base[2], bm - months_of(p3[0]))
        if p5:
            m['rev5'] = cagr(p5[1], base[1], bm - months_of(p5[0]))
            m['np5'] = cagr(p5[2], base[2], bm - months_of(p5[0]))
    cand = sorted(a + i, key=lambda x: x[0], reverse=True)
    for e in cand:
        if m['roe'] is None and e[2] is not None and e[6] is not None and e[6] > 0:
            m['roe'] = e[2] / e[6] * 100
        if m['debt'] is None and e[5] is not None and e[4] is not None and e[4] > 0:
            m['debt'] = e[5] / e[4] * 100
        if m['cover'] is None and e[3] is not None and e[2] is not None and e[2] > 0:
            m['cover'] = e[3] / e[2]
        if m['roe'] is not None and m['debt'] is not None and m['cover'] is not None:
            break
    if len(i) >= 2:
        x1, x0 = i[-1], i[-2]
        if x1[2] is not None and x0[2] is not None and x0[2] != 0:
            m['mom'] = (x1[2] / abs(x0[2]) - 1) * 100 * (1 if x0[2] > 0 else -1)
    return m


def g2j_now():
    import datetime
    d = datetime.datetime.utcnow() + datetime.timedelta(hours=3, minutes=30)
    gdm = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy, gm, gd = d.year, d.month, d.day
    gy2 = gy + 1 if gm > 2 else gy
    days = 355666 + 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400 + gd + gdm[gm - 1]
    jy = -1595 + 33 * (days // 12053); days %= 12053
    jy += 4 * (days // 1461); days %= 1461
    if days > 365:
        jy += (days - 1) // 365; days = (days - 1) % 365
    jm, jd = (1 + days // 31, 1 + days % 31) if days < 186 else (7 + (days - 186) // 30, 1 + (days - 186) % 30)
    return d, jy, jm, jd


def fa_num(s):
    return str(s).translate(str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--html', default='bazdehi-hame-namadha.html')
    ap.add_argument('--out', default='codal-extract.json')
    ap.add_argument('--symbols', default='', help='تستِ سریع: فهرستِ نماد با کاما')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--fast', action='store_true', help='فاصلهٔ ۱٫۱ ثانیه')
    ap.add_argument('--report', action='store_true', help='ساختِ codal-extract-report.csv')
    ap.add_argument('--fresh', action='store_true', help='عدمِ استفاده از cacheِ جاروبِ قبلی')
    args = ap.parse_args()
    interval = 1.1 if args.fast else 1.8

    print('== ۱) خواندنِ نمادها از فایل ==')
    html_path = args.html
    if not os.path.exists(html_path):
        for cand in (os.path.join(os.path.dirname(os.path.abspath(__file__)), args.html),):
            if os.path.exists(cand):
                html_path = cand
                break
    H = open(html_path, encoding='utf-8').read()
    D = json.loads(gzip.decompress(__import__('base64').b64decode(re.search(r'id="bnrPayload">([^<]+)<', H).group(1))))
    stocks = [r for r in D['rows'] if r[15] == 0]
    syms = [r[0] for r in stocks]
    if args.symbols:
        want = {key_of(s) for s in args.symbols.split(',')}
        syms = [s for s in syms if key_of(s) in want]
        if not syms:
            print('نمادی از فهرستِ داده‌شده در فایل نیست — نمونه‌ها:', ', '.join(r[0] for r in stocks[:10]))
            sys.exit(1)
    if args.limit:
        syms = syms[:args.limit]
    print('نمادها: %d (از %d سهامِ فایل)' % (len(syms), len(stocks)))

    now, jy, jm, jd = g2j_now()
    out = {'v': 1, 'jd': fa_num('%d/%02d/%02d' % (jy, jm, jd)), 't': fa_num(now.strftime('%H:%M:%S')),
           'n': 0, 'note': 'استخراج از صورت‌های مالیِ رسمیِ کدال — واحدِ میلیون ریال؛ رکوردها: [دوره، فروش، سودِ خالص، جریانِ نقدِ عملیاتی، مجموعِ دارایی، مجموعِ بدهی، حقوقِ مالکانه، حسابرسی]', 's': {}}

    partial_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'codal-extract-partial.json')
    if not args.fresh and os.path.exists(partial_path):
        try:
            old = json.load(open(partial_path, encoding='utf-8'))
            if old.get('s'):
                out['s'] = old['s']
                print('ادامه از توقفِ قبلی: %d نمادِ آماده' % len(out['s']))
        except Exception:
            pass

    sweep_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'codal_sweep.json')
    cache = {}
    if not args.fresh and os.path.exists(sweep_path):
        try:
            cache = json.load(open(sweep_path, encoding='utf-8'))
            print('cacheِ جاروبِ قبلی: %d اطلاعیه' % len(cache))
        except Exception:
            cache = {}

    def save_sweep():
        try:
            json.dump(cache, open(sweep_path, 'w', encoding='utf-8'), ensure_ascii=False)
        except Exception:
            pass

    def save_partial():
        try:
            json.dump(out, open(partial_path, 'w', encoding='utf-8'), ensure_ascii=False)
        except Exception:
            pass

    print('== ۲) واکشیِ اطلاعیه‌هایِ هر نماد از APIِ جستجوی کدال ==')
    letters_by = {}
    for idx, sym in enumerate(syms):
        k = key_of(sym)
        if k in letters_by:
            continue
        got = []
        try:
            q = BASE_API + '?' + QFLAGS + '&PageNumber=1&FromDate=1398/01/01&Symbol=' + urllib.parse.quote(sym)
            d = fetch_api(q, interval)
            got = list(d.get('Letters') or [])
            pages = min(3, -(-d.get('Total', 0) // 20))
            for pg in range(2, pages + 1):
                q2 = BASE_API + '?' + QFLAGS + '&PageNumber=%d&FromDate=1398/01/01&Symbol=' % pg + urllib.parse.quote(sym)
                got += list(fetch_api(q2, interval).get('Letters') or [])
        except Exception as e:
            print('  ✗ جستجو نشد: %s (%s)' % (sym, e))
        letters_by[k] = got
        if (idx + 1) % 25 == 0:
            print('  جستجو: %d/%d' % (idx + 1, len(syms)))
            save_sweep()
    save_sweep()

    print('== ۳) واکشی و پارسِ صورت‌های مالی ==')
    todo = [s for s in syms if key_of(s) not in out['s']]
    print('باقی‌مانده: %d نماد (٪ حدود %.0f دقیقه با فاصلهٔ %.1fs)' % (len(todo), len(todo) * 9 * (interval + 0.3) / 60, interval))
    fail = []
    for idx, sym in enumerate(todo):
        k = key_of(sym)
        picks = pick_letters(letters_by.get(k) or [])
        if not picks:
            fail.append((sym, 'اطلاعیه‌ای یافت نشد'))
            continue
        recs = []
        try:
            for p in picks:
                recs += grab_letter(p['letter'], p['deep'], interval, cache)
        except Exception as e:
            fail.append((sym, str(e)[:90]))
            continue
        if not recs:
            fail.append((sym, 'هیچ رکوردی پارس نشد'))
            continue
        store = out['s'].setdefault(k, {'a': [], 'i': []})
        merge_records(store, recs)
        if (idx + 1) % 10 == 0:
            save_partial()
            print('  پیشرفت: %d/%d — کشِ صفحات: %d' % (idx + 1, len(todo), len(cache)))
        if (idx + 1) % 25 == 0:
            save_sweep()
    save_partial(); save_sweep()

    print('== ۴) نوشتنِ خروجی ==')
    out['n'] = len(out['s'])
    dest = args.out if os.path.isabs(args.out) else os.path.join(os.path.dirname(os.path.abspath(html_path)) or '.', args.out)
    json.dump(out, open(dest, 'w', encoding='utf-8'), ensure_ascii=False)
    print('خروجی: %s — %s نماد با داده' % (dest, fa_num(out['n'])))

    if args.report:
        rp = os.path.join(os.path.dirname(dest), 'codal-extract-report.csv')
        with open(rp, 'w', encoding='utf-8-sig') as f:
            f.write('نماد,رشد_فروش_۳س,رشد_فروش_۵س,رشد_سود_۳س,رشد_سود_۵س,ROE,بدهی,پوشش_نقد,مومنتوم_میان‌دوره\n')
            for s in syms:
                st = out['s'].get(key_of(s))
                if not st:
                    continue
                m = metrics(st)
                f.write('%s,%s,%s,%s,%s,%s,%s,%s,%s\n' % (
                    s, m['rev3'], m['rev5'], m['np3'], m['np5'], m['roe'], m['debt'], m['cover'], m['mom']))
        print('گزارش: ' + rp)

    if fail:
        print('\nناتمام (%d):' % len(fail))
        for s, why in fail[:15]:
            print('  ✗ %s — %s' % (s, why))
        if len(fail) > 15:
            print('  … و %d موردِ دیگر' % (len(fail) - 15))


if __name__ == '__main__':
    main()
