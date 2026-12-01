#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Trusted GitHub-side verification, announcement and result publication."""
import argparse,json,os
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,build_opener
from request_snapshot import verify,sha
from simulation_contract import validate
from simulation_comment import announcement,result,marker
from comment import update
from publish import publish,origin,NoRedirect
from store import LocalStore,valid_hash,canonical


def artifact_result(root,m):
    root=Path(root)
    if any(p.is_symlink() for p in (root,root/'objects',root/'objects/sha256')):raise ValueError('symlink result root')
    if {p.name for p in root.iterdir()} not in ({'summary.json','objects'},{'summary.json'}):raise ValueError('invalid result files')
    if (root/'summary.json').is_symlink() or (root/'summary.json').stat().st_size>256*1024:raise ValueError('invalid result summary')
    s=validate(json.loads((root/'summary.json').read_bytes()),m)
    store=LocalStore(root/'objects');files=list((root/'objects').rglob('*'))
    if len(files)>10001 or any(p.is_symlink() for p in files):raise ValueError('invalid object store')
    objects=[p for p in files if p.is_file()]
    if sum(p.stat().st_size for p in objects)>128*1024*1024:raise ValueError('result exceeds object budget')
    for p in objects:
        if p.parent!=store.root/'sha256' or p.stat().st_size>8*1024*1024:raise ValueError('invalid object file')
        valid_hash(p.name)
    return s,store


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['verify','announce','publish']);p.add_argument('--snapshot',type=Path,required=True);p.add_argument('--results',type=Path);a=p.parse_args()
    m=verify(a.snapshot,os.environ['GITHUB_REPOSITORY'],int(os.environ['GITHUB_RUN_ID']),int(os.environ['GITHUB_RUN_ATTEMPT']))
    if m['commit']!=os.environ['GITHUB_SHA'] or m['tools_commit']!=os.environ['SIM_TOOLS_COMMIT']:raise ValueError('workflow identity mismatch')
    if sha(canonical(m))!=os.environ['SIM_REQUEST_SHA256']:raise ValueError('approved digest mismatch')
    if a.action=='verify':return
    if a.action=='announce':text=announcement(m)
    else:
        s,store=artifact_result(a.results,m)
        service=origin(os.environ['G2VIEW_SERVICE'])
        if os.environ.get('G2VIEW_AUDIENCE','g2view')!='g2view':raise ValueError('wrong service audience')
        url=os.environ['ACTIONS_ID_TOKEN_REQUEST_URL']
        request=Request(url+('&' if '?' in url else '?')+urlencode({'audience':'g2view'}),headers={'Authorization':'Bearer '+os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
        with build_opener(NoRedirect()).open(request,timeout=30) as response:
            raw=response.read(65537)
            if len(raw)>65536:raise ValueError('identity response too large')
            token=json.loads(raw)['value']
        # No token or input-derived text is logged, including workflow commands.
        run_id=str(m['run_id'])+'-'+str(m['run_attempt'])
        publish(s,store,service,token,run_id);text=result(m,s,service,run_id)
        if os.environ.get('GITHUB_STEP_SUMMARY'):Path(os.environ['GITHUB_STEP_SUMMARY']).write_text(text.split('\n',1)[1])
    update(text,m['repository'],m['issue_number'],os.environ['GH_TOKEN'],marker=marker(m))

if __name__=='__main__':
    try:main()
    except (ValueError,OSError,KeyError,TypeError):raise SystemExit('simulation workflow rejected invalid inputs or service response')
