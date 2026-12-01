#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Deterministic run summaries. Captures and reviewed locks are inputs, never prose prompts."""
import argparse
import hashlib
from itertools import zip_longest
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import recording_lock
from run_display import difference_window, facts_table
from preview import make_image
from store import LocalStore, canonical
from limits import compare_known
from limits_core import scan
from text_bounds import bounded_text
from viewpack import convert
from viewpack_lod import build_index

ANNOTATIONS = {'finding', 'kind', 'cause', 'cross_check', 'junction_corrected', 'related'}


def violations(value):
    if value.get('version') != 1 or not isinstance(value.get('violations'), list):
        raise ValueError('unsupported limits report')
    for row in value['violations']:
        name = row.get('program')
        if not isinstance(name, str) or not name or '\\' in name or any(p in ('', '.', '..') for p in name.split('/')):
            raise ValueError('unsafe violation program name')
    return [{k:v for k,v in row.items() if k not in ANNOTATIONS} for row in value['violations']]


def delta(before, after):
    added, removed = [], []
    for kind, evidence in compare_known(after, before):
        if kind == 'ADDED':
            added.append(evidence)
        elif kind == 'REMOVED':
            removed.append(evidence)
        else:
            added.append(evidence['actual'])
            removed.append(evidence['expected'])
    return sorted(added, key=canonical), sorted(removed, key=canonical)


def first_difference(before, after):
    for ordinal, (a,b) in enumerate(zip_longest(before.splitlines(keepends=True),after.splitlines(keepends=True))):
        if a != b:
            tick = None
            for line in (b,a):
                if line:
                    try:
                        value=json.loads(line).get('k')
                        if type(value) is int and value >= 0:
                            tick=value;break
                    except (ValueError, AttributeError):
                        pass
            return dict(record=ordinal,tick=tick)
    return None


def pull_request(event):
    pr=event.get('pull_request')
    if pr is None:
        return None
    if type(pr.get('number')) is not int:
        raise ValueError('invalid pull request number')
    def text(value,limit):
        if not isinstance(value,str):
            raise ValueError('pull request field must be text')
        return bounded_text(value, limit)
    return dict(number=pr['number'],title=text(pr.get('title',''),1000),
                url=text(pr.get('html_url',''),2000),author=text(pr.get('user',{}).get('login',''),200),
                body=text(pr.get('body') or '',4000))


def capture(prefix, expected, program, binary=None, corpus=None, setup=None):
    """Recapture only this selected program using an explicitly supplied separate binary."""
    main=Path(str(prefix)+'.jsonl')
    complete=all(Path(str(prefix)+suffix).is_file() for suffix in ('.jsonl','.meta.jsonl','.steps'))
    if not complete:
        if not binary or not corpus or not setup:
            raise ValueError('selected program requires main, metadata and steps or an explicit recapture binary/corpus/setup')
        prefix.parent.mkdir(parents=True,exist_ok=True)
        command=[str(binary),str(corpus/(program+'.gcode')),'--setup',str(setup),
                 '--out',str(main),'--meta',str(prefix)+'.meta.jsonl','--steps',str(prefix)+'.steps','--max-seconds','1800']
        result=subprocess.run(command,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=600)
        if result.returncode:
            lines=result.stderr.decode('utf-8',errors='replace').splitlines()
            raise ValueError(lines[0][:500] if lines else f'simulator exit {result.returncode}')
    got,_=recording_lock.entry(main,program)
    if expected is not None and got != expected:
        raise ValueError('selected recapture does not reproduce expected recording hash and summary')
    return main.read_bytes()


