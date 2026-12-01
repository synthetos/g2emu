#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compute motion coverage from git paths and capture hashes, never PR prose."""
import argparse,json,re,subprocess
from pathlib import Path
from store import digest
NOTE='Motion-affecting sources changed, but no corpus recording changed and no reproducer was added; review coverage.'


def motion(path):
    return (path.startswith('g2core/') and Path(path).suffix in ('.c','.cpp','.h','.hpp','.mk')) or path.startswith('sim/host/') or path=='sim/Makefile'


def measure(repo,base,head,captures):
    for rev in (base,head):
        if not re.fullmatch('[a-f0-9]{40}',rev):raise ValueError('invalid coverage revision')
    def git(*args):return subprocess.check_output(['git','-C',str(repo),*args])
    paths=git('diff','--name-only','-z',base,head,'--').decode().split('\0')
    old=json.loads(git('show',base+':sim/recordings.lock.json'))
    before={p['program']:p['sha256'] for p in old['programs']}
    def corpus(rev):
        return {p for p in git('ls-tree','-r','--name-only','-z',rev,'--','sim/corpus').decode().split('\0') if p.endswith('.gcode') and not Path(p).name.startswith('_')}
    current={p.relative_to(captures).with_suffix('').as_posix():digest(p.read_bytes()) for p in Path(captures).rglob('*.jsonl') if not p.name.endswith('.meta.jsonl')}
    return dict(motion_sources_changed=any(motion(p) for p in paths),recordings_changed=sum(before.get(n)!=h for n,h in current.items())+len(set(before)-set(current)),programs_added=len(corpus(head)-corpus(base)))


def note(value):
    return NOTE if value and value['motion_sources_changed'] and not value['recordings_changed'] and not value['programs_added'] else ''


def main():
    import os
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('repo','base','head','captures'):p.add_argument('--'+k,required=True)
    p.add_argument('--out',type=Path);a=p.parse_args();v=measure(Path(a.repo),a.base,a.head,Path(a.captures))
    if a.out:a.out.write_text(json.dumps(v,sort_keys=True)+'\n')
    message=note(v) or 'Motion coverage: '+str(v['recordings_changed'])+' recordings changed; '+str(v['programs_added'])+' programs added.'
    print(message)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:f.write(message+'\n')
if __name__=='__main__':main()
