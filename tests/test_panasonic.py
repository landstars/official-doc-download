#!/usr/bin/env python3
"""Offline regression test for scripts/sites/panasonic_models.py.

A local server mimics the two behaviours the exporter depends on:
  * a server-rendered list page capped at 100 rows, each with its own
    form_build_id
  * the export endpoint returning a CSV that contains only the posted models

The mismatch test reproduces the transient short export seen on the live site
and asserts the exporter retries and then reconciles.

Run:
  python tests/test_panasonic.py
"""
import csv
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPORTER = ROOT / 'scripts' / 'sites' / 'panasonic_models.py'
TOTAL = 150
HEADER = ['型号', '产品名', '商品状态', '目录 / 数据表']

STATE = {'short_first': False, 'posts': 0}


def models_for(page, per_page=100):
    start = page * per_page
    end = min(start + per_page, TOTAL)
    return ['M%04d' % i for i in range(start + 1, end + 1)]


def page_html(page, per_page=100):
    models = models_for(page, per_page)
    boxes = ''.join(
        '<input type="checkbox" name="table[%s]" value="%s" />' % (m, m) for m in models)
    return ('<!DOCTYPE html><html><head><title>demo</title></head><body>'
            '<div class="search-header-result">Found '
            '<span class="search-header-result-num">%d</span> matches /%d件中</div>'
            '<form id="model-list-search-results" method="post">'
            '%s'
            '<input type="hidden" name="form_build_id" value="form-p%d" />'
            '<input type="hidden" name="form_id" value="model_list_search_results" />'
            '<button type="submit" name="op" value="下载一览表">下载一览表</button>'
            '</form></body></html>' % (TOTAL, TOTAL, boxes, page))


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        page = int(qs.get('page', ['0'])[0])
        self._send(200, 'text/html; charset=utf-8', page_html(page).encode())

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get('Content-Length', '0'))
        form = urllib.parse.parse_qs(self.rfile.read(length).decode())
        posted = [v[0] for k, v in form.items() if k.startswith('table[')]
        STATE['posts'] += 1
        if STATE['short_first'] and STATE['posts'] == 1:
            posted = posted[:-10]                     # transient short export
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator='\n')
        w.writerow(HEADER)
        for m in posted:
            w.writerow([m, 'demo part', '量产品', 'https://example.invalid/%s.pdf' % m])
        self._send(200, 'application/x-csv',
                   ('\ufeff' + buf.getvalue()).encode('utf-8'))


class ExporterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='pana-test-'))
        STATE['short_first'] = False
        STATE['posts'] = 0

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_export(self, *extra):
        # Point the exporter at the local server by patching via argv is not
        # possible: the host is fixed. So call its exported functions directly.
        code = (
            'import sys, json; sys.path.insert(0, %r);'
            'import panasonic_models as P;'
            'P.HOST="http://127.0.0.1:%d";'
            'P.BASE_PROD=P.HOST+"/ea/products/pt/%%s/models";'
            'P.BASE_EOL=P.HOST+"/ea/eol/pt/%%s/models";'
            'h,r,t=P.export_checked(P.BASE_PROD %% "demo", delay=0);'
            'print(json.dumps({"cols":len(h),"rows":len(r),"total":t,'
            '"first":r[0][0] if r else None,"last":r[-1][0] if r else None}))'
        ) % (str(ROOT / 'scripts' / 'sites'), self.port)
        proc = subprocess.run([sys.executable, '-c', code],
                              capture_output=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode('utf-8', 'replace'))
        return json.loads(proc.stdout.decode().strip().splitlines()[-1])

    def test_export_reconciles_all_pages(self):
        out = self.run_export()
        self.assertEqual(out['total'], TOTAL)
        self.assertEqual(out['rows'], TOTAL)
        self.assertEqual(out['cols'], len(HEADER))
        self.assertEqual(out['first'], 'M0001')
        self.assertEqual(out['last'], 'M%04d' % TOTAL)

    def test_short_export_triggers_retry_then_reconciles(self):
        STATE['short_first'] = True
        out = self.run_export()
        self.assertEqual(out['rows'], TOTAL)
        # attempt 1 = page0 (short) + page1, attempt 2 = both pages again
        self.assertEqual(STATE['posts'], 4)

    def test_csv_written_with_bom_and_header(self):
        outdir = self.tmp
        code = (
            'import sys; sys.path.insert(0, %r);'
            'import panasonic_models as P;'
            'P.HOST="http://127.0.0.1:%d";'
            'P.BASE_PROD=P.HOST+"/ea/products/pt/%%s/models";'
            'h,r,t=P.export_checked(P.BASE_PROD %% "demo", delay=0);'
            'P.write_csv(r"%s", h, r)'
        ) % (str(ROOT / 'scripts' / 'sites'), self.port, str(outdir / 'out.csv'))
        proc = subprocess.run([sys.executable, '-c', code],
                              capture_output=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode('utf-8', 'replace'))
        raw = (outdir / 'out.csv').read_bytes()
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
        rows = list(csv.reader(io.StringIO(raw.decode('utf-8-sig'))))
        self.assertEqual(rows[0], HEADER)
        self.assertEqual(len(rows) - 1, TOTAL)


if __name__ == '__main__':
    unittest.main(verbosity=2)
