#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Validate opaque fork artifacts against trusted workflow-run and PR API metadata."""
import argparse
import json
import os
import math
import re
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from pathlib import Path
import sys
from store import LocalStore, valid_hash, canonical
from preview import validate_image, program_name
from publish import NoRedirect, origin
from summary import pull_request
from recording_lock import ENTRY_KEYS


MAX_INT=9007199254740991


def integer(value, low=0, high=MAX_INT):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('invalid measurement integer')
    return value


def measurements(value):
    if type(value.get('schema')) is not int or value['schema'] != 1:
        raise ValueError('unsupported summary schema')
    profile=value['profile']
    if profile not in ({'name':'gquintic','dda_hz':400000},{'name':'due','dda_hz':100000}):
        raise ValueError('invalid measurement profile')
    if type(profile['dda_hz']) is not int:raise ValueError('invalid rate')
    rows=value['programs']
    if not isinstance(rows,list) or len(rows)>1000:raise ValueError('invalid program list')
    seen=set();clean=[]
    def evidence(v):
        numeric={'step','bound','uncertainty','planner_step','direction_excess','forward','reverse','delta','tolerance'}
        if not isinstance(v,dict) or set(v)-numeric-{'program','check','axis','phase','tick'}:
            raise ValueError('invalid violation fields')
        program_name(v['program'])
        if v['check'] not in ('A','B','C','I'):raise ValueError('invalid violation check')
        for key,item in v.items():
            if key in numeric:
                if type(item) not in (int,float) or not math.isfinite(item) or abs(item)>MAX_INT:
                    raise ValueError('invalid violation number')
            elif key=='tick':integer(item)
            elif key=='axis' and item not in ('X','Y','Z','A','B','C'):raise ValueError('invalid violation axis')
            elif key=='phase' and (not isinstance(item,str) or not re.fullmatch('[a-z_]{1,32}',item)):
                raise ValueError('invalid violation phase')
    for row in rows:
        name=program_name(row['program'])
        if name in seen:raise ValueError('duplicate program')
        seen.add(name)
        status=row['status']
        if status not in ('unchanged','changed','added','removed','failed'):raise ValueError('invalid status')
        result=dict(program=name,status=status)
        for side in ('before','after'):
            entry=row[side]
            if entry is not None:
                if not isinstance(entry,dict) or set(entry)!=ENTRY_KEYS or entry['program']!=name:raise ValueError('invalid lock entry')
                valid_hash(entry['sha256'])
                integer(entry['bytes'],0,512*1024*1024)
                integer(entry['records'],0,10000000);integer(entry['segments'],0,entry['records'])
                integer(entry['end_tick'])
                if not isinstance(entry['final_steps'],list) or not 1<=len(entry['final_steps'])<=16:raise ValueError('invalid final steps')
                for n in entry['final_steps']:integer(n,-MAX_INT)
            result[side]=entry
        diff=row.get('first_difference')
        if diff is not None:
            if not isinstance(diff,dict) or set(diff)!={'record','tick'}:raise ValueError('invalid first difference')
            integer(diff['record'],0,10000000)
            if diff['tick'] is not None:integer(diff['tick'])
        result['first_difference']=diff
        for field in ('pack','image'):
            result[field]=valid_hash(row[field]) if row.get(field) is not None else None
        if result['image'] and not result['pack']:raise ValueError('image without pack')
        for field in ('violations_added','violations_removed'):
            items=row[field]
            if not isinstance(items,list) or len(items)>1000:raise ValueError('invalid violation list')
            for item in items:
                if not isinstance(item,dict):raise ValueError('invalid violation entry')
                evidence(item)
                if 'program' in item:program_name(item['program'])
            result[field]=items
        if status=='failed':
            failure=row['failure'];stage=failure['stage']
            if stage not in ('run','compare','limits'):raise ValueError('invalid failure stage')
            integer(failure['exit_status'],-255,255)
            if not isinstance(failure.get('reason'),str) or len(failure['reason'])>500:raise ValueError('invalid failure reason')
            # Never echo a contributor's free-form failure string into privileged comments.
            result['failure']=dict(stage=stage,exit_status=failure['exit_status'],reason='Contributor-reported '+stage+' failure')
        clean.append(result)
    totals=dict(programs=len(clean),changed=sum(p['before']!=p['after'] for p in clean),
                failed=sum(p['status']=='failed' for p in clean),
                violations_added=sum(len(p['violations_added']) for p in clean),
                violations_removed=sum(len(p['violations_removed']) for p in clean))
    return dict(schema=1,profile=profile,programs=clean,totals=totals)


