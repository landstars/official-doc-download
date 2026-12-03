#!/usr/bin/env python3
"""Probe a public document URL without guessing.

Usage:
  python probe_url.py URL
  python probe_url.py URL --referer https://vendor.example/product
  python probe_url.py URL --out inbox/source.pdf

Prints HTTP status, final URL, content type, length, disposition, detected
file type, HTML title, Next.js data marker, and candidate document links.
Only probes public pages; it does not bypass logins, paywalls, or CAPTCHAs.
"""
import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36")
DOC_EXT = ('.pdf', '.zip', '.csv', '.xlsx', '.xls', '.docx', '.doc', '.txt', '.json')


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


def fetch(url, referer=None, timeout=30, max_probe=65536):
    headers = {
        'User-Agent': UA,
        'Accept': 'text/html,application/pdf,application/octet-stream,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9,zh-CN;q=0.8',
    }
    if referer:
        headers['Referer'] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        head = resp.read(max_probe)
        meta = {
            'status': getattr(resp, 'status', None),
            'final_url': resp.geturl(),
            'content_type': resp.headers.get('Content-Type', ''),
            'content_length': resp.headers.get('Content-Length', ''),
            'content_disposition': resp.headers.get('Content-Disposition', ''),
            'headers': dict(resp.headers),
        }
        return head, resp, meta


def sniff(data, content_type=''):
    if data.startswith(b'%PDF-'):
        return 'pdf'
    if data.startswith(b'PK\x03\x04'):
        return 'zip_or_ooxml'
    if data.lstrip().startswith(b'{') or data.lstrip().startswith(b'['):
        return 'json'
    if b'<html' in data[:4096].lower() or b'<!doctype html' in data[:4096].lower():
        return 'html'
    if 'pdf' in content_type.lower():
        return 'pdf'
    if 'html' in content_type.lower():
        return 'html'
    if 'json' in content_type.lower():
        return 'json'
    if 'csv' in content_type.lower():
        return 'csv'
    return 'unknown'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('url')
    ap.add_argument('--referer', default='')
    ap.add_argument('--out', default='')
    ap.add_argument('--timeout', type=int, default=30)
    args = ap.parse_args()

    try:
        head, resp, meta = fetch(args.url, args.referer, args.timeout)
    except urllib.error.HTTPError as e:
        print('HTTP_ERROR', e.code, e.reason)
        print('URL', args.url)
        body = e.read(2048)
        print('BODY_HEAD', body[:300].decode('utf-8', 'replace'))
        return 2
    except Exception as e:
        print('ERROR', type(e).__name__, e)
        return 2

    kind = sniff(head, meta['content_type'])
    print('STATUS', meta['status'])
    print('FINAL_URL', meta['final_url'])
    print('CONTENT_TYPE', meta['content_type'])
    print('CONTENT_LENGTH', meta['content_length'])
    print('CONTENT_DISPOSITION', meta['content_disposition'])
    print('DETECTED_TYPE', kind)

    if args.out:
        digest = hashlib.sha256()
        total = 0
        with open(args.out, 'wb') as f:
            f.write(head)
            digest.update(head)
            total += len(head)
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                digest.update(chunk)
                total += len(chunk)
        print('SAVED', args.out)
        print('BYTES', total)
        print('SHA256', digest.hexdigest())
    else:
        resp.close()

    if kind == 'html':
        text = head.decode('utf-8', 'replace')
        parser = LinkParser()
        try:
            parser.feed(text)
        except Exception:
            pass
        title = ''.join(parser.title).strip()
        if title:
            print('TITLE', title[:300])
        print('NEXT_DATA', 'yes' if '__NEXT_DATA__' in text else 'no')
        print('SCRIPT_SRC_COUNT', len(parser.scripts))
        candidates = []
        for href in parser.links + parser.scripts:
            full = urllib.parse.urljoin(meta['final_url'], href)
            low = full.lower().split('?', 1)[0]
            if low.endswith(DOC_EXT) or '/api/' in low or 'download' in low:
                if full not in candidates:
                    candidates.append(full)
        print('CANDIDATE_COUNT', len(candidates))
        for c in candidates[:20]:
            print('CANDIDATE', c)

    if kind == 'pdf' and not args.out:
        print('NOTE use --out to download and hash the full PDF')
    return 0


if __name__ == '__main__':
    sys.exit(main())