def added_before(args, name, profile):
    """Measure new PR program text with the base binary/setup, never a fabricated lock entry.

    A fresh directory prevents reuse across different binaries or PR revisions. Keep
    all three sidecars for the paired pack and for later inspection of failed probes.
    """
    if not args.base_binary or not args.base_setup or not args.corpus:
        raise ValueError('base binary, base setup and current corpus are required for a new-program comparison')
    source = args.corpus / (name + '.gcode')
    program_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    args.base_captures.mkdir(parents=True, exist_ok=True)
    prefix = Path(tempfile.mkdtemp(prefix='added-', dir=args.base_captures)) / name
    data = capture(prefix, None, name, args.base_binary, args.corpus, args.base_setup)
    entry, actual_profile = recording_lock.entry(Path(str(prefix) + '.jsonl'), name)
    if actual_profile != profile:
        raise ValueError('base probe profile differs from the current recording profile')
    # JSON command errors need not cause a nonzero process exit. Do not present a
    # base run that rejected the new program as a valid before measurement. Status
    # 15 is the simulator's normal initializing banner, before commands are read.
    for line in data.splitlines():
        record = json.loads(line)
        if record['t'] != 'tx':
            continue
        text_error = re.match(r'^g2core\[(?:mm|inch)\] err\[(\d+)\]:', record['s'])
        if text_error:
            raise ValueError(f'base firmware rejected a command: status {text_error[1]} at tick {record["k"]}')
        try:
            reply = json.loads(record['s'])
        except ValueError:
            continue
        footer = reply.get('f') if isinstance(reply, dict) else None
        initializing = (isinstance(reply, dict) and isinstance(reply.get('r'), dict)
                        and reply['r'].get('msg') == 'Loading configs from EEPROM')
        if isinstance(footer, list) and len(footer) > 1 and footer[1] != 0 and not (footer[1] == 15 and initializing):
            raise ValueError(f'base firmware rejected a command: status {footer[1]} at tick {record["k"]}')
    # Conversion checks steps against main pulse counts/positions/hashes before we
    # attach any before facts or limit delta to the summary.
    convert([('before', prefix)], title=name)
    measured = scan(name, Path(str(prefix) + '.jsonl'), Path(str(prefix) + '.meta.jsonl'))['violations']
    if hashlib.sha256(source.read_bytes()).hexdigest() != program_hash:
        raise ValueError('new program text changed during the base probe')
    return entry, data, prefix, measured, program_hash


def probe_reason(error, args):
    if isinstance(error, subprocess.TimeoutExpired):
        return 'base simulator exceeded the 600-second wall-time limit'
    reason = error.strerror if isinstance(error, OSError) else str(error)
    for root in (args.base_captures, args.pack_captures, args.captures, args.corpus,
                 args.base_corpus, args.base_setup, args.base_binary):
        if root:
            reason = reason.replace(str(root), '<input>')
    # This field is proposed for a JS-validated service: bound UTF-16 units too.
    return bounded_text((reason.splitlines() or ['base comparison unavailable'])[0], 500)


