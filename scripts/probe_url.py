#!/usr/bin/env python3
"""Probe a public document URL without guessing.

Usage:
  python probe_url.py URL
  python probe_url.py URL --referer https://vendor.example/product
  python probe_url.py URL --out inbox/source.pdf
  python probe_url.py URL --header "Accept: application/json" --json
  python probe_url.py URL --cookie "notice=accepted"

Prints HTTP status, final URL, content type, length, disposition, detected
file type, HTML title, Next.js data marker, and candidate document links.
Only probes public pages; it does not bypass logins, paywalls, or CAPTCHAs.

Exit codes:
  0  request succeeded and the saved file (if any) verified
  2  request failed (HTTP error, TLS error, network error)
  3  file saved but verification failed (empty or truncated)
"""
import argparse
import hashlib
import http.client
import json
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

SCHEMA_VERSION = 1
READ_PROBE = 65536
HTML_SCAN_LIMIT = 2 << 20
CHUNK = 1 << 20

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36")
DOC_EXT = ('.pdf', '.zip', '.csv', '.xlsx', '.xls', '.docx', '.doc', '.txt', '.json')

# Response markers seen in WAF / bot-challenge interstitials. Presence means
# "the site refused automated access", not "the document is missing".
CHALLENGE_MARKERS = (
    'just a moment', 'attention required', 'checking your browser',
    'enable javascript and cookies', 'cf-chl', '_cf_chl', 'incapsula',
    'request unsuccessful', 'captcha', 'access denied', 'are you a robot',
)
CHALLENGE_HEADERS = ('cf-ray', 'cf-mitigated', 'x-akamai', 'x-sucuri',
                     'x-iinfo', 'incap_ses')

# Response headers worth showing in text mode; JSON always carries all of them.
KEY_HEADERS = ('content-type', 'content-disposition', 'location', 'server',
               'cf-ray', 'cf-mitigated')


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.title = []
        self.scripts = []
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'title':
            self._in_title = True
        if tag == 'a' and a.get('href'):
            self.links.append(a['href'])
        if tag == 'script' and a.get('src'):
            self.scripts.append(a['src'])
        if tag in ('iframe', 'embed') and a.get('src'):
            self.links.append(a['src'])

    def handle_endtag(self, tag):
        if tag == 'title':
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title.append(data.strip())


def sniff(data, content_type=''):
    if data.startswith(b'%PDF-'):
        return 'pdf'
    if data.startswith(b'PK\x03\x04'):
        return 'zip_or_ooxml'
    stripped = data.lstrip()
    if stripped.startswith(b'{') or stripped.startswith(b'['):
        return 'json'
    head = data[:4096].lower()
    if b'<html' in head or b'<!doctype html' in head:
        return 'html'
    ct = content_type.lower()
    if 'pdf' in ct:
        return 'pdf'
    if 'html' in ct:
        return 'html'
    if 'json' in ct:
        return 'json'
    if 'csv' in ct:
        return 'csv'
    if ct.startswith('text/plain'):
        return 'text'
    return 'unknown'


def build_headers(args):
    headers = {
        'User-Agent': UA,
        'Accept': 'text/html,application/pdf,application/octet-stream,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9,zh-CN;q=0.8',
        # Keep byte counts comparable to Content-Length; no transparent gzip.
        'Accept-Encoding': 'identity',
    }
    if args.referer:
        headers['Referer'] = args.referer
    if args.cookie:
        headers['Cookie'] = args.cookie
    for raw in args.header or []:
        if ':' not in raw:
            raise SystemExit('ERROR bad --header value (need "Name: value"): %r' % raw)
        name, value = raw.split(':', 1)
        headers[name.strip()] = value.strip()
    return headers


def open_url(url, headers, timeout, insecure):
    """Return (probe_bytes, open_response). Caller must close the response.

    The response is deliberately kept open: closing it here would truncate any
    later read to whatever was already buffered.
    """
    ctx = ssl._create_unverified_context() if insecure else None
    req = urllib.request.Request(url, headers=headers)
    resp = urllib.request.urlopen(req, timeout=timeout, context=ctx)
    head = resp.read(READ_PROBE)
    return head, resp


