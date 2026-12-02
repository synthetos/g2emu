# SPDX-License-Identifier: GPL-2.0-only
"""Aggregate publication diagnostics. Never accepts URLs, hashes or credentials."""
from contextlib import contextmanager
import json,math,sys,time
from threading import Lock

class Stats:
    def __init__(self):
        self.lock=Lock();self.started=time.monotonic();self.last=self.started;self.phases={};self.current='preflight';self.active_since=self.started;self.entry('preflight')
    def entry(self,phase):
        return self.phases.setdefault(phase,dict(requests=0,bytes_sent=0,stored=0,existing=0,renewed=0,retried=0,refused=0,transport_errors=0,token_requests=0,seconds=0,latencies=[],responses={}))
    @contextmanager
    def phase(self,name):
        self.current=name;start=time.monotonic();self.active_since=start
        with self.lock:self.entry(name)
        self.emit('phase-start')
        try:yield
        finally:
            with self.lock:self.entry(name)['seconds']+=time.monotonic()-start
            self.emit('phase-complete')
    def record(self,phase,size,status,seconds,outcome=None):
        with self.lock:
            e=self.entry(phase);e['requests']+=1;e['bytes_sent']+=size;e['latencies'].append(seconds)
            key=str(status) if status is not None else 'transport-error';e['responses'][key]=e['responses'].get(key,0)+1
            if phase=='identity':e['token_requests']+=1;e['seconds']+=seconds
            if status is None:e['transport_errors']+=1
            elif not 200<=status<300:e['refused']+=1
            if outcome:e[outcome]+=1
    def add(self,key,value=1,phase=None):
        with self.lock:
            e=self.entry(phase or self.current);e[key]=e.get(key,0)+value
    def progress(self):
        if time.monotonic()-self.last>=15:self.emit('progress')
    def emit(self,event):
        with self.lock:
            phases={}
            for name,e in self.phases.items():
                row={k:v for k,v in e.items() if k!='latencies'};times=sorted(e['latencies']);n=len(times)
                row['seconds']=round(row['seconds'],3)
                row['latency_seconds']=dict(median=round((times[(n-1)//2]+times[n//2])/2,3) if n else None,p95=round(times[max(0,math.ceil(.95*n)-1)],3) if n else None,worst=round(times[-1],3) if n else None)
                phases[name]=row
            totals={k:sum(e[k] for e in self.phases.values()) for k in ('requests','bytes_sent','stored','existing','renewed','retried','refused','transport_errors','token_requests')}
            output=dict(totals=totals,event=event,elapsed_seconds=round(time.monotonic()-self.started,3),phase=self.current,phase_elapsed_seconds=round(time.monotonic()-self.active_since,3),phases=phases)
            self.last=time.monotonic()
        print('publish-stats '+json.dumps(output,sort_keys=True,separators=(',',':')),file=sys.stderr,flush=True)

    def summary(self,success):
        with self.lock:
            objects=[self.phases.get(name,{}) for name in ('dependencies','roots')]
            held=self.phases.get('presence',{}).get('present_objects',0)+sum(e.get('existing',0) for e in objects)
            renewed=sum(e.get('renewed',0) for e in objects)
            stored=sum(e.get('stored',0) for e in objects)
            elapsed=time.monotonic()-self.started
        verdict='Publication complete' if success else 'Publication failed'
        print(f'{verdict}: {held} objects already held, {renewed} renewed, {stored} newly stored; {elapsed:.1f} seconds total.',file=sys.stderr,flush=True)
