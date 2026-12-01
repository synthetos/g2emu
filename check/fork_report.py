#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Validate opaque fork artifacts against trusted workflow-run and PR API metadata."""
import argparse
import json
import os
from pathlib import Path
import sys
from store import LocalStore, valid_hash, canonical
from preview import validate_image


def verify(inputs, event, pr, repo):
    run=event['workflow_run']
    if run['event']!='pull_request' or run['status']!='completed' or run['path']!='.github/workflows/sim.yml':
        raise ValueError('unexpected source workflow')
    if event['repository']['full_name']!=repo or pr['base']['repo']['full_name']!=repo:
        raise ValueError('unexpected base repository')
    if pr['state']!='open' or pr['head']['repo']['full_name']==repo:
        raise ValueError('not an open fork pull request')
    if run['head_repository']['full_name']!=pr['head']['repo']['full_name'] or run['head_sha']!=pr['head']['sha']:
        raise ValueError('stale or unrelated source run')
    associated={r['number'] for r in run['pull_requests']}
    if associated!={pr['number']}:
        raise ValueError('ambiguous source pull request association')
    paths=list(inputs.rglob('*'))
    if len(paths)>10005 or any(p.is_symlink() for p in paths):
        raise ValueError('unsafe artifact paths or object count')
    summary_path=inputs/'run-summary.json'
    if summary_path.stat().st_size>256*1024:raise ValueError('summary too large')
    summary=json.loads(summary_path.read_text())
    if summary['repository']!=repo or summary.get('pull_request',{}).get('number')!=pr['number']:
        raise ValueError('artifact repository or pull request mismatch')
    if summary['commit'] not in (pr['head']['sha'],pr.get('merge_commit_sha')):
        raise ValueError('artifact commit does not match current pull request')
    store=LocalStore(inputs/'view-objects');total=0
    for path in paths:
        if not path.is_file() or path==summary_path:continue
        if path.parent!=store.root/'sha256':raise ValueError('unexpected artifact file')
        valid_hash(path.name)
        total+=len(store.get(path.name))
        if total>512*1024*1024:raise ValueError('artifact exceeds unpacked byte budget')
    for program in summary['programs']:
        if program.get('image'):validate_image(store.get(program['image']))
    if 'verified' in summary:raise ValueError('artifact supplied verified identity')
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--event',type=Path,required=True)
    p.add_argument('--pr',type=Path,required=True,help='trusted GitHub API response, not an artifact file')
    p.add_argument('--inputs',type=Path,required=True)
    args=p.parse_args()
    verify(args.inputs,json.loads(args.event.read_text()),json.loads(args.pr.read_text()),os.environ['GITHUB_REPOSITORY'])
    print('fork artifact hashes and trusted source association verified')


if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,TypeError) as error:sys.exit(f'fork report: {error}')
