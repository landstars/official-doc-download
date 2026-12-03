#!/usr/bin/env python3
"""Extract document and API candidates from a saved HTML page.

Usage:
  python extract_candidates.py page.html --base https://vendor.example/product

The script is intentionally read-only. It helps identify direct file links,
script bundles, and API-looking endpoints before trying a download.
"""
import argparse
import re
import sys
import urllib.parse
from html.parser import HTMLParser

DOC_EXT = ('.pdf', '.zip', '.csv', '.xlsx', '.xls', '.docx', '.doc', '.txt', '.json')
API_HINTS = ('/api/', '/rest/', '/search', '/download', '/document', '/assets/', '/media/')


class P(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.scripts = []
        self.title = []
        self._title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'title':
            self._title = True
        if tag == 'a' and a.get('href'):
            self.links.append(a['href'])
        if tag == 'script' and a.get('src'):
            self.scripts.append(a['src'])
        if tag in ('iframe', 'embed') and a.get('src'):
            self.links.append(a['src'])

    def handle_endtag(self, tag):
        if tag == 'title':
            self._title = False

    def handle_data(self, data):
        if self._title:
            self.title.append(data.strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('html')
    ap.add_argument('--base', default='')
    args = ap.parse_args()
    text = open(args.html, encoding='utf-8', errors='replace').read()
    p = P()
    p.feed(text)
    base = args.base or 'file:///' + args.html.replace('\\', '/')
    title = ''.join(p.title).strip()
    if title:
        print('TITLE', title[:300])
    print('NEXT_DATA', 'yes' if '__NEXT_DATA__' in text else 'no')
    print('SCRIPT_COUNT', len(p.scripts))
    for s in p.scripts[:10]:
        print('SCRIPT', urllib.parse.urljoin(base, s))
    found = []
    for href in p.links + p.scripts:
        full = urllib.parse.urljoin(base, href)
        low = full.lower().split('?', 1)[0]
        if low.endswith(DOC_EXT) or any(x in low for x in API_HINTS):
            if full not in found:
                found.append(full)
    for m in re.finditer(r'https?://[^\s"\'<>]+', text):
        u = m.group(0).rstrip('.,;)]}')
        low = u.lower().split('?', 1)[0]
        if low.endswith(DOC_EXT) and u not in found:
            found.append(u)
    print('CANDIDATE_COUNT', len(found))
    for u in found[:50]:
        print('CANDIDATE', u)
    return 0


if __name__ == '__main__':
    sys.exit(main())
