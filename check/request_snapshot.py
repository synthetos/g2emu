#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Freeze bounded issue G-code; never evaluate requester text."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from store import canonical, valid_hash

MAX_TEXT = 32768
KEYS = {'schema','repository','issue_number','source_comment_id','requester_id','run_id','run_attempt','commit','tools_commit','setup_sha256','gcode_sha256','control_sha256'}


def sha(data): return hashlib.sha256(data).hexdigest()


def bounded(text):
    if not isinstance(text,str): raise ValueError('program must be text')
    text=text.replace('\r\n','\n')
    if not text.strip() or len(text.encode('utf-8'))>MAX_TEXT: raise ValueError('program is empty or exceeds 32 KiB')
    if any(ord(c)<32 and c not in '\t\n' or ord(c)>126 for c in text): raise ValueError('program contains unsupported characters')
    lines=text.split('\n')
    if len(lines)>2000 or any(len(line)>256 for line in lines): raise ValueError('program exceeds line bounds')
    return text.encode('ascii')


def fences(text):
    found={};active=None;lines=[]
    for line in text.splitlines(keepends=True):
        stripped=line.rstrip('\r\n')
        if stripped.startswith('```'):
            if active is not None:
                if stripped!='```': raise ValueError('nested or ambiguous fence')
                if active in found: raise ValueError('duplicate fence')
                found[active]=''.join(lines);active=None;lines=[]
            else:
                if stripped not in ('```gcode','```control'): raise ValueError('unsupported fence')
                active=stripped[3:]
        elif active is not None: lines.append(line)
        elif stripped.strip(): raise ValueError('unexpected text outside program fence')
    if active is not None: raise ValueError('unterminated fence')
    return found


def form(body, optional=False):
    body=body.replace('\r\n','\n')
    headings=list(re.finditer(r'^### ([^\n]+)\n',body,re.M));sections={}
    for i,m in enumerate(headings):
        label=m[1].strip()
        if label in sections: raise ValueError('duplicate issue field')
        sections[label]=body[m.end():headings[i+1].start() if i+1<len(headings) else len(body)].strip()
    reproducer=sections.get('G-code reproducer','')
    if optional and reproducer in ('','_No response_'): return None
    value=fences(reproducer)
    if set(value)!={'gcode'}: raise ValueError('one reproducer is required')
    if optional and value['gcode'].strip() in ('','_No response_'): return None
    control=sections.get('Control G-code','')
    if control and control!='_No response_':
        c=fences(control)
        if set(c)!={'gcode'}: raise ValueError('one control is allowed')
        value['control']=c['gcode']
    return value


def extract(event, kind):
    if not isinstance(event,dict):raise ValueError('event must be an object')
    issue=event.get('issue',{})
    if issue.get('pull_request') or event.get('sender',{}).get('type')=='Bot': return None
    if kind=='issues' and event.get('action')=='opened':
        body=issue.get('body') or ''
        if not re.search(r'^### G-code reproducer\r?$',body,re.M): return None
        return form(body,optional=True)
    if kind=='issue_comment' and event.get('action')=='created':
        body=event.get('comment',{}).get('body') or ''
        first,_,rest=body.partition('\n')
        if first.rstrip('\r')!='/simulate': return None
        value=fences(rest) if rest.strip() else form(issue.get('body') or '')
        if 'gcode' not in value or set(value)-{'gcode','control'}: raise ValueError('one reproducer and optional control required')
        return value
    return None


def validate_manifest(m):
    if not isinstance(m,dict) or set(m)!=KEYS or (type(m['schema']) is not int or m['schema']!=1): raise ValueError('invalid snapshot manifest')
    if not isinstance(m['repository'],str) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',m['repository']): raise ValueError('invalid repository')
    for k in ('issue_number','requester_id','run_id','run_attempt'):
        if type(m[k]) is not int or m[k]<=0: raise ValueError('invalid manifest identity')
    if m['source_comment_id'] is not None and (type(m['source_comment_id']) is not int or m['source_comment_id']<=0): raise ValueError('invalid comment id')
    for k in ('commit','tools_commit'):
        if not isinstance(m[k],str) or not re.fullmatch('[a-f0-9]{40}',m[k]): raise ValueError('invalid commit')
    for k in ('setup_sha256','gcode_sha256'): valid_hash(m[k])
    if m['control_sha256'] is not None: valid_hash(m['control_sha256'])


