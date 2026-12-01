#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Create/update one marked motion comment, using facts and immutable image links."""
import argparse
import json
import os
from pathlib import Path
import sys
from urllib.request import Request, build_opener
from urllib.error import HTTPError, URLError
from publish import NoRedirect, origin, identifiers, links
from preview import program_name
from run_display import facts_table
from store import valid_hash

MARKER='<!-- g2emu-motion-summary -->'


def body(summary, service, run_id, contributor=False):
    items=links(summary,run_id,service) if service else None
    addresses=dict(items[1:]) if items else None
    notice='Measurements were produced by the contributor’s run and were not re-run by the base repository.\n\n' if contributor else ''
    text=MARKER+'\n'+facts_table(summary,addresses,items[0][1] if items else None)
    if notice:
        first, rest = text.split('\n', 2)[1:]
        text=MARKER+'\n'+first+'\n\n'+notice+rest
    pictures=0
    for p in summary['programs']:
        if p['status']=='unchanged': continue
        name=program_name(p['program'])
        if not service: continue
        if not text.endswith('\n\n'): text+='\n'
        if p.get('image') and pictures<12:
            key=valid_hash(p['image'])
            text+=f'[![{name}]({origin(service)}/i/sha256/{key}.svg)]({addresses[name]})\n\n'
            pictures+=1
        else:
            text+=f'[{name}]({addresses[name]})\n\n'
    if len(text)>60000: raise ValueError('comment exceeds 60000 characters')
    return text


def update(text, repo, number, token, api='https://api.github.com', marker=MARKER):
    identifiers({'repository':repo},'check')
    if type(number) is not int or number<=0: raise ValueError('invalid pull request number')
    if not token or '\n' in token or '\r' in token: raise ValueError('invalid GitHub token')
    api=origin(api);opener=build_opener(NoRedirect())
    def request(method,path,value=None):
        data=json.dumps(value).encode() if value is not None else None
        req=Request(api+path,data=data,method=method,headers={
            'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json',
            'Content-Type':'application/json','X-GitHub-Api-Version':'2022-11-28'})
        try:
            with opener.open(req,timeout=30) as response:
                raw=response.read(4*1024*1024+1)
                if len(raw)>4*1024*1024: raise ValueError('GitHub response too large')
                return json.loads(raw)
        except HTTPError as error:
            code=error.code;error.close();raise ValueError(f'GitHub request failed: HTTP {code}') from None
        except URLError: raise ValueError('GitHub connection failed') from None
    path=f'/repos/{repo}/issues/{number}/comments'
    for page in range(1,101):
        rows=request('GET',path+f'?per_page=100&page={page}')
        if not isinstance(rows,list): raise ValueError('invalid comment list')
        for row in rows:
            if row.get('user',{}).get('login')=='github-actions[bot]' and row.get('body','').startswith(marker+'\n'):
                cid=row['id']
                if type(cid) is not int or cid<=0: raise ValueError('invalid comment id')
                return request('PATCH',f'/repos/{repo}/issues/comments/{cid}',{'body':text})
        if len(rows)<100:
            return request('POST',path,{'body':text})
    raise ValueError('comment pagination limit reached')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--summary',type=Path,required=True)
    p.add_argument('--service',default='')
    p.add_argument('--run-id',required=True)
    p.add_argument('--contributor-run',action='store_true')
    p.add_argument('--api',default=os.environ.get('GITHUB_API_URL','https://api.github.com'))
    args=p.parse_args();summary=json.loads(args.summary.read_text())
    text=body(summary,args.service,args.run_id,args.contributor_run)
    print(text,end='')
    token=os.environ.get('GH_TOKEN')
    if not args.service or not token:
        print('comment skipped: service address or GitHub token is absent');return
    repo=os.environ['GITHUB_REPOSITORY']
    number=int(os.environ['G2VIEW_PR_NUMBER'])
    if summary['repository']!=repo or summary.get('pull_request',{}).get('number')!=number:
        raise ValueError('summary does not match trusted repository and pull request')
    update(text,repo,number,token,args.api)


if __name__=='__main__':
    try: main()
    except (OSError,ValueError,KeyError,TypeError) as error: sys.exit(f'comment: {error}')
