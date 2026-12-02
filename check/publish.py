#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Publish verified view packs and a deterministic run summary; never changes gate verdicts."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from publish_stats import Stats
from contextlib import contextmanager
import time
from publish_identity import Identity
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


def parallel(items, operation, workers, progress):
    """Bound in-flight work; stop scheduling on failure and drain before returning."""
    results=[None]*len(items)
    errors={}
    cursor=0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending={}
        while pending or (cursor<len(items) and not errors):
            while not errors and cursor<len(items) and len(pending)<workers:
                pending[pool.submit(operation,items[cursor])]=cursor
                cursor+=1
            done,_=wait(pending,return_when=FIRST_COMPLETED)
            for future in done:
                index=pending.pop(future)
                try:results[index]=future.result()
                except Exception as error:errors[index]=error
            progress()
    if errors:raise errors[min(errors)]
    return results


def publish(summary, store, address, token, run_id, *, audience=None, workers=8):
    stats=Stats()
    try:
        answer=_publish(summary,store,address,token,run_id,audience=audience,workers=workers,stats=stats)
    except BaseException:
        if stats.current=='preflight':stats.add('seconds',time.monotonic()-stats.started,'preflight')
        stats.emit('failed')
        stats.summary(False)
        raise
    stats.emit('complete')
    stats.summary(True)
    return answer


def _publish(summary, store, address, token, run_id, *, audience, workers, stats):
    if type(workers) is not int or not 1 <= workers <= 32:
        raise ValueError('upload workers must be between 1 and 32')
    preflight_start=time.monotonic()
    base = origin(address)
    repo = identifiers(summary, run_id)
    if summary.get('schema') != 1 or 'verified' in summary:
        raise ValueError('unsupported summary or writer-supplied verified identity')
    data = canonical(summary)
    if len(data) > MAX_SUMMARY_BYTES:
        raise ValueError('summary exceeds 256 KiB')
    identity = Identity(token, audience)
    identity.observer=stats.record
    @contextmanager
    def request(path, body, content_type, method='PUT'):
        credential=identity.get(); refreshed=False; retried=False
        while True:
            req=Request(base+path,data=body,method=method,headers={
                'User-Agent':'g2emu-publish/1','Authorization':'Bearer '+credential,'Content-Type':content_type})
            started=time.monotonic()
            try:
                response=build_opener(NoRedirect()).open(req,timeout=60)
                if not 200 <= response.status < 300:
                    stats.record(stats.current,len(body),response.status,time.monotonic()-started)
                    response.close(); raise ValueError('upload rejected')
            except HTTPError as error:
                code=error.code;error.close()
                stats.record(stats.current,len(body),code,time.monotonic()-started)
                if code==401 and audience and not refreshed:
                    credential=identity.get(rejected=credential)
                    stats.add('retried');refreshed=True;continue
                if code==503 and method=='PUT' and path.startswith('/o/sha256/') and not retried:
                    credential=identity.get()
                    stats.add('retried');retried=True;continue
                raise ValueError(f'upload rejected: HTTP {code}') from None
            except (URLError,OSError):
                stats.record(stats.current,len(body),None,time.monotonic()-started)
                raise ValueError('upload connection failed') from None
            else:
                try:
                    with response as response:
                        yield response
                except OSError:
                    stats.add('transport_errors')
                    raise
                finally:
                    stats.record(stats.current,len(body),response.status,time.monotonic()-started)
                return
    def put(path, body, content_type):
        # Includes successful existing and renewed:true responses.
        with request(path,body,content_type) as response:
            raw=response.read(4097)
            if len(raw)>4096:raise ValueError('upload response too large')
            try:answer=json.loads(raw) if raw else {}
            except ValueError:raise ValueError('invalid upload response') from None
            if not isinstance(answer,dict):raise ValueError('invalid upload response')
            outcome='renewed' if answer.get('renewed') is True else 'existing' if answer.get('existing') is True or response.status==200 else 'stored'
            stats.add(outcome)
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
        stats.add('seconds',time.monotonic()-preflight_start,'preflight')
        stats.add('planned_objects',len(planned),'preflight')
        stats.emit('phase-complete')
        # All local validation and all presence responses precede every PUT.
        with stats.phase('presence'):
            present = set()
            ordered = sorted({key for key, _, _ in planned})
            def presence(batch):
                with request('/objects/present',canonical({'sha256':batch}),'application/json','POST') as response:
                    if response.status != 200: raise ValueError('presence check rejected')
                    raw=response.read(16385)
                    if len(raw)>16384: raise ValueError('presence response too large')
                    answer=json.loads(raw)
                if not isinstance(answer, dict) or set(answer) != {'present'} or not isinstance(answer['present'], list):
                    raise ValueError('invalid presence response')
                found = answer['present']
                if any(not isinstance(key, str) or key not in batch for key in found) or len(set(found)) != len(found):
                    raise ValueError('presence response is not a unique subset of request')
                return found
            batches=[ordered[offset:offset+128] for offset in range(0,len(ordered),128)]
            for found in parallel(batches,presence,workers,stats.progress):
                present.update(found)
        stats.add('present_objects',len(present),'presence')
        missing=[item for item in planned if item[0] not in present]
        def upload(item):
            key,path,content_type=item
            put('/o/sha256/'+key,path.read_bytes(),content_type)
        root_keys=set(roots)
        phases=([item for item in missing if item[0] not in root_keys],
                [item for item in missing if item[0] in root_keys])
        # Publish every piece and picture before exposing any root index/pack.
        for name,phase in zip(('dependencies','roots'),phases):
            with stats.phase(name):
                stats.add('objects',len(phase))
                parallel(phase,upload,workers,stats.progress)
        with stats.phase('summary'):
            put('/runs/'+repo+'/'+run_id, data, 'application/json')
    return links(summary, run_id, base)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary', type=Path, required=True)
    parser.add_argument('--store', type=Path, required=True)
    parser.add_argument('--service', default='')
    parser.add_argument('--audience', help='obtain and refresh Actions identity tokens for this audience')
    parser.add_argument('--workers',type=int,default=8,help='parallel presence checks and object uploads (1–32)')
    parser.add_argument('--token-env', default='G2VIEW_ID_TOKEN')
    parser.add_argument('--run-id', default=os.environ.get('GITHUB_RUN_ID', ''))
    args = parser.parse_args()
    token = os.environ.get(args.token_env)
    if not args.service or (not token and not args.audience):
        print('publish skipped: service address or identity token is absent; gate verdict unchanged')
        return
    value = json.loads(args.summary.read_text())
    result = publish(value, LocalStore(args.store), args.service, token, args.run_id, audience=args.audience, workers=args.workers)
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
