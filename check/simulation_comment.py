# SPDX-License-Identifier: GPL-2.0-only
"""Bounded issue announcements/results; no issue prose or code is reflected."""
from request_snapshot import sha,validate_manifest
from store import canonical
from run_display import cell
from publish import links,origin


def marker(m):return '<!-- g2emu-simulation:'+str(m['run_id'])+'-'+str(m['run_attempt'])+' -->'


def announcement(m):
    validate_manifest(m)
    url='https://github.com/'+m['repository']+'/actions/runs/'+str(m['run_id'])+'/attempts/'+str(m['run_attempt'])
    return (marker(m)+'\nSimulation requested; waiting for one approved reviewer. '
            '[Review the frozen inputs and approve this run]('+url+').\n\n'
            'Request SHA-256: `'+sha(canonical(m))+'`\n\nReproducer SHA-256: `'+m['gcode_sha256']+'`\n\n'
            + ('Control SHA-256: `'+m['control_sha256']+'`\n\n' if m['control_sha256'] else '')
            + 'Tested firmware: `'+m['commit']+'`. Standard setup; reported settings are context only. '
            'Later issue edits do not change this request. Inputs are in the simulation-request artifact on this run.\n')


def evidence_value(v, key):
    value = v[key]
    if type(value) not in (int, float):
        return str(value)
    unit = ''
    if v.get('check') in ('A', 'C', 'D', 'I') and key in ('step', 'bound', 'uncertainty', 'planner_step', 'direction_excess'):
        axis = str(v.get('axis', '')).upper()
        unit = ' mm/min' if axis in ('X', 'Y', 'Z') else ' deg/min' if axis in ('A', 'B', 'C') else ''
    elif v.get('check') == 'B' and key in ('forward', 'reverse', 'delta', 'tolerance'):
        unit = ' s'
    return format(value, '.4g') + unit


def result(m,s,service,run_id):
    validate_manifest(m)
    if s['simulation']['request_sha256']!=sha(canonical(m)):raise ValueError('result does not match request')
    addresses=dict(links(s,run_id,service))
    limited=sum(bool(p['violations_added']) for p in s['programs'])
    unavailable=sum(p['status']=='failed' and p.get('failure',{}).get('stage')!='limits' for p in s['programs'])
    text=marker(m)+'\n**Simulation result**: '+str(len(s['programs']))+(' submitted program: ' if len(s['programs'])==1 else ' submitted programs: ')+str(limited)+' with a limit violation, '+str(unavailable)+' could not be run. [Open the run]('+addresses['run']+').\n\n'
    text+='Firmware `'+m['commit']+'`; standard setup. A clean scan does not establish that the reported bug is absent.\n\n'
    for p in s['programs']:
        failure=p.get('failure') or {}
        if p['status']=='failed' and failure.get('stage')!='limits':
            verdict='could not be run: '+failure.get('reason','unknown reason')
        elif p['violations_added']:
            verdict='limit violation observed'
        else:
            verdict='measured; no limit violations observed'
        text+='**'+cell(p['program'])+'**: '+cell(verdict)+'. '
        text+='[Trace]('+addresses[p['program']]+')\n\n'
        if p.get('image'):text+='[!['+p['program']+']('+origin(service)+'/i/sha256/'+p['image']+'.svg)]('+addresses[p['program']]+')\n\n'
        violations=p['violations_added']
        if violations:
            text+='| Check | Tick | Time (s) | Axis | Evidence |\n|---|---|---|---|---|\n'
            for v in violations[:50]:
                evidence=', '.join(k+'='+evidence_value(v,k) for k in sorted(v) if k not in ('program','check','tick','axis'))
                text+='| '+' | '.join(cell(x) for x in (v.get('check',''),v.get('tick',''),format(v['tick']/s['profile']['dda_hz'],'.4g') if 'tick' in v else '',v.get('axis',''),evidence))+' |\n'
            if len(violations)>50:text+='\nShowing 50 violations; the run contains all '+str(len(violations))+'.\n'
            text+='\n'
    if s['simulation']['overlay']:
        text+='[![control and reproducer]('+origin(service)+'/i/sha256/'+s['simulation']['overlay_image']+'.svg)]('+addresses['run']+'&overlay=1)\n'
    if len(text)>60000:raise ValueError('simulation comment exceeds size bound')
    return text