def snapshot(event,kind,dest,*,repository,run_id,run_attempt,commit,tools_commit,setup):
    pieces=extract(event,kind)
    if pieces is None:return None
    if event.get('repository',{}).get('full_name')!=repository: raise ValueError('repository mismatch')
    data={k:bounded(v) for k,v in pieces.items()}
    m=dict(schema=1,repository=repository,issue_number=event['issue']['number'],source_comment_id=event['comment']['id'] if kind=='issue_comment' else None,
           requester_id=event['sender']['id'],run_id=int(run_id),run_attempt=int(run_attempt),commit=commit,tools_commit=tools_commit,
           setup_sha256=sha(Path(setup).read_bytes()),gcode_sha256=sha(data['gcode']),control_sha256=sha(data['control']) if 'control' in data else None)
    validate_manifest(m);dest=Path(dest);dest.mkdir(parents=True,exist_ok=False)
    (dest/'reproducer.gcode').write_bytes(data['gcode'])
    if 'control' in data:(dest/'control.gcode').write_bytes(data['control'])
    raw=canonical(m);(dest/'manifest.json').write_bytes(raw);(dest/'request.sha256').write_text(sha(raw)+'\n')
    return m


def verify(root,repository=None,run_id=None,run_attempt=None):
    root=Path(root)
    if root.is_symlink():raise ValueError('symlink snapshot root')
    files=list(root.iterdir())
    if any(p.is_symlink() or not p.is_file() or p.stat().st_size>MAX_TEXT for p in files): raise ValueError('invalid snapshot file')
    m=json.loads((root/'manifest.json').read_bytes());validate_manifest(m)
    allowed={'manifest.json','request.sha256','reproducer.gcode'}|({'control.gcode'} if m['control_sha256'] else set())
    if {p.name for p in files}!=allowed: raise ValueError('unexpected snapshot files')
    if (root/'manifest.json').read_bytes()!=canonical(m):raise ValueError('noncanonical manifest')
    if (root/'request.sha256').read_text()!=sha(canonical(m))+'\n':raise ValueError('manifest hash mismatch')
    for key,name in [('gcode_sha256','reproducer.gcode'),('control_sha256','control.gcode')]:
        if m[key]:
            raw=(root/name).read_bytes()
            if raw!=bounded(raw.decode('ascii')) or sha(raw)!=m[key]:raise ValueError('program hash mismatch')
    for k,want in [('repository',repository),('run_id',run_id),('run_attempt',run_attempt)]:
        if want is not None and m[k]!=want: raise ValueError('snapshot identity mismatch')
    return m


def main():
    import os
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--event',type=Path,required=True);p.add_argument('--kind',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--setup',type=Path,required=True);p.add_argument('--tools-commit',required=True);a=p.parse_args()
    if a.event.stat().st_size>1024*1024:raise ValueError('event exceeds 1 MiB')
    m=snapshot(json.loads(a.event.read_bytes()),a.kind,a.out,repository=os.environ['GITHUB_REPOSITORY'],run_id=os.environ['GITHUB_RUN_ID'],run_attempt=os.environ['GITHUB_RUN_ATTEMPT'],commit=os.environ['GITHUB_SHA'],tools_commit=a.tools_commit,setup=a.setup)
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'],'a') as f:
            f.write('requested='+('true' if m else 'false')+'\n')
            if m:f.write('request_sha256='+sha(canonical(m))+'\n')

if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,OSError,TypeError):raise SystemExit('request rejected: invalid or unsupported snapshot input')
