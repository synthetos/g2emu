#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Per-motor direction runs; use --gap to split pauses. Low direction is positive."""
import argparse
from pathlib import Path
from common import DEFAULT_MAP, motor_map, positive, pulses


def runs(events, gap=None):
    current, result = {}, []
    for t, motor, direction in events:
        old = current.get(motor)
        if old is None or old[1] != direction or (gap is not None and t-old[2][-1] > gap):
            old = (motor, direction, [])
            current[motor] = old; result.append(old)
        old[2].append(t)
    return sorted(result, key=lambda row: (row[2][0], row[0]))


def speed(times, scale):
    return None if len(times)<2 else 60*(len(times)-1)/((times[-1]-times[0])*scale)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path); p.add_argument('steps_per_mm',type=positive,nargs='?',default=1280.)
    p.add_argument('map',type=motor_map,nargs='?',default=DEFAULT_MAP)
    p.add_argument('--gap',type=positive,help='split same-direction runs after this many seconds without a pulse')
    a=p.parse_args()
    try: result=runs(pulses(a.directory/'digital.csv',a.map),a.gap)
    except (OSError,ValueError) as e: p.error(str(e))
    print('total pulses',sum(len(r[2]) for r in result),'runs',len(result))
    for motor,direction,times in result:
        k=min(6,len(times))
        values=[speed(times[i:i+k],a.steps_per_mm) for i in range(max(1,len(times)-k+1))]
        peak=max((v for v in values if v is not None),default=None)
        print(a.map[motor][0]+('-' if direction else '+'),len(times),'pulses',
              f't={times[0]:.6f}..{times[-1]:.6f}', 'entry',speed(times[:k],a.steps_per_mm),
              'exit',speed(times[-k:],a.steps_per_mm),'peak',peak,'mm/min')


if __name__ == '__main__': main()
