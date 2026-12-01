# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Version 1 immutable viewpack-index, overview objects and integer pulse slices."""
from collections import defaultdict
from store import canonical


def build_index(pack, store):
    meta = pack[0]
    hz = meta['hz']
    slice_ticks = 2 * hz
    base_bucket = max(1, hz // 10)
    index = dict(kind='viewpack-index', schema=1, meta=meta, hz=hz, slice_ticks=slice_ticks,
                 lanes=[], overview=[], detail=[])
    for lane_id, lane in enumerate(pack[1:]):
        info = {k: v for k, v in lane.items() if k not in ('d', 'flips')}
        info['lane'] = lane_id
        if lane['kind'] != 'pulses':
            raw = canonical(info)
            if len(raw) > 32768:
                key = store.put(raw)
                index['lanes'].append(dict(lane=lane_id, kind=lane['kind'], run=lane['run'],
                                           name=lane['name'], object=key, bytes=len(raw)))
            else:
                index['lanes'].append(info)
            continue
        index['lanes'].append(info)
        points = []
        tick = 0
        direction = 0
        flips = set(lane['flips'])
        for ordinal, delta in enumerate(lane['d']):
            tick += delta
            if ordinal in flips:
                direction ^= 1
            points.append((tick, direction))
        groups = defaultdict(list)
        for ordinal, point in enumerate(points):
            groups[point[0]//slice_ticks].append((ordinal, point))
        for bucket, group in sorted(groups.items()):
            start = bucket * slice_ticks
            first = group[0][0]
            pts = [p for _, p in group]
            obj = dict(kind='pulse-detail', schema=1, lane=lane_id, run=lane['run'],
                       first_ordinal=first, start=start, end=start+slice_ticks,
                       predecessor=list(points[first-1]) if first else None,
                       d=[pts[0][0]-start]+[b[0]-a[0] for a,b in zip(pts,pts[1:])],
                       flips=[i for i,p in enumerate(pts) if (i==0 and p[1]) or (i and p[1]!=pts[i-1][1])])
            data = canonical(obj)
            index['detail'].append(dict(lane=lane_id, run=lane['run'], start=start, end=start+slice_ticks,
                                        sha256=store.put(data), bytes=len(data)))
        width = base_bucket
        while True:
            buckets = {}
            for ordinal, (tick, direction) in enumerate(points):
                b = tick//width
                row = buckets.setdefault(b, [b*width, None, None, 0, 0, 0])
                interval = tick-points[ordinal-1][0] if ordinal else None
                if interval is not None:
                    row[1] = interval if row[1] is None else min(row[1], interval)
                    row[2] = interval if row[2] is None else max(row[2], interval)
                row[3] += 1; row[4+direction] += 1
            obj = dict(kind='pulse-overview', schema=1, lane=lane_id, bucket_ticks=width,
                       columns=['start', 'min_interval', 'max_interval', 'count', 'forward', 'reverse'],
                       buckets=[buckets[b] for b in sorted(buckets)])
            data = canonical(obj)
            index['overview'].append(dict(lane=lane_id, bucket_ticks=width, sha256=store.put(data), bytes=len(data)))
            if meta['end']//width <= 1000:
                break
            width *= 10
    index['detail'].sort(key=lambda r:(r['run'],r['lane'],r['start']))
    return index


def object_keys(value):
    """Direct dependencies of an index, for publication; keys remain content-verified."""
    if isinstance(value, dict) and value.get('kind') == 'viewpack-index' and value.get('schema') == 1:
        return [r['sha256'] for r in value['overview']+value['detail']] + [r['object'] for r in value['lanes'] if 'object' in r]
    return []
