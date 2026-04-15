#!/usr/bin/env python3
"""
postprocess_restore.py

Restore a clean static site from the Wayback mirror extracted in mirror/www.acmehld.com.

Usage:
  python postprocess_restore.py --src mirror/www.acmehld.com --assets assets --out static_site

What it does:
 - Copies the assets/ directory into the output (preserves path assets/...)
 - Processes every .html file under src, removes Wayback injected JS/CSS and appended comments,
   rewrites web.archive.org URLs to local paths (maps im_/https://www.acmehld.com/... -> assets/www.acmehld.com/..., and
   maps /web/<ts>/https://www.acmehld.com/... -> /... (root-relative) so links work when serving output root),
   fixes mailto links wrapped by the archive, and writes cleaned files to out preserving directory structure.
 - Writes a small run_local_server.sh to serve static_site via Python http.server for testing.

Notes:
 - This script attempts conservative, reversible changes; inspect output before publishing.
 - If some images/resources still point to web.archive.org, consider re-running CDX to fetch missing assets.

"""

import argparse
import os
import re
import shutil
from pathlib import Path

WAYBACK_RE = re.compile(r'https?://web\.archive\.org/web/[^"\'\)\s]+')
WAYBACK_IM_RE = re.compile(r'https?://web\.archive\.org/web/[^/]+im_?/https?://www\.acmehld\.com')
WAYBACK_FULL_RE = re.compile(r'https?://web\.archive\.org/web/[^/]+/(?:im_/|if_/)?(https?://)?')

# Patterns to remove entire <script> blocks that reference wombat, bundle-playback, __wm.init, __wm.wombat
SCRIPT_WAYBACK_RE = re.compile(r'<script[^>]*>.*?(?:__wm\.init|__wm\.wombat|bundle-playback|wombat) .*?</script>', re.S|re.I)
LINK_WAYBACK_CSS_RE = re.compile(r'<link[^>]+web-static\.archive\.org[^>]*>', re.I)
SCRIPT_WAYBACK_SRC_RE = re.compile(r'<script[^>]+src=["'][^"']*web-static\.archive\.org[^"']*["'][^>]*>\s*</script>', re.I)
COMMENT_ARCHIVE_RE = re.compile(r'<!--\s*FILE ARCHIVED ON[\s\S]*$', re.I)

MAILTO_WRAPPED_RE = re.compile(r'https?://web\.archive\.org/web/[^/]+/mailto:')

# remove any tag that loads web-static.archive.org or __wm calls

def ensure_dir(path):
    os.makedirs(path, exist_ok=True)

def clean_wayback_blocks(html):
    s = html
    # remove <script> blocks that include Wayback functions
    s = SCRIPT_WAYBACK_RE.sub('', s)
    s = SCRIPT_WAYBACK_SRC_RE.sub('', s)
    s = LINK_WAYBACK_CSS_RE.sub('', s)
    # remove any __wm.init or __wm.wombat lines standalone
    s = re.sub(r"^.*__wm\.init\([\s\S]*?\);.*$\n?", '', s, flags=re.M)
    s = re.sub(r"^.*__wm\.wombat\([\s\S]*?\);.*$\n?", '', s, flags=re.M)
    # remove appended archive comments (FILE ARCHIVED ON ... and playback timings)
    s = COMMENT_ARCHIVE_RE.sub('', s)
    # remove Wayback "JAVASCRIPT APPENDED BY WAYBACK MACHINE" comment blocks
    s = re.sub(r'<!--\s*JAVASCRIPT APPENDED BY WAYBACK MACHINE[\s\S]*?-->', '', s, flags=re.I)
    return s

