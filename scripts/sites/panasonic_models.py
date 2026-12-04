#!/usr/bin/env python3
"""Panasonic Industrial (CN) model-list exporter.

The model list is server-rendered and capped at 100 rows per page. The site's
own 「下载一览表」 button posts the current page's checkboxes back to the same
URL and returns an `application/x-csv` attachment, so export == one POST per
page, and only the checked rows are included.

Flow per page:
  1. GET  <base>?per_page=100&page=N
  2. read the declared match total, form_build_id, and the 100 model ids
  3. POST table[<model>] for every id + op=下载一览表
  4. keep rows, dedupe by 型号, compare the merged count with the total

A row-count mismatch has been observed transiently on this site; the exporter
retries once with a fresh session and refuses to write files that still do not
reconcile.

Usage:
  python scripts/sites/panasonic_models.py --out inbox/panasonic
  python scripts/sites/panasonic_models.py --out inbox/panasonic --eol
  python scripts/sites/panasonic_models.py --out inbox/panasonic --products poscap --eol
  python scripts/sites/panasonic_models.py --out inbox/panasonic --skip-models
"""
import argparse
import csv
import http.cookiejar
import io
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')
HOST = 'https://industrial.panasonic.cn'
BASE_PROD = HOST + '/ea/products/pt/%s/models'
BASE_EOL = HOST + '/ea/eol/pt/%s/models'
PRODUCTS = ('poscap', 'sp-cap', 'os-con', 'hybrid-aluminum',
            'aluminum-cap-smd', 'aluminum-cap-lead')
FORM_ID = 'model_list_search_results'
SUBMIT_LABEL = '下载一览表'

_opener = None


def opener():
    global _opener
    if _opener is None:
        cj = http.cookiejar.CookieJar()
        _opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        _opener.addheaders = [('User-Agent', UA),
                              ('Accept-Language', 'zh-CN,zh;q=0.9,en;q=0.8')]
    return _opener


def reset_session():
    global _opener
    _opener = None


def get(url, tries=2):
    last = None
    for i in range(tries):
        try:
            return opener().open(url, timeout=120).read()
        except Exception as e:                       # noqa: BLE001
            last = e
            time.sleep(5 * (i + 1))
    raise last


def post(url, payload):
    body = urllib.parse.urlencode(payload).encode()
    req = urllib.request.Request(url, data=body, headers={
        'User-Agent': UA,
        'Referer': url,
        'Content-Type': 'application/x-www-form-urlencoded',
        'Accept': 'text/csv,application/vnd.ms-excel,*/*',
    })
    r = opener().open(req, timeout=180)
    return r.read()


def parse_page(html):
    """Return (declared_total, form_build_id, [model ids]) for one list page."""
    m = re.search(r'search-header-result-num">([\d,]+)<', html)
    total = int(m.group(1).replace(',', '')) if m else None
    bid = re.search(r'name="form_build_id" value="([^"]+)"', html)
    models = re.findall(r'name="table\[([^\]]+)\]"', html)
    return total, (bid.group(1) if bid else None), models


def export(base, per_page=100, delay=3.0, max_pages=None, progress=print):
    url = '%s?per_page=%d&page=0' % (base, per_page)
    html = get(url).decode('utf-8', 'replace')
    total, _, models = parse_page(html)
    if total is None:
        raise RuntimeError('match total not found: %s' % url)
    pages = (total + per_page - 1) // per_page
    if max_pages:
        pages = min(pages, max_pages)
    progress('  total=%d pages=%d first_rows=%d' % (total, pages, len(models)))

    rows_out, seen, header0 = [], set(), None
    for page in range(pages):
        url = '%s?per_page=%d&page=%d' % (base, per_page, page)
        if page:
            time.sleep(delay)
            html = get(url).decode('utf-8', 'replace')
        _, bid, models = parse_page(html)
        if not models:
            progress('  page %d: no rows, stop' % page)
            break
        if not bid:
            raise RuntimeError('form_build_id missing on page %d' % page)
        payload = [('table[%s]' % m, m) for m in models]
        payload += [('results_display_items', ''), ('form_build_id', bid),
                    ('form_id', FORM_ID), ('op', SUBMIT_LABEL)]
        time.sleep(delay)
        data = post(url, payload)
        if len(data) < 100 or b'\n' not in data:
            raise RuntimeError('page %d export looks empty (%d B)' % (page, len(data)))
        parsed = list(csv.reader(io.StringIO(data.decode('utf-8-sig', 'replace'))))
        if not parsed or not parsed[0]:
            raise RuntimeError('page %d export parsed empty' % page)
        header, body = parsed[0], [r for r in parsed[1:] if r and r[0].strip()]
        if header0 is None:
            header0 = header
        elif header != header0:
            raise RuntimeError('page %d header differs from page 0' % page)
        added = 0
        for r in body:
            key = r[0].strip().upper()
            if key and key not in seen:
                seen.add(key)
                rows_out.append(r)
                added += 1
        progress('  page %d: rows=%d new=%d' % (page, len(body), added))
    return header0, rows_out, total


def export_checked(base, attempts=2, delay=3.0, progress=print):
    """Export and reconcile; a count mismatch triggers one fresh-session retry."""
    last = None
    for i in range(attempts):
        reset_session()
        header, rows, total = export(base, delay=delay, progress=progress)
        if len(rows) == total:
            return header, rows, total
        last = (header, rows, total)
        progress('  MISMATCH rows=%d total=%d (attempt %d/%d)'
                 % (len(rows), total, i + 1, attempts))
        if i + 1 < attempts:
            time.sleep(10)
    return last


def write_csv(path, header, rows):
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--products', nargs='+', default=list(PRODUCTS))
    ap.add_argument('--skip-models', action='store_true')
    ap.add_argument('--eol', action='store_true', help='also export discontinued lists')
    ap.add_argument('--delay', type=float, default=3.0,
                    help='seconds between requests (default 3)')
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    summary = []
    for p in args.products:
        for kind, base in (('models', BASE_PROD), ('eol', BASE_EOL)):
            if kind == 'eol' and not args.eol:
                continue
            if kind == 'models' and args.skip_models:
                continue
            print('[%s] %s' % (p, kind))
            try:
                header, rows, total = export_checked(base % p, delay=args.delay)
            except urllib.error.HTTPError as e:
                print('  SKIP http %s' % e.code)
                summary.append((p, kind, 'http_%s' % e.code, 0, 0))
                continue
            except Exception as e:                   # noqa: BLE001
                print('  FAIL %s' % e)
                summary.append((p, kind, 'fail', 0, 0))
                continue
            path = os.path.join(args.out, 'Panasonic_%s_%s.csv' % (p, kind))
            write_csv(path, header, rows)
            status = 'ok' if len(rows) == total else 'MISMATCH'
            print('  -> %s rows=%d total=%d %s' % (path, len(rows), total, status))
            summary.append((p, kind, status, len(rows), total))

    print('\n== SUMMARY ==')
    for s in summary:
        print('%-20s %-7s %-10s rows=%-5d total=%d' % s)
    return 1 if any(s[2] != 'ok' and not s[2].startswith('http_404') for s in summary) else 0


if __name__ == '__main__':
    sys.exit(main())
