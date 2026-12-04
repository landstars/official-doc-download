#!/usr/bin/env python3
"""Offline regression tests for scripts/probe_url.py.

No network: every case is served by a local HTTP server on 127.0.0.1, so the
suite is deterministic and safe to run in CI or on a locked-down machine.

Run:
  python tests/test_probe.py
  python -m unittest discover -s tests -v
"""
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / 'scripts' / 'probe_url.py'

PDF_BODY = b'%PDF-1.4\n' + (b'Q' * 300000) + b'\n%%EOF\n'
LOGIN_HTML = (b'<!DOCTYPE html><html><head><title>Sign in</title></head><body>'
              b'<form action="/login"><input name="user"></form></body></html>')
NEXT_HTML = (b'<!DOCTYPE html><html><head><title>Documents</title></head><body>'
             b'<a href="/doc/a.pdf">A</a>'
             b'<script id="__NEXT_DATA__" type="application/json">'
             b'{"props":{"docs":[{"url":"/doc/b.pdf"}]}}</script></body></html>')
CHALLENGE_HTML = (b'<!DOCTYPE html><html><head><title>Just a moment...</title>'
                  b'</head><body>Checking your browser</body></html>')
# Link deliberately placed past the 64 KB probe prefix.
LONG_HTML = (b'<!DOCTYPE html><html><head><title>Long listing</title></head><body>'
             + b'<p>' + b'filler ' * 12000 + b'</p>'
             + b'<a href="/doc/late.pdf">late</a></body></html>')

ROUTES = {
    '/big.pdf': (200, 'application/pdf', PDF_BODY, None),
    '/login.html': (200, 'text/html; charset=utf-8', LOGIN_HTML, None),
    '/next.html': (200, 'text/html; charset=utf-8', NEXT_HTML, None),
    '/empty.pdf': (200, 'application/pdf', b'', 0),
    '/blocked.pdf': (403, 'text/html; charset=utf-8', CHALLENGE_HTML, None),
    '/short.pdf': (200, 'application/pdf', b'%PDF-1.4\n' + b'Z' * 900, 300000),
    '/long.html': (200, 'text/html; charset=utf-8', LONG_HTML, None),
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path == '/needs-header.pdf':
            if self.headers.get('X-Test') == '1':
                route = (200, 'application/pdf', PDF_BODY, None)
            else:
                route = (403, 'text/plain', b'missing X-Test', None)
        else:
            route = ROUTES.get(path)
        if not route:
            self.send_response(404)
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        code, ctype, body, declared = route
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(declared if declared is not None else len(body)))
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()
        self.close_connection = True


class ProbeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.base = 'http://127.0.0.1:%d' % cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='probe-test-'))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_probe(self, path, *extra):
        out = self.tmp / 'out.bin'
        cmd = [sys.executable, str(PROBE), self.base + path, '--json',
               '--timeout', '15'] + list(extra)
        if '--out' not in extra:
            cmd += ['--out', str(out)]
        proc = subprocess.run(cmd, capture_output=True, timeout=120)
        payload = json.loads(proc.stdout.decode('utf-8', 'replace') or '{}')
        return proc.returncode, payload, out

    def test_pdf_download_is_not_truncated(self):
        """Regression: --out used to stop at the 64 KB probe prefix."""
        code, data, out = self.run_probe('/big.pdf')
        self.assertEqual(code, 0)
        self.assertEqual(data['detected_type'], 'pdf')
        self.assertEqual(data['bytes'], len(PDF_BODY))
        self.assertEqual(out.stat().st_size, len(PDF_BODY))
        self.assertEqual(data['verification']['status'], 'ok')
        self.assertTrue(data['verification']['bytes_match'])
        self.assertTrue(out.read_bytes().endswith(b'%%EOF\n'))

    def test_login_html_is_flagged_as_html(self):
        code, data, out = self.run_probe('/login.html')
        self.assertEqual(data['detected_type'], 'html')
        self.assertEqual(data['title'], 'Sign in')
        self.assertFalse(data['next_data'])
        self.assertEqual(out.stat().st_size, len(LOGIN_HTML))

    def test_nextjs_page_exposes_data_marker_and_candidates(self):
        code, data, _ = self.run_probe('/next.html')
        self.assertTrue(data['next_data'])
        self.assertIn(self.base + '/doc/a.pdf', data['candidates'])

    def test_links_past_probe_prefix_are_found(self):
        """Candidates beyond 64 KB must be scanned from the saved page."""
        code, data, out = self.run_probe('/long.html')
        self.assertEqual(code, 0)
        self.assertGreater(out.stat().st_size, 65536)
        self.assertIn(self.base + '/doc/late.pdf', data['candidates'])

    def test_empty_file_fails_verification(self):
        code, data, out = self.run_probe('/empty.pdf')
        self.assertEqual(code, 3)
        self.assertEqual(data['bytes'], 0)
        self.assertEqual(data['verification']['status'], 'failed')
        self.assertEqual(data['verification']['reason'], 'empty_file')
        self.assertEqual(out.stat().st_size, 0)

    def test_short_response_is_reported_not_raised(self):
        code, data, out = self.run_probe('/short.pdf')
        self.assertEqual(code, 3)
        self.assertEqual(data['verification']['status'], 'failed')
        self.assertIn(data['verification']['reason'], ('bytes_mismatch', 'truncated_response'))
        self.assertEqual(out.stat().st_size, data['bytes'])

    def test_challenge_page_is_classified_as_blocked(self):
        code, data, _ = self.run_probe('/blocked.pdf')
        self.assertEqual(code, 2)
        self.assertEqual(data['error_kind'], 'blocked')
        self.assertEqual(data['status'], 403)

    def test_missing_file_is_not_found(self):
        code, data, _ = self.run_probe('/nope.pdf')
        self.assertEqual(code, 2)
        self.assertEqual(data['error_kind'], 'not_found')

    def test_extra_header_is_sent(self):
        """--header must reach the wire: the route only serves a PDF with it."""
        blocked_code, blocked, _ = self.run_probe('/needs-header.pdf')
        self.assertEqual(blocked_code, 2)
        self.assertEqual(blocked['error_kind'], 'blocked')

        code, data, _ = self.run_probe('/needs-header.pdf', '--header', 'X-Test: 1')
        self.assertEqual(code, 0)
        self.assertEqual(data['detected_type'], 'pdf')

    def test_cookie_is_sent(self):
        code, data, _ = self.run_probe('/big.pdf', '--cookie', 'notice=accepted')
        self.assertEqual(code, 0)

    def test_bad_header_value_is_rejected(self):
        proc = subprocess.run(
            [sys.executable, str(PROBE), self.base + '/big.pdf', '--header', 'no-colon'],
            capture_output=True, timeout=60)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(b'--header', proc.stdout + proc.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
