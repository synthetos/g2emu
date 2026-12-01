#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Count step pulses by direction. usage: count.py <dir> <step_ch> <dir_ch>  (direction low = positive, from cap02)"""
import csv, sys
d, sc, dc = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rows = csv.reader(open(d + "/digital.csv")); next(rows)
prev = None; fwd = rev = 0; first = last = None
for r in rows:
    v = r[1 + sc]
    if prev == "0" and v == "1":
        if r[1 + dc] == "0": fwd += 1
        else: rev += 1
        if first is None: first = float(r[0])
        last = float(r[0])
    prev = v
print(f"fwd={fwd} rev={rev} net={fwd - rev} first={first} last={last}")
