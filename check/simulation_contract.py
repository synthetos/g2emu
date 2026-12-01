# SPDX-License-Identifier: GPL-2.0-only
"""Closed simulation result validation before a privileged publication job."""
import math
from request_snapshot import sha
from store import canonical,valid_hash
from recording_lock import ENTRY_KEYS


def only(value,keys):
    if not isinstance(value,dict) or set(value)!=set(keys):raise ValueError('unexpected simulation fields')


def uint(value):
    if type(value) is not int or not 0<=value<=9007199254740991:raise ValueError('invalid simulation integer')


def validate(s,m):
    only(s,('schema','repository','commit','base_commit','profile','programs','simulation','totals'))
    if s['schema']!=1 or s['repository']!=m['repository'] or s['commit']!=m['commit'] or s['base_commit']!=m['commit']:raise ValueError('simulation identity mismatch')
    only(s['simulation'],('issue_number','source_comment_id','request_sha256','gcode_sha256','control_sha256','setup_sha256','tools_commit','overlay','overlay_image'))
    for k in ('issue_number','source_comment_id','gcode_sha256','control_sha256','setup_sha256','tools_commit'):
        if s['simulation'][k]!=m[k]:raise ValueError('simulation request mismatch')
    if s['simulation']['request_sha256']!=sha(canonical(m)):raise ValueError('simulation hash mismatch')
    only(s['profile'],('name','dda_hz'));uint(s['profile']['dda_hz'])
    if s['profile'] not in ({'name':'gquintic','dda_hz':400000},{'name':'due','dda_hz':100000}):raise ValueError('invalid simulation profile')
    names=['submitted/reproducer']+(['submitted/control'] if m['control_sha256'] else [])
    if not isinstance(s['programs'],list) or [p.get('program') for p in s['programs']]!=names:raise ValueError('invalid simulation programs')
    for p in s['programs']:
        keys={'program','status','before','after','first_difference','pack','image','trace','violations_added','violations_removed'}
        only(p,keys|({'failure'} if p['status']=='failed' else set()))
        if p['status'] not in ('measured','failed') or any(p[k] is not None for k in ('before','first_difference','pack')) or p['violations_removed']!=[]:raise ValueError('invalid simulation comparison')
        for k in ('image','trace'):
            if p[k] is not None:valid_hash(p[k])
        if p['status']=='measured' and (p['trace'] is None or p['image'] is None or p['after'] is None):raise ValueError('missing measured trace')
        if p['after'] is not None:
            a=p['after'];only(a,ENTRY_KEYS);valid_hash(a['sha256'])
            if a['program']!=p['program']:raise ValueError('capture name mismatch')
            for k in ('bytes','records','segments','end_tick'):uint(a[k])
            if not isinstance(a['final_steps'],list) or not 1<=len(a['final_steps'])<=16 or any(type(n) is not int or abs(n)>9007199254740991 for n in a['final_steps']):raise ValueError('invalid final steps')
        v=p['violations_added']
        if not isinstance(v,list) or len(v)>1000:raise ValueError('invalid violations')
        for item in v:
            if not isinstance(item,dict) or len(item)>32:raise ValueError('invalid violation')
            for k,value in item.items():
                if len(k)>100 or not (value is None or type(value) in (str,int,float,bool)):raise ValueError('invalid violation field')
                if isinstance(value,str) and len(value.encode('utf-16-le'))//2>1000:raise ValueError('violation too long')
                if type(value) in (int,float) and not math.isfinite(value):raise ValueError('nonfinite violation')
        if p['status']=='failed':
            f=p['failure'];only(f,('stage','reason','exit_status'))
            if f['stage'] not in ('run','compare','limits') or not isinstance(f['reason'],str) or len(f['reason'].encode('utf-16-le'))//2>500 or type(f['exit_status']) is not int:raise ValueError('invalid failure')
    overlay=s['simulation']['overlay']
    if overlay is not None:
        valid_hash(overlay)
        if len(names)!=2 or any(p['trace'] is None for p in s['programs']):raise ValueError('overlay requires two captures')
    image=s['simulation']['overlay_image']
    if (overlay is None)!=(image is None):raise ValueError('overlay image mismatch')
    if image is not None:valid_hash(image)
    expected=dict(programs=len(names),changed=0,failed=sum(p['status']=='failed' for p in s['programs']),violations_added=sum(len(p['violations_added']) for p in s['programs']),violations_removed=0)
    if s['totals']!=expected:raise ValueError('simulation totals mismatch')
    return s
