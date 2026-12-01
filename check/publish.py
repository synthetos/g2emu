#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Publish verified view packs and a deterministic run summary; never changes gate verdicts."""
import argparse
import gzip
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import quote, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

from store import LocalStore, canonical, valid_hash
from viewpack_lod import object_keys
from run_display import difference_window, facts_table
from preview import validate_image


MAX_OBJECT_BYTES = 8 * 1024 * 1024
MAX_IMAGE_BYTES = 128 * 1024
MAX_IMAGE_EXPANDED = 512 * 1024
MAX_SUMMARY_BYTES = 256 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def origin(address):
    p = urlsplit(address)
    if p.username or p.password or p.query or p.fragment or p.path not in ('', '/'):
        raise ValueError('service address must be an origin without credentials, path, query or fragment')
    if not p.hostname or (p.scheme != 'https' and not (p.scheme == 'http' and p.hostname in ('localhost', '127.0.0.1', '::1'))):
        raise ValueError('service must use HTTPS (HTTP allowed only for local tests)')
    return address.rstrip('/')


def identifiers(summary, run_id):
    repo = summary.get('repository', '')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo) or any(p in ('.', '..') for p in repo.split('/')):
        raise ValueError('invalid repository')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', run_id):
        raise ValueError('invalid run id')
    return repo


def links(summary, run_id, address):
    repo = identifiers(summary, run_id)
    root = origin(address) + '/#run=' + repo + '/' + quote(run_id, safe='')
    result = [('run', root)]
    hz = summary['profile']['dda_hz']
    if type(hz) is not int or hz <= 0:
        raise ValueError('invalid summary rate')
    for p in summary['programs']:
        if p['status'] == 'unchanged':
            continue
        url = root + '&program=' + quote(p['program'], safe='')
        window = difference_window(p, hz)
        if window is not None:
            url += f'&t={window[0]/hz:.9f}-{window[1]/hz:.9f}'
        result.append((p['program'], url))
    return result


def markdown(items, summary=None):
    if summary is not None:
        return facts_table(summary, dict(items[1:]), items[0][1])
    def escape(value):
        return str(value).replace('\\', '\\\\').replace('|', '\\|').replace('[', '\\[').replace(']', '\\]').replace('<', '&lt;').replace('>', '&gt;').replace('\r', ' ').replace('\n', ' ')
    return '| Result | Viewer |\n|---|---|\n' + ''.join(f'| {escape(label)} | [open]({url}) |\n' for label, url in items)


