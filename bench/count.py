#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Count rising step edges by direction; direction low is positive."""
import argparse
from pathlib import Path
from common import channel, pulses


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory', type=Path)
    p.add_argument('step_channel', type=channel)
    p.add_argument('dir_channel', type=channel)
    a = p.parse_args()
    if a.step_channel == a.dir_channel: p.error('step and direction channels must differ')
    fwd = rev = 0
    first = last = None
    try:
        for t, _, direction in pulses(a.directory/'digital.csv', [('motor', a.step_channel, a.dir_channel)]):
            rev += direction; fwd += 1-direction
            if first is None: first = t
            last = t
    except (OSError, ValueError) as e: p.error(str(e))
    print(f'fwd={fwd} rev={rev} net={fwd-rev} first={first} last={last}')


if __name__ == '__main__': main()