def parse_length(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def classify_error(code, body, header_names):
    text = body[:8192].decode('utf-8', 'replace').lower()
    names = {h.lower() for h in header_names}
    if code in (404, 410):
        return 'not_found'
    if (code in (403, 429, 503)
            or any(m in text for m in CHALLENGE_MARKERS)
            or any(h in names for h in CHALLENGE_HEADERS)):
        return 'blocked'
    if 400 <= code < 500:
        return 'http_error'
    if 500 <= code < 600:
        return 'server_error'
    return 'http_error'


def save_body(resp, first, path):
    """Write the whole body; `first` is the already-consumed probe prefix.

    Returns (bytes_written, sha256, truncated). A server that closes early is
    reported as truncation rather than raised, so the caller can judge it.
    """
    digest = hashlib.sha256()
    total = 0
    truncated = False
    try:
        with open(path, 'wb') as f:
            f.write(first)
            digest.update(first)
            total += len(first)
            while True:
                try:
                    chunk = resp.read(CHUNK)
                except http.client.IncompleteRead as e:
                    chunk = e.partial
                    truncated = True
                    if chunk:
                        f.write(chunk)
                        digest.update(chunk)
                        total += len(chunk)
                    break
                if not chunk:
                    break
                f.write(chunk)
                digest.update(chunk)
                total += len(chunk)
    finally:
        resp.close()
    return total, digest.hexdigest(), truncated


def scan_html(text, final_url):
    parser = LinkParser()
    try:
        parser.feed(text)
    except Exception:
        pass
    candidates = []
    for href in parser.links + parser.scripts:
        full = urllib.parse.urljoin(final_url, href)
        low = full.lower().split('?', 1)[0]
        if low.endswith(DOC_EXT) or '/api/' in low or 'download' in low:
            if full not in candidates:
                candidates.append(full)
    return {
        'title': ''.join(parser.title).strip(),
        'next_data': '__NEXT_DATA__' in text,
        'script_count': len(parser.scripts),
        'candidates': candidates,
    }


def result_skeleton(url):
    return {
        'schema_version': SCHEMA_VERSION,
        'url': url,
        'final_url': None,
        'status': None,
        'content_type': '',
        'content_length': '',
        'content_disposition': '',
        'detected_type': None,
        'title': '',
        'next_data': None,
        'script_count': 0,
        'candidates': [],
        'saved': None,
        'bytes': None,
        'sha256': None,
        'verification': None,
        'error_kind': None,
        'error': None,
        'headers': {},
    }


def emit(result, as_json):
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if result['error']:
        print('ERROR_KIND', result['error_kind'])
        print('ERROR', result['error'])
    if result['status'] is not None:
        print('STATUS', result['status'])
        print('FINAL_URL', result['final_url'])
        print('CONTENT_TYPE', result['content_type'])
        print('CONTENT_LENGTH', result['content_length'])
        print('CONTENT_DISPOSITION', result['content_disposition'])
        print('DETECTED_TYPE', result['detected_type'])
    if result['saved']:
        print('SAVED', result['saved'])
        print('BYTES', result['bytes'])
        print('SHA256', result['sha256'])
        v = result['verification'] or {}
        print('VERIFY', v.get('status', 'unknown'), v.get('reason', ''))
        if v.get('declared_bytes') is not None:
            print('DECLARED_BYTES', v['declared_bytes'])
    if result['detected_type'] == 'html':
        if result['title']:
            print('TITLE', result['title'][:300])
        print('NEXT_DATA', 'yes' if result['next_data'] else 'no')
        print('SCRIPT_SRC_COUNT', result['script_count'])
        print('CANDIDATE_COUNT', len(result['candidates']))
        for c in result['candidates'][:20]:
            print('CANDIDATE', c)
    for key, value in result['headers'].items():
        if key.lower() in KEY_HEADERS:
            print('HEADER', key, value)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('url')
    ap.add_argument('--referer', default='')
    ap.add_argument('--out', default='')
    ap.add_argument('--timeout', type=int, default=30)
    ap.add_argument('--header', action='append', default=[],
                    metavar='"Name: value"',
                    help='extra request header, repeatable')
    ap.add_argument('--cookie', default='',
                    help='Cookie header for public pages that only require '
                         'accepting a notice cookie; never use it for logged-in '
                         'sessions or paywalled content')
    ap.add_argument('--insecure', action='store_true',
                    help='skip TLS verification (probe only; local CA issues)')
    ap.add_argument('--json', action='store_true', help='machine-readable output')
    args = ap.parse_args()

    result = result_skeleton(args.url)
    headers = build_headers(args)

    try:
        head, resp = open_url(args.url, headers, args.timeout, args.insecure)
    except urllib.error.HTTPError as e:
        body = e.read(8192)
        resp_headers = dict(e.headers.items()) if e.headers else {}
        ctype = resp_headers.get('Content-Type', '')
        result.update({
            'final_url': e.geturl(),
            'status': e.code,
            'content_type': ctype,
            'detected_type': sniff(body, ctype),
            'error_kind': classify_error(e.code, body, resp_headers.keys()),
            'error': '%s %s' % (e.code, e.reason),
            'headers': resp_headers,
        })
        emit(result, args.json)
        return 2
    except urllib.error.URLError as e:
        reason = str(getattr(e, 'reason', e))
        is_tls = (isinstance(getattr(e, 'reason', None), ssl.SSLError)
                  or 'CERTIFICATE_VERIFY_FAILED' in reason)
        result.update({'error_kind': 'tls_error' if is_tls else 'network_error',
                       'error': reason})
        if is_tls:
            result['error'] = (
                'TLS verification failed: %s. This is a local CA bundle problem, '
                'not a site failure; retry with --insecure to probe.' % reason)
        emit(result, args.json)
        return 2
    except Exception as e:
        result.update({'error_kind': 'network_error',
                       'error': '%s: %s' % (type(e).__name__, e)})
        emit(result, args.json)
        return 2

    kind = 'unknown'
    try:
        kind = sniff(head, resp.headers.get('Content-Type', ''))
        result.update({
            'final_url': resp.geturl(),
            'status': getattr(resp, 'status', None),
            'content_type': resp.headers.get('Content-Type', ''),
            'content_length': resp.headers.get('Content-Length', ''),
            'content_disposition': resp.headers.get('Content-Disposition', ''),
            'detected_type': kind,
            'headers': dict(resp.headers.items()),
        })

        if args.out:
            total, digest, truncated = save_body(resp, head, args.out)
            declared = parse_length(result['content_length'])
            if total == 0:
                verdict = {'status': 'failed', 'reason': 'empty_file'}
            elif declared is not None and total != declared:
                verdict = {'status': 'failed', 'reason': 'bytes_mismatch'}
            elif truncated:
                verdict = {'status': 'failed', 'reason': 'truncated_response'}
            else:
                verdict = {
                    'status': 'ok',
                    'reason': 'size_ok' if declared is not None else 'size_unverified',
                }
            verdict.update({
                'bytes': total,
                'declared_bytes': declared,
                'bytes_match': None if declared is None else total == declared,
                'truncated': truncated,
            })
            result.update({'saved': args.out, 'bytes': total,
                           'sha256': digest, 'verification': verdict})
        else:
            resp.close()

        if kind == 'html':
            # Scan the saved file when we have it: links often sit past the
            # 64 KB probe prefix on long listing pages.
            if args.out:
                with open(args.out, 'rb') as f:
                    html_text = f.read(HTML_SCAN_LIMIT).decode('utf-8', 'replace')
            else:
                html_text = head.decode('utf-8', 'replace')
            result.update(scan_html(html_text, result['final_url']))
    finally:
        try:
            resp.close()
        except Exception:
            pass

    emit(result, args.json)

    if result['verification'] and result['verification']['status'] != 'ok':
        return 3
    if kind == 'pdf' and not args.out and not args.json:
        print('NOTE use --out to download and hash the full PDF')
    return 0


if __name__ == '__main__':
    sys.exit(main())
