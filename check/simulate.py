#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run frozen submitted programs as simulator data, with bounded captures."""
import argparse
import json
import os
from pathlib import Path
import resource
import re
import signal
import subprocess
import time
from request_snapshot import verify, bounded, sha
from store import LocalStore, canonical
from text_bounds import bounded_text
from recording_lock import entry
from viewpack import convert
from viewpack_lod import build_index
from limits_core import scan
from preview import render

OUTPUT_LIMIT=256*1024*1024


def limits():
    resource.setrlimit(resource.RLIMIT_CPU,(120,120))
    resource.setrlimit(resource.RLIMIT_AS,(1024*1024*1024,1024*1024*1024))
    resource.setrlimit(resource.RLIMIT_FSIZE,(OUTPUT_LIMIT,OUTPUT_LIMIT))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))


def run_piece(source,binary,setup,prefix,timeout=120):
    bounded(Path(source).read_text(encoding='ascii'));prefix.parent.mkdir(parents=True,exist_ok=True)
    cmd=[str(Path(binary).resolve()),str(Path(source).resolve()),'--setup',str(Path(setup).resolve()),'--out',str(prefix)+'.jsonl','--meta',str(prefix)+'.meta.jsonl','--steps',str(prefix)+'.steps','--max-seconds','1800']
    with open(str(prefix)+'.stderr','wb') as errors:
        process=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=errors,env={'PATH':'/usr/bin:/bin','LANG':'C','LC_ALL':'C'},start_new_session=True,preexec_fn=limits)
        start=time.monotonic()
        try:
            while process.poll() is None:
                if time.monotonic()-start>timeout:raise ValueError('simulator exceeded wall-time limit')
                if sum(p.stat().st_size for p in prefix.parent.iterdir() if p.is_file())>OUTPUT_LIMIT:raise ValueError('capture output exceeds 256 MiB')
                time.sleep(.05)
            if process.returncode:raise ValueError('simulator exited with code '+str(process.returncode))
        finally:
            if process.poll() is None:os.killpg(process.pid,signal.SIGKILL)
            process.wait()
    if sum(p.stat().st_size for p in prefix.parent.iterdir() if p.is_file())>OUTPUT_LIMIT:raise ValueError('capture output exceeds 256 MiB')
    # Protocol errors are machine-readable failures, not a successful measurement.
    for line in Path(str(prefix)+'.jsonl').read_text().splitlines():
        record=json.loads(line)
        if record.get('t')=='tx':
            text=record.get('s','')
            if re.match(r'^g2core\[(?:mm|inch)\] err\[\d+\]:',text):raise ValueError('simulator rejected a submitted command')
            try:reply=json.loads(text)
            except (ValueError,TypeError):continue
            footer=reply.get('f') if isinstance(reply,dict) else None
            initializing = isinstance(reply,dict) and isinstance(reply.get('r'),dict) and reply['r'].get('msg')=='Loading configs from EEPROM'
            if isinstance(footer,list) and len(footer)>1 and footer[1]!=0 and not (footer[1]==15 and initializing):raise ValueError('simulator rejected a submitted command (status '+str(footer[1])+')')


def simulate(snapshot,binary,setup,output,profile,timeout=120):
    snapshot=Path(snapshot);m=verify(snapshot);output=Path(output);output.mkdir(parents=True,exist_ok=False)
    if sha(Path(setup).read_bytes())!=m['setup_sha256']:raise ValueError('setup hash mismatch')
    profile={k:profile[k] for k in ('name','dda_hz')}
    store=LocalStore(output/'objects');programs=[];runs=[]
    for label,filename in [('reproducer','reproducer.gcode')]+([('control','control.gcode')] if m['control_sha256'] else []):
        name='submitted/'+label;prefix=output/'captures'/label/'capture'
        p=dict(program=name,status='measured',before=None,after=None,first_difference=None,pack=None,image=None,trace=None,violations_added=[],violations_removed=[])
        stage='run'
        try:
            run_piece(snapshot/filename,binary,setup,prefix,timeout)
            p['after'],measured=entry(Path(str(prefix)+'.jsonl'),name)
            if any(measured[k]!=profile[k] for k in profile):raise ValueError('capture profile mismatch')
            stage='limits';p['violations_added']=scan(name,Path(str(prefix)+'.jsonl'),Path(str(prefix)+'.meta.jsonl'))['violations']
            stage='compare';pack=convert([(label,prefix)],title=name)
            p['trace']=store.put(canonical(build_index(pack,store)))
            p['image']=store.put(render(pack,name,[0,pack[0]['end']]))
            runs.append((label,prefix))
            if p['violations_added']:
                p['status']='failed';p['failure']=dict(stage='limits',reason='observed '+str(len(p['violations_added']))+' limit violations',exit_status=1)
        except (OSError,ValueError,KeyError,TypeError) as error:
            p['status']='failed'
            # Do not reflect command text, machine paths or untrusted stderr.
            reason=str(error) if isinstance(error,ValueError) else 'capture could not be processed'
            p['failure']=dict(stage=stage,reason=bounded_text(reason,500),exit_status=1)
        programs.append(p)
    overlay=None; overlay_image=None
    if len(runs)==2:
        pack=convert(sorted(runs),title='submitted/control-and-reproducer')
        overlay=store.put(canonical(build_index(pack,store)))
        overlay_image=store.put(render(pack,'submitted/control-and-reproducer',[0,pack[0]['end']]))
    sim=dict(issue_number=m['issue_number'],source_comment_id=m['source_comment_id'],request_sha256=sha(canonical(m)),gcode_sha256=m['gcode_sha256'],control_sha256=m['control_sha256'],setup_sha256=m['setup_sha256'],tools_commit=m['tools_commit'],overlay=overlay,overlay_image=overlay_image)
    result=dict(schema=1,repository=m['repository'],commit=m['commit'],base_commit=m['commit'],profile=profile,programs=programs,simulation=sim,
                totals=dict(programs=len(programs),changed=0,failed=sum(p['status']=='failed' for p in programs),violations_added=sum(len(p['violations_added']) for p in programs),violations_removed=0))
    (output/'summary.json').write_bytes(canonical(result));return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ('snapshot','binary','setup','output','profile-file'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();simulate(a.snapshot,a.binary,a.setup,a.output,json.loads(a.profile_file.read_bytes())['profile'])

if __name__=='__main__':
    try:main()
    except (ValueError,OSError,KeyError,TypeError):raise SystemExit('simulation failed: invalid inputs or capture')
