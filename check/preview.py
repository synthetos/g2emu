#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Bounded, deterministic SVG previews from numeric view-pack data only."""
import argparse
import json
import math
from pathlib import Path
import re
import sys

from store import LocalStore
from run_display import difference_window


def program_name(name):
    if not isinstance(name, str) or len(name) > 200 or not re.fullmatch(r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*', name) or any(p in ('.', '..') for p in name.split('/')):
        raise ValueError('invalid corpus program name')
    return name


def load_pack(value, store, window):
    """Resolve only intersecting detail slices; predecessor retains the first interval."""
    if isinstance(value, list):
        return value
    if value.get('kind') != 'viewpack-index' or value.get('schema') != 1:
        raise ValueError('unsupported view-pack index')
    lanes = []
    for info in value['lanes']:
        if info['kind'] != 'pulses':
            if info['kind'] == 'spans':
                lanes.append(json.loads(store.get(info['object'], info['bytes'])) if 'object' in info else info)
            continue
        for ref in value['detail']:
            if ref['lane'] != info['lane'] or ref['end'] <= window[0] or ref['start'] > window[1]:
                continue
            piece = json.loads(store.get(ref['sha256'], ref['bytes']))
            tick, direction = piece['start'], 0
            points = [piece['predecessor']] if piece['predecessor'] is not None else []
            flips = set(piece['flips'])
            for i, delta in enumerate(piece['d']):
                tick += delta
                if i in flips:
                    direction ^= 1
                points.append([tick, direction])
            if points:
                lanes.append(dict(info, d=[points[0][0]]+[b[0]-a[0] for a,b in zip(points,points[1:])], flips=[]))
    return [value['meta']] + lanes


def nice_step(value):
    if value <= 0:return 1
    power=10**math.floor(math.log10(value))
    return next(n*power for n in (1,2,2.5,5,10) if n*power>=value*(1-1e-12))


def time_ticks(lo, hi, hz):
    start,stop=lo*1000/hz,hi*1000/hz
    step=max(1,nice_step((stop-start)/4))
    first=math.ceil(start/step)*step
    values=[first+i*step for i in range(5) if first+i*step<=stop]
    return values[:4]


def render(pack, name, window):
    program_name(name)
    meta = pack[0]
    hz = meta['hz']
    lo, hi = window
    if type(hz) is not int or hz <= 0 or any(type(t) is not int for t in window) or not 0 <= lo <= hi <= meta['end']:
        raise ValueError('invalid preview window')
    hi = max(lo+1, hi)
    curves = []
    boundaries = set()
    for lane in pack[1:]:
        if lane['kind'] == 'spans':
            for a,b,*_ in lane['items']:
                boundaries.update(t for t in (a,b) if lo <= t <= hi)
        if lane['kind'] != 'pulses':
            continue
        scale, unit = lane['steps_per_unit'], lane['unit']
        if unit not in ('mm','deg') or not isinstance(scale,(int,float)) or not math.isfinite(scale) or scale <= 0:
            raise ValueError('invalid pulse scale')
        run = lane['run']
        if type(run) is not int or not 0 <= run < len(meta['runs']) or meta['runs'][run] not in ('before','after','run','control','reproducer'):
            raise ValueError('unsupported preview run labels')
        tick = 0
        points = []
        for i, delta in enumerate(lane['d']):
            if type(delta) is not int or delta < 0 or (i and delta == 0):
                raise ValueError('invalid pulse interval')
            tick += delta
            if i and lo <= tick <= hi:
                speed = 60*hz/(scale*delta)
                if not math.isfinite(speed):
                    raise ValueError('invalid pulse speed')
                points.append((tick,speed))
        if points:
            curves.append((unit,meta['runs'][run],points))
    if len(curves) > 100:
        raise ValueError('too many preview curves')
    units = sorted({unit for unit,_,_ in curves}) or ['mm']
    height = 80+220*len(units)
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="960" height="{height}" viewBox="0 0 960 {height}">',
           f'<rect width="960" height="{height}" fill="#ffffff" stroke="#555555"/>',
           f'<text x="60" y="24" fill="#222222" font-size="14">{name}</text>',
           ]
    labels = ['before','after'] if set(meta['runs']) <= {'before','after'} else meta['runs']
    if any(label not in ('before','after','run','control','reproducer') for label in labels): raise ValueError('unsupported preview labels')
    for i,label in enumerate(labels):
        color = '#c2410c' if label in ('before','control') else '#0f766e'
        svg.append(f'<text x="{60+110*i}" y="46" fill="{color}" font-size="13">{label}</text>')
    columns = max(1, min(840, 1200//max(1,len(curves))))
    def x(t): return 70+840*(t-lo)/(hi-lo)
    for panel, unit in enumerate(units):
        top = 70+220*panel
        subset = [(run,points) for u,run,points in curves if u==unit]
        maximum = max((v for _,ps in subset for _,v in ps), default=1) or 1
        step=nice_step(maximum/3)
        maximum=math.ceil(maximum/step)*step
        def y(v): return top+150-150*v/maximum
        svg.append(f'<path d="M70 {top} V{top+150} H910" fill="none" stroke="#555555"/>')
        svg.append(f'<text x="70" y="{top-8}" fill="#222222" font-size="12">{unit}/min</text>')
        for i in range(round(maximum/step)+1):
            value=i*step
            svg.append(f'<text x="5" y="{y(value):.2f}" fill="#222222" font-size="11">{value:g}</text>')
        # At most one block boundary per pixel, capped to keep the image bounded.
        boundary_columns = sorted({round(x(t)) for t in boundaries})
        if len(boundary_columns)>80:
            boundary_columns=boundary_columns[::math.ceil(len(boundary_columns)/80)]
        for col in boundary_columns:
            svg.append(f'<path d="M{col} {top} V{top+150}" stroke="#bbbbbb" stroke-dasharray="3 3"/>')
        for run, points in subset:
            buckets = {}
            for tick,speed in points:
                col = min(columns-1,int((tick-lo)*columns/(hi-lo)))
                low,high=buckets.get(col,((tick,speed),(tick,speed)))
                if speed<low[1]: low=(tick,speed)
                if speed>high[1]: high=(tick,speed)
                buckets[col]=(low,high)
            selected=[]
            for low,high in buckets.values():
                selected.extend(sorted(set((low,high))))
            coords=' '.join(f'{x(t):.2f},{y(v):.2f}' for t,v in selected)
            color='#c2410c' if run in ('before','control') else '#0f766e'
            svg.append(f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="0.8"/>')
        for ms in time_ticks(lo,hi,hz):
            svg.append(f'<text x="{x(ms*hz/1000):.2f}" y="{top+170}" fill="#222222" font-size="11">{ms:g}</text>')
        svg.append(f'<text x="445" y="{top+190}" fill="#222222" font-size="12">time (ms)</text>')
    svg.append('</svg>\n')
    data='\n'.join(svg).encode()
    if len(data)>60000:
        raise ValueError('preview exceeds 60 kB')
    return data


def make_image(pack, program, store):
    meta=pack[0] if isinstance(pack,list) else pack['meta']
    window=difference_window(program,meta['hz'],meta['end'])
    if window is None:
        window=[0,min(meta['end'],round(meta['hz']/5))]
    return render(load_pack(pack,store,window),program['program'],window)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--summary',type=Path,required=True)
    p.add_argument('--store',type=Path,required=True)
    args=p.parse_args();store=LocalStore(args.store)
    summary=json.loads(args.summary.read_text())
    for program in summary['programs']:
        if program.get('pack'):
            pack=json.loads(store.get(program['pack']))
            print(program['program'],store.put(make_image(pack,program,store)))


if __name__=='__main__':
    try: main()
    except (OSError,ValueError,KeyError,TypeError) as error: sys.exit(f'preview: {error}')


def validate_image(data):
    """Reject active or externally referenced SVG before privileged publication."""
    import xml.etree.ElementTree as ET
    if len(data)>60000 or b'<!' in data or b'<?' in data:
        raise ValueError('unsafe preview XML')
    root=ET.fromstring(data)
    allowed={
        'svg':{'width','height','viewBox'}, 'rect':{'width','height','fill','stroke'},
        'text':{'x','y','fill','font-size'},
        'path':{'d','fill','stroke','stroke-dasharray'},
        'polyline':{'points','fill','stroke','stroke-width'}}
    for node in root.iter():
        tag=node.tag.removeprefix('{http://www.w3.org/2000/svg}')
        if tag not in allowed or set(node.attrib)-allowed[tag]:
            raise ValueError('unsafe preview element or attribute')
        for key,value in node.attrib.items():
            if key in ('fill','stroke'):
                valid=re.fullmatch(r'#[0-9a-fA-F]{6}|none',value)
            elif key=='d':
                valid=re.fullmatch(r'[MVH0-9 .,-]+',value)
            else:
                valid=re.fullmatch(r'[0-9 .,-]+',value)
            if not valid: raise ValueError('unsafe preview attribute value')
        if node.text and node.text.strip():
            value=node.text.strip()
            if value not in ('before','after','mm/min','deg/min','time (ms)') and not re.fullmatch(r'[0-9.eE+-]+',value):
                program_name(value)
    if root.tag != '{http://www.w3.org/2000/svg}svg':
        raise ValueError('preview root must be SVG')
