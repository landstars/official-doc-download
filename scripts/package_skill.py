#!/usr/bin/env python3
"""Package this skill as a WorkBuddy-installable ZIP.

Usage:
  python scripts/package_skill.py
  python scripts/package_skill.py --out dist

The ZIP contains a top-level `official-doc-download/` folder, which is what
WorkBuddy expects when importing a skill.
"""
import argparse
import os
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = ROOT.name
SKIP_DIRS = {'.git', '__pycache__', 'dist', 'inbox', 'tests'}
SKIP_SUFFIX = {'.pyc', '.zip'}


def version():
    text = (ROOT / 'SKILL.md').read_text(encoding='utf-8')
    m = re.search(r'^version:\s*([^\s]+)', text, re.M)
    return m.group(1) if m else '0.0.0'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(ROOT / 'dist'))
    args = ap.parse_args()
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    target = outdir / ('%s-%s.zip' % (NAME, version()))
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as z:
        for p in sorted(ROOT.rglob('*')):
            if p.is_dir():
                continue
            rel = p.relative_to(ROOT)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            if p.suffix.lower() in SKIP_SUFFIX:
                continue
            z.write(p, str(Path(NAME) / rel))
    print('PACKAGED', target)
    print('BYTES', target.stat().st_size)
    return 0


if __name__ == '__main__':
    sys.exit(main())