def resolve(event, candidates):
    run=event['workflow_run']
    if not isinstance(candidates,list) or len(candidates)!=1:
        return None
    pr=candidates[0]
    if (pr['state']!='open' or pr['head']['sha']!=run['head_sha'] or
        pr['head']['repo']['full_name']!=run['head_repository']['full_name'] or
        pr['head']['ref']!=run['head_branch']):
        return None
    return pr


def candidates(event, repo, token, api):
    run=event['workflow_run']
    query=urlencode({'state':'open','head':run['head_repository']['owner']['login']+':'+run['head_branch'],'per_page':100})
    request=Request(origin(api)+'/repos/'+repo+'/pulls?'+query,headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'})
    with build_opener(NoRedirect()).open(request,timeout=30) as response:
        data=response.read(4*1024*1024+1)
        if len(data)>4*1024*1024:raise ValueError('PR response too large')
    return json.loads(data)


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
    if resolve(event,[pr]) is None:
        raise ValueError('stale or unrelated head branch')
    paths=list(inputs.rglob('*'))
    if len(paths)>10005 or any(p.is_symlink() for p in paths):
        raise ValueError('unsafe artifact paths or object count')
    summary_path=inputs/'run-summary.json'
    if summary_path.stat().st_size>256*1024:raise ValueError('summary too large')
    summary=json.loads(summary_path.read_text())
    summary=measurements(summary)
    for sha in (run['head_sha'],pr['base']['sha']):
        if not re.fullmatch(r'[0-9a-f]{40}',sha):raise ValueError('invalid trusted commit')
    integer(pr['number'],1)
    summary.update(repository=repo,commit=run['head_sha'],base_commit=pr['base']['sha'],pull_request=pull_request({'pull_request':pr}))
    store=LocalStore(inputs/'view-objects');total=0
    for path in paths:
        if not path.is_file() or path==summary_path:continue
        if path.parent!=store.root/'sha256':raise ValueError('unexpected artifact file')
        valid_hash(path.name)
        total+=len(store.get(path.name))
        if total>512*1024*1024:raise ValueError('artifact exceeds unpacked byte budget')
    for program in summary['programs']:
        if program.get('image'):validate_image(store.get(program['image']))
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--event',type=Path,required=True)
    p.add_argument('--api',default=os.environ.get('GITHUB_API_URL','https://api.github.com'))
    p.add_argument('--inputs',type=Path,required=True)
    args=p.parse_args();event=json.loads(args.event.read_text());repo=os.environ['GITHUB_REPOSITORY']
    pr=resolve(event,candidates(event,repo,os.environ['GH_TOKEN'],args.api))
    if pr is None:
        print('fork preview skipped: no unique open pull request at the source head');return
    result=verify(args.inputs,event,pr,repo)
    (args.inputs/'run-summary.json').write_bytes(canonical(result))
    with open(os.environ['GITHUB_ENV'],'a') as out:out.write('G2VIEW_PR_NUMBER='+str(pr['number'])+'\n')
    with open(os.environ['GITHUB_OUTPUT'],'a') as out:out.write('ready=true\n')
    print('fork artifact verified; identity replaced from trusted event and API')


if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,TypeError) as error:sys.exit(f'fork report: {error}')