def publish(summary, store, address, token, run_id):
    base = origin(address)
    repo = identifiers(summary, run_id)
    if summary.get('schema') != 1 or 'verified' in summary:
        raise ValueError('unsupported summary or writer-supplied verified identity')
    data = canonical(summary)
    if len(data) > MAX_SUMMARY_BYTES:
        raise ValueError('summary exceeds 256 KiB')
    if not token or any(c in token for c in '\r\n'):
        raise ValueError('invalid identity token')
    opener = build_opener(NoRedirect())
    def put(path, body, content_type):
        # A client name of our own: the service's front end refuses the library's default one.
        request = Request(base+path, data=body, method='PUT', headers={
            'User-Agent': 'g2emu-publish/1',
            'Authorization': 'Bearer '+token, 'Content-Type': content_type})
        # Expiry can race renewal. Retry only object PUTs, using the same staged bytes.
        attempts = 2 if path.startswith('/o/sha256/') else 1
        for attempt in range(attempts):
            try:
                with opener.open(request, timeout=60) as response:
                    if not 200 <= response.status < 300:
                        raise ValueError('upload rejected')
                    # A 200 renewal (renewed:true) is successful storage too.
                    return
            except HTTPError as error:
                code = error.code
                error.close()
                if code == 503 and attempt + 1 < attempts:
                    continue
                raise ValueError(f'upload rejected: HTTP {code}') from None
            except URLError:
                raise ValueError('upload connection failed') from None
    roots = sorted({valid_hash(p[field]) for p in summary['programs'] for field in ('pack', 'trace') if p.get(field)})
    if summary.get('simulation', {}).get('overlay'):
        roots = sorted(set(roots) | {valid_hash(summary['simulation']['overlay'])})
    keys, seen = [], set()
    def visit(key):
        valid_hash(key)
        if key in seen:
            return
        seen.add(key)
        if len(seen) > 100000:
            raise ValueError('too many view-pack objects')
        value = json.loads(store.get(key))
        for dependency in sorted(object_keys(value)):
            visit(dependency)
        keys.append(key)
    for key in roots:
        visit(key)
    images = sorted({valid_hash(p['image']) for p in summary['programs'] if p.get('image')})
    if summary.get('simulation', {}).get('overlay_image'):
        images = sorted(set(images) | {valid_hash(summary['simulation']['overlay_image'])})
    # Stage the exact validated bytes before the first PUT. Reading the mutable
    # input store again during upload could undo preflight checks after a partial run.
    with tempfile.TemporaryDirectory(prefix='g2view-upload-') as directory:
        planned = []
        for key, image in [(key, False) for key in keys] + [(key, True) for key in images]:
            raw = store.get(key)
            if image:
                if len(raw) > MAX_IMAGE_EXPANDED:
                    raise ValueError('picture exceeds 512 KiB expanded')
                validate_image(raw)
            compressed = gzip.compress(raw, compresslevel=9, mtime=0)
            limit = MAX_IMAGE_BYTES if image else MAX_OBJECT_BYTES
            if len(compressed) > limit:
                raise ValueError('picture exceeds 128 KiB compressed' if image else 'object exceeds 8 MiB compressed')
            path = Path(directory) / key
            path.write_bytes(compressed)
            planned.append((key, path, 'image/svg+xml' if image else 'application/gzip'))
        # All local validation and all presence responses precede every PUT.
        present = set()
        ordered = sorted({key for key, _, _ in planned})
        for offset in range(0, len(ordered), 128):
            batch = ordered[offset:offset+128]
            request = Request(base+'/objects/present', data=canonical({'sha256': batch}), method='POST', headers={
                'User-Agent': 'g2emu-publish/1', 'Authorization': 'Bearer '+token, 'Content-Type': 'application/json'})
            try:
                with opener.open(request, timeout=60) as response:
                    if response.status != 200: raise ValueError('presence check rejected')
                    raw = response.read(16385)
                    if len(raw) > 16384: raise ValueError('presence response too large')
                    answer = json.loads(raw)
            except HTTPError as error:
                code=error.code; error.close(); raise ValueError(f'presence check rejected: HTTP {code}') from None
            except URLError: raise ValueError('presence connection failed') from None
            if not isinstance(answer, dict) or set(answer) != {'present'} or not isinstance(answer['present'], list):
                raise ValueError('invalid presence response')
            found = answer['present']
            if any(not isinstance(key, str) or key not in batch for key in found) or len(set(found)) != len(found):
                raise ValueError('presence response is not a unique subset of request')
            present.update(found)
        for key, path, content_type in planned:
            if key in present: continue
            put('/o/sha256/'+key, path.read_bytes(), content_type)
        put('/runs/'+repo+'/'+run_id, data, 'application/json')
    return links(summary, run_id, base)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary', type=Path, required=True)
    parser.add_argument('--store', type=Path, required=True)
    parser.add_argument('--service', default='')
    parser.add_argument('--token-env', default='G2VIEW_ID_TOKEN')
    parser.add_argument('--run-id', default=os.environ.get('GITHUB_RUN_ID', ''))
    args = parser.parse_args()
    token = os.environ.get(args.token_env)
    if not args.service or not token:
        print('publish skipped: service address or identity token is absent; gate verdict unchanged')
        return
    value = json.loads(args.summary.read_text())
    result = publish(value, LocalStore(args.store), args.service, token, args.run_id)
    table = markdown(result, value)
    print(table, end='')
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a', encoding='utf-8') as stream:
            stream.write(table)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f'publish: {error}; gate verdict unchanged')
