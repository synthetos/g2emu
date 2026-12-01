#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Step rate from a named CSV channel; short captures report no smoothed comparison."""
import argparse
import json
from pathlib import Path
from common import channel, digital_rows, positive


def profile(times, scale, width=8):
    return [(times[i+width//2],60*width/((times[i+width]-times[i])*scale)) for i in range(len(times)-width)]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path); p.add_argument('channel',type=channel)
    p.add_argument('steps_per_mm',type=positive,nargs='?',default=1280.)
    p.add_argument('--out',type=Path)
    a=p.parse_args(); times=[]; previous=None
    try:
        for t,values in digital_rows(a.directory/'digital.csv',{a.channel}):
            if previous==0 and values[a.channel]==1: times.append(t)
            previous=values[a.channel]
        sm=profile(times,a.steps_per_mm); width=8
        print('pulses',len(times),'first',times[0] if times else None,'last',times[-1] if times else None)
        if len(sm)>width:
            best=max(range(len(sm)-width),key=lambda i:abs(sm[i+width][1]-sm[i][1]))
            print(f'largest change over {width} pulses:',sm[best], '->',sm[best+width])
            for k in range(max(0,best-12),min(len(times)-1,best+28),2):
                delta=times[k+1]-times[k]
                print('pulse',k,'t',times[k],'dt_us',delta*1e6,'feed',60/(delta*a.steps_per_mm))
        else: print('insufficient pulses for an eight-interval change comparison')
        with open(a.out or a.directory/'feed_profile.json','x') as out: json.dump(sm[::64],out)
    except (OSError,ValueError) as e: p.error(str(e))


if __name__ == '__main__': main()