def rewrite_urls(html):
    s = html
    # 1) fix mailto wrapped by archive
    s = MAILTO_WRAPPED_RE.sub('mailto:', s)

    # 2) replace im_/https://www.acmehld.com/... => assets/www.acmehld.com/... 
    def im_repl(m):
        url = m.group(0)
        # remove prefix like https://web.archive.org/web/<ts>im_/https://www.acmehld.com
        tail = re.sub(r'https?://web\.archive\.org/web/[^/]+im_?/https?://www\.acmehld\.com', '', url)
        tail = tail.lstrip('/')
        return 'assets/www.acmehld.com/' + tail
    s = WAYBACK_IM_RE.sub(lambda m: im_repl(m), s)

    # 3) replace web.archive.org/web/<ts>/https://www.acmehld.com/path  -> /path (root-relative)
    def full_repl(m):
        full = m.group(0)
        # strip prefix
        after = re.sub(r'https?://web\.archive\.org/web/[^/]+/(?:im_/|if_/)?', '', full)
        # if after starts with https?://www.acmehld\.com, strip domain
        after = re.sub(r'^https?://www\.acmehld\.com', '', after)
        # if after is empty (unlikely) return '/'
        if after == '':
            return '/'
        # ensure leading slash
        if not after.startswith('/'): 
            after = '/' + after
        return after
    s = WAYBACK_RE.sub(lambda m: full_repl(m), s)

    # 4) remove any remaining references to web-static.archive.org by turning them into local assets if possible
    s = re.sub(r'https?://web-static\.archive\.org/_static/[^"\'\)\s]+', '', s)

    # 5) convert any leftover absolute references to the original domain (http://www.acmehld.com or https://www.acmehld.com)
    s = re.sub(r'https?://www\.acmehld\.com', '', s)

    # 6) convert /web/<ts>/https://... patterns that may not include full archive domain (starting with /web/...) -> remove prefix
    s = re.sub(r'/web/[^/]+/https?://www\.acmehld\.com', '', s)
    s = re.sub(r'/web/[^/]+/https?://', '/', s)

    return s

def process_file(src_path: Path, dst_path: Path):
    text = src_path.read_text(encoding='utf-8', errors='ignore')
    text = clean_wayback_blocks(text)
    text = rewrite_urls(text)
    # also remove stray attributes like target="_blank" pointing to archive; keep them
    ensure_dir(dst_path.parent)
    dst_path.write_text(text, encoding='utf-8')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default='mirror/www.acmehld.com', help='source mirror root')
    ap.add_argument('--assets', default='assets', help='assets directory path to copy')
    ap.add_argument('--out', default='static_site', help='output cleaned static site root')
    args = ap.parse_args()

    src = Path(args.src)
    assets = Path(args.assets)
    out = Path(args.out)

    if not src.exists():
        print('Source', src, 'does not exist. Run this from repository root where mirror/ is located.')
        return

    # copy assets directory if exists
    if assets.exists():
        dst_assets = out / assets.name
        if dst_assets.exists():
            print('Removing existing', dst_assets)
            shutil.rmtree(dst_assets)
        print('Copying assets', assets, '->', dst_assets)
        shutil.copytree(str(assets), str(dst_assets))
    else:
        print('Warning: assets dir not found at', assets, '— some images/CSS/JS may still point to web.archive.org')

    # walk all files under src
    for root, dirs, files in os.walk(src):
        for fname in files:
            rel_dir = os.path.relpath(root, src)
            src_file = Path(root) / fname
            dst_dir = out / rel_dir
            ensure_dir(dst_dir)
            dst_file = dst_dir / fname
            if fname.lower().endswith('.html') or fname.lower().endswith('.htm'):
                print('Processing', src_file, '->', dst_file)
                process_file(src_file, dst_file)
            else:
                # copy other files (like PDFs etc) directly
                shutil.copy2(src_file, dst_file)

    # create a small run script for local testing
    run_sh = out / 'run_local_server.sh'
    run_sh.write_text('#!/bin/sh\n# Serve the cleaned static site on port 8000\npython3 -m http.server 8000 --directory "$(dirname "$0")"\n', encoding='utf-8')
    os.chmod(run_sh, 0o755)

    print('\nDone. Clean site in:', out)
    print('To test:')
    print('  cd', out)
    print('  ./run_local_server.sh')
    print('Then open http://localhost:8000 in your browser')

if __name__ == '__main__':
    main()