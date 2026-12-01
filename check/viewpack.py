#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Deterministic single-file view packs from main, metadata and exact step timelines."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import sys

from schema import capture_header, main_record
from store import canonical, LocalStore

MAX_INPUT = 512 * 1024 * 1024


def integer(value, name='tick'):
    if type(value) is not int or not 0 <= value <= 9007199254740991:
        raise ValueError(f'invalid {name}')
    return value


def read_jsonl(path):
    if path.stat().st_size > MAX_INPUT:
        raise ValueError('input exceeds size limit')
    with path.open(encoding='utf-8') as stream:
        return [json.loads(line, parse_constant=lambda x: fail('non-finite JSON number')) for line in stream]


def fail(message):
    raise ValueError(message)


def read_run(prefix):
    main = read_jsonl(Path(str(prefix) + '.jsonl'))
    meta = read_jsonl(Path(str(prefix) + '.meta.jsonl'))
    if not main or main[-1].get('t') != 'end':
        raise ValueError('recording must end with end record')
    hz = capture_header(main[0])
    for i, r in enumerate(main):
        main_record(r, i)
        if r['t'] == 'end' and i != len(main)-1:
            raise ValueError('records after end')
        if i:
            integer(r.get('k'))
    if not meta or meta[0].get('t') != 'meta_header' or meta[0].get('version') not in (1, 2) or meta[0].get('dda_hz') != hz:
        raise ValueError('unsupported or mismatched metadata header')
    end = main[-1]
    count = len(end['steps'])
    if count == 0 or len(end['pos']) != count or len(end['hash']) != count:
        raise ValueError('inconsistent motor counts')
    pulses = [[] for _ in range(count)]
    hashes = [0xcbf29ce484222325] * count
    positions = [0] * count
    steps_path = Path(str(prefix) + '.steps')
    if steps_path.stat().st_size > MAX_INPUT:
        raise ValueError('step timeline exceeds size limit')
    previous = -1
    with steps_path.open() as stream:
        for line in stream:
            fields = line.split()
            if len(fields) != 3:
                raise ValueError('step row must contain tick motor direction')
            k, m, d = map(int, fields)
            integer(k)
            if not 0 <= m < count or d not in (0, 1) or not previous <= k <= end['k']:
                raise ValueError('invalid step row')
            if pulses[m] and pulses[m][-1][0] >= k:
                raise ValueError('motor pulses must have increasing ticks')
            previous = k
            pulses[m].append((k, d))
            positions[m] += 1 if d == 0 else -1
            value = (k << 1) | d
            for b in value.to_bytes(8, 'little'):
                hashes[m] = ((hashes[m] ^ b) * 0x100000001b3) & ((1 << 64)-1)
    if [len(p) for p in pulses] != end['steps'] or positions != end['pos'] or [f'{h:016x}' for h in hashes] != end['hash']:
        raise ValueError('step timeline does not match end counts, positions or hashes')
    return main, meta, pulses, hz


