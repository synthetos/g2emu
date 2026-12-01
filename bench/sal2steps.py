#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Convert named CSV channels to tick/motor/dir pulses; direction low is positive."""
import argparse
import hashlib
import json
from pathlib import Path
from common import DEFAULT_MAP, motor_map, positive, pulses


def convert(directory, output, mapping, hz=400000.0):
    hz = positive(hz)
    source = directory/'digital.csv'
    metadata_path = Path(str(output)+'.json')
    created = []
    try:
        # Exclusive creation also rejects existing symlinks and source aliases.
        with open(output, 'x') as stream:
            created.append(output)
            with open(metadata_path, 'x') as metadata:
                created.append(metadata_path)
                counts = [0]*len(mapping); reverse = [0]*len(mapping)
                previous = [None]*len(mapping); gaps = [None]*len(mapping); ticks = [None]*len(mapping)
                for t, motor, direction in pulses(source, mapping):
                    tick = round(t*hz)
                    if ticks[motor] is not None and tick <= ticks[motor]:
                        raise ValueError('pulse times collapse at this tick rate; choose a higher --hz')
                    ticks[motor] = tick
                    stream.write(f'{tick} {motor} {direction}\n')
                    counts[motor] += 1; reverse[motor] += direction
                    if previous[motor] is not None:
                        gap = t-previous[motor]
                        gaps[motor] = gap if gaps[motor] is None else min(gaps[motor], gap)
                    previous[motor] = t
                with open(source, 'rb') as data: digest = hashlib.file_digest(data, 'sha256').hexdigest()
                result = dict(source=str(source), source_sha256=digest, tick_hz=hz,
                    map=','.join(f'{name}={s}:{d}' for name,s,d in mapping),
                    pulses={m[0]:counts[i] for i,m in enumerate(mapping)},
                    net={m[0]:counts[i]-2*reverse[i] for i,m in enumerate(mapping)},
                    min_pulse_gap_us={m[0]:None if gaps[i] is None else gaps[i]*1e6 for i,m in enumerate(mapping)})
                run = directory/'run.json'
                if run.exists():
                    info = json.loads(run.read_text())
                    result.update({key: info.get(key) for key in ('setup','program','sample_rate')})
                json.dump(result, metadata, indent=2)
        return result
    except BaseException:
        for path in created: path.unlink()
        raise


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory', type=Path); p.add_argument('--map', type=motor_map, default=DEFAULT_MAP)
    p.add_argument('--out', type=Path); p.add_argument('--hz', type=positive, default=400000.0)
    a = p.parse_args()
    try: result = convert(a.directory, a.out or a.directory/'board.steps', a.map, a.hz)
    except (OSError, ValueError) as e: p.error(str(e))
    print(json.dumps({k:result[k] for k in ('pulses','net','min_pulse_gap_us')}))


if __name__ == '__main__': main()