def generate(args):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', args.repository):
        raise ValueError('invalid repository')
    if not all(re.fullmatch(r'[0-9a-f]{40}', value) for value in (args.commit, args.base_commit)):
        raise ValueError('commit identities must be full lowercase SHA-1 values')
    base=recording_lock.load(args.base_lock)
    expected=recording_lock.load(args.lock)
    if base['profile'] != expected['profile']:
        raise ValueError('base and current timing profiles differ')
    before={p['program']:p for p in base['programs']}
    want={p['program']:p for p in expected['programs']}
    report_error = None
    known=json.loads(args.known.read_text())
    base_known = json.loads(args.base_known.read_text()) if getattr(args, 'base_known', None) else known
    limit_failures = {}
    observed = []
    probe_names = set()
    try:
        observed_report=json.loads(args.report.read_text())
        observed = violations(observed_report)
        probe_names = {v['program'] for v in violations(dict(version=1, violations=observed_report.get('symmetry', [])))}
        added,removed=delta(violations(base_known),observed)
        for kind, evidence in compare_known(observed, violations(known)):
            row = evidence['actual'] if kind == 'CHANGED' else evidence
            limit_failures.setdefault(row['program'], kind.lower() + ' violation: ' + canonical(row).decode().strip())
    except (OSError,ValueError) as error:
        report_error = 'limits report unavailable or invalid: ' + (error.strerror if isinstance(error,OSError) else str(error))
        added,removed=[],[]
        observed=[]
        probe_names=set()
        limit_failures={}
    store=LocalStore(args.store)
    capture_names = {p.relative_to(args.captures).with_suffix('').as_posix() for p in args.captures.rglob('*.jsonl') if not p.name.endswith('.meta.jsonl')}
    # Synthetic symmetry paths are generated by limits_time, not by one corpus file.
    # Keep their evidence separate; no capture/pack failure or corpus total is invented.
    names=sorted(set(before)|set(want)|capture_names)
    extra_names = (probe_names | {v['program'] for v in observed+added+removed} | set(limit_failures)) - set(names)
    limit_only = []
    for name in sorted(extra_names):
        row = dict(program=name, status='failed' if name in limit_failures else 'passed',
                   violations=[v for v in observed if v['program']==name],
                   violations_added=[v for v in added if v['program']==name],
                   violations_removed=[v for v in removed if v['program']==name])
        if name in limit_failures:
            row['failure'] = dict(stage='limits', reason=bounded_text(limit_failures[name], 500), exit_status=1)
        limit_only.append(row)
    run_states={}
    run_summary=args.captures/'summary.json'
    if run_summary.exists():
        run_states={r['program']:r for r in json.loads(run_summary.read_text())['programs']}
    programs=[]
    for name in names:
        a=before.get(name); b=None
        more=[v for v in added if v['program']==name];less=[v for v in removed if v['program']==name]
        item=dict(program=name,status='unchanged',before=a,after=None,first_difference=None,
                  violations_added=more,violations_removed=less,pack=None,image=None,trace=None)
        def failure(stage,reason,code=1):
            item['status']='failed'
            reason = reason.strerror if isinstance(reason, OSError) else str(reason)
            for path_root in (args.base_captures, args.pack_captures, args.captures):
                reason = reason.replace(str(path_root), '<captures>')
            item['failure']=dict(stage=stage,reason=bounded_text((reason.splitlines() or ['operation failed'])[0], 500),exit_status=code)
        path=args.captures/(name+'.jsonl')
        if name in want or name in capture_names:
            try:
                b,profile=recording_lock.entry(path,name)
                if profile != expected['profile']:
                    raise ValueError('capture profile differs from lock')
                if run_states.get(name,{}).get('status',0):
                    r=run_states[name];failure('run',r.get('error',f"simulator exit {r['status']}"),r['status'])
                elif b != want.get(name):
                    failure('compare','fresh capture differs from current committed lock')
            except (OSError,ValueError) as error:
                failure('run',error)
        item['after']=b
        if item['status'] != 'failed':
            item['status']='added' if a is None and b is not None else 'removed' if a is not None and b is None else 'changed' if a != b or more or less else 'unchanged'
        if report_error and item['status'] != 'failed':
            failure('limits', report_error)
        if name in limit_failures:
            failure('limits', limit_failures[name])
        probe_prefix = None
        probe_data = None
        if item['status'] == 'added':
            try:
                measured, probe_data, probe_prefix, base_violations, program_hash = added_before(args, name, expected['profile'])
                more, less = delta(base_violations, [v for v in observed if v['program'] == name])
                a = measured
                item.update(before=a, violations_added=more, violations_removed=less,
                            base_probe=dict(status='measured', program_sha256=program_hash))
            except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired, StopIteration) as error:
                probe_prefix = None
                probe_data = None
                item['base_probe'] = dict(status='unavailable', reason=probe_reason(error, args))
        if item['status'] != 'unchanged':
            base_data=probe_data
            if a and base_data is None:
                try:
                    base_data=store.get(a['sha256'],a['bytes'])
                except (OSError,ValueError,EOFError):
                    pass
            if base_data is not None and b:
                item['first_difference']=first_difference(base_data,path.read_bytes())
            try:
                runs=[]
                if a:
                    prefix=probe_prefix or args.base_captures/name
                    if probe_data is None:
                        base_data=capture(prefix,a,name,args.base_binary,args.base_corpus,args.base_setup)
                    store.put(base_data);runs.append(('before',prefix))
                if b:
                    prefix=args.pack_captures/name
                    # Gate capture is reused only when its metadata and steps are present; otherwise
                    # recapture separately and verify against the measured gate entry, not the lock.
                    gate=args.captures/name
                    if all(Path(str(gate)+suffix).exists() for suffix in ('.jsonl','.meta.jsonl','.steps')):
                        prefix=gate
                    capture(prefix,b,name,args.binary,args.corpus,args.setup)
                    runs.append(('after',prefix))
                if a and b and base_data is not None:
                    item['first_difference']=first_difference(base_data,path.read_bytes())
                if not runs:
                    raise ValueError('no captured program for limit-only result')
                pack=convert(runs,title=name)
                if a and b:
                    window = difference_window(item, pack[0]['hz'], pack[0]['end'])
                    if window is not None:
                        pack[0]['bookmarks'] = [['First difference', *window]]
                item['image'] = store.put(make_image(pack,item,store))
                if args.lod:
                    pack=build_index(pack,store)
                item['pack']=store.put(canonical(pack))
            except (OSError,ValueError,KeyError,TypeError,subprocess.TimeoutExpired) as error:
                if item['status'] != 'failed':
                    failure('compare',str(error).replace(str(args.base_captures),'base-captures').replace(str(args.pack_captures),'pack-captures').replace(str(args.captures),'captures'))
        programs.append(item)
    from traces import build_traces
    tasks = [(p['program'], p['after'], args.captures, args.pack_captures, args.binary, args.corpus, args.setup, args.store)
             for p in programs if p['after'] is not None]
    by_name = {p['program']: p for p in programs}
    for name, key, error in build_traces(tasks, getattr(args, 'jobs', 6)):
        p = by_name[name]; p['trace'] = key
        if error and p['status'] != 'failed':
            p['status'] = 'failed'
            p['failure'] = dict(stage='compare', reason=bounded_text('trace unavailable: ' + (error.splitlines() or ['unknown error'])[0], 500), exit_status=1)
    result=dict(schema=1,repository=args.repository,commit=args.commit,base_commit=args.base_commit,
                profile={k:expected['profile'][k] for k in ('name','dda_hz')},
                totals=dict(programs=len(programs),changed=sum(p['status']=='added' or p['before']!=p['after'] for p in programs),
                            failed=sum(p['status']=='failed' for p in programs),
                            violations_added=sum(len(p['violations_added']) for p in programs),
                            violations_removed=sum(len(p['violations_removed']) for p in programs)),programs=programs)
    if getattr(args, 'source_root', None):
        from motion_coverage import measure
        result['coverage'] = measure(args.source_root, args.base_commit, args.commit, args.captures)
    if limit_only:
        result['limit_only'] = limit_only
    if args.event:
        pr=pull_request(json.loads(args.event.read_text()))
        if pr is not None:result['pull_request']=pr
    data=canonical(result)
    if len(data)>256*1024:
        raise ValueError('run summary exceeds contract limit of 256 KiB')
    return data


def local_markdown(value):
    return facts_table(value)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('base-lock','lock','captures','report','known','store','out','base-captures','pack-captures'):
        parser.add_argument('--'+key,type=Path,required=True)
    for key in ('binary','corpus','setup','base-binary','base-corpus','base-setup','event','base-known'):
        parser.add_argument('--'+key,type=Path)
    for key in ('repository','commit','base-commit'):
        parser.add_argument('--'+key,required=True)
    parser.add_argument('--lod',action='store_true')
    parser.add_argument('--source-root',type=Path,help='git worktree for prose-independent coverage note')
    parser.add_argument('--jobs',type=int,default=6,help='parallel single-run trace conversions (1–32)')
    args=parser.parse_args()
    if not all(re.fullmatch('[0-9a-f]{40}',v) for v in (args.commit,args.base_commit)):
        parser.error('commit identities must be 40 lowercase hex characters')
    args.out.parent.mkdir(parents=True,exist_ok=True)
    data = generate(args)
    args.out.write_bytes(data)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a', encoding='utf-8') as stream:
            stream.write(local_markdown(json.loads(data)))
    print(args.out)


if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,TypeError) as error:sys.exit(f'summary: {error}')