def convert(runs, title='', note=''):
    if not runs or len({label for label, _ in runs}) != len(runs):
        raise ValueError('runs must have unique labels')
    lanes, rate, end_tick = [], None, 0
    for ri, (label, prefix) in enumerate(runs):
        main, meta, pulses, hz = read_run(prefix)
        if rate is not None and rate != hz:
            raise ValueError('paired runs must share tick rate')
        rate = hz
        end_tick = max(end_tick, main[-1]['k'])
        tag = label + ': ' if len(runs) > 1 else ''
        snapshots = sorted((r for r in meta if r['t'] == 'settings'), key=lambda r: r['k'])
        blocks = {}
        for r in meta:
            if r['t'] != 'lifecycle' or r.get('load_k') is None:
                continue
            start, stop = integer(r['load_k']), integer(r['end_k'])
            index = integer(r['record'], 'record ordinal')
            if start > stop or stop > main[-1]['k'] or index >= len(main) or main[index]['t'] != 'seg':
                raise ValueError('invalid lifecycle extent or segment ordinal')
            block = integer(r['block'], 'block')
            # Only use explicit recorded linkage, never infer G-code from opaque block IDs.
            source = r.get('gcode', main[index].get('gcode'))
            line = r.get('line', main[index].get('line'))
            name = f'block {block}'
            if line is not None:
                name += f' line {integer(line, "line")}'
            if source is not None:
                if not isinstance(source, str):
                    raise ValueError('G-code label must be text')
                name += ': ' + source
            key = (block, name)
            old = blocks.get(key, (start, stop))
            blocks[key] = min(old[0], start), max(old[1], stop)
        if blocks:
            lanes.append(dict(kind='spans', run=ri, name=tag+'motion blocks', items=[
                [a, b, name] for (_, name), (a, b) in sorted(blocks.items())]))
        for motor, ps in enumerate(pulses):
            if not ps:
                continue
            epochs = []
            si = 0
            if not snapshots or snapshots[0]['k'] > ps[0][0]:
                raise ValueError('missing settings at first pulse')
            for k, direction in ps:
                while si+1 < len(snapshots) and snapshots[si+1]['k'] <= k:
                    si += 1
                motors = snapshots[si]['motors']
                if motor >= len(motors):
                    raise ValueError('missing motor settings')
                value, axis = motors[motor]['steps_per_unit'], motors[motor]['axis']
                if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or value <= 0:
                    raise ValueError('invalid steps per unit')
                if type(axis) is not int or not 0 <= axis < 6:
                    raise ValueError('motor axis is not a supported Cartesian/rotary axis')
                scale = (axis, value)
                if not epochs or epochs[-1][0] != scale:
                    epochs.append((scale, []))
                epochs[-1][1].append((k, direction))
            for epoch, ((axis, value), points) in enumerate(epochs):
                unit = 'mm' if axis < 3 else 'deg'
                name = tag + f'motor {motor} {"XYZABC"[axis]} ({unit}) steps'
                if len(epochs) > 1:
                    name += f' scale {epoch+1}'
                deltas = [points[0][0]] + [b[0]-a[0] for a, b in zip(points, points[1:])]
                flips = [i for i, (_, d) in enumerate(points) if (i == 0 and d == 1) or (i and d != points[i-1][1])]
                lanes.append(dict(kind='pulses', run=ri, name=name, steps_per_unit=value,
                                  unit=unit, d=deltas, flips=flips))
        for typ, key, noun in [('in', 'n', 'input'), ('out', 'pin', 'output')]:
            groups = defaultdict(list)
            for r in main:
                if r['t'] == typ:
                    groups[r[key]].append([r['k'], r['v']])
            for group, points in sorted(groups.items()):
                if any(not isinstance(v, (int, float)) or not math.isfinite(v) for _, v in points):
                    raise ValueError('invalid signal value')
                lanes.append(dict(kind='digital' if all(v in (0, 1) for _, v in points) else 'value',
                                  run=ri, name=tag+f'{noun} {group}', points=points))
        for typ, name in [('cmd', 'commands'), ('tx', 'replies')]:
            items = []
            for r in main:
                if r['t'] == typ:
                    text = r['s'] if typ == 'tx' else f"command type {r['type']}, line {r.get('line', '?')}"
                    if not isinstance(text, str):
                        raise ValueError('event label must be text')
                    items.append([r['k'], text])
            if items:
                lanes.append(dict(kind='events', run=ri, name=tag+name, items=items))
    return [dict(kind='meta', title=title, note=note, hz=rate, end=end_tick,
                 runs=[r[0] for r in runs], bookmarks=[])] + lanes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='append', required=True, help='label=prefix (repeat for before and after)')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--title', default='')
    parser.add_argument('--note', default='')
    parser.add_argument('--store', type=Path)
    parser.add_argument('--lod', action='store_true', help='write an index and store its overview/detail objects')
    args = parser.parse_args()
    runs = []
    for run in args.run:
        label, sep, prefix = run.partition('=')
        if not sep or not label or not prefix:
            parser.error('run must be label=prefix')
        runs.append((label, Path(prefix)))
    pack = convert(runs, args.title, args.note)
    if args.lod:
        if not args.store:
            parser.error('--lod requires --store')
        from viewpack_lod import build_index
        pack = build_index(pack, LocalStore(args.store))
    data = canonical(pack)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(data)
    if args.store:
        print(LocalStore(args.store).put(data))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f'viewpack: {error}')
