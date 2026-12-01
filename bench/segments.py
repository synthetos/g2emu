#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Per-axis pulse runs in time order with entry and exit speed. usage: segments.py <dir> [steps_per_mm] [X=10:8,Y=9:7,Z=11:6]
The map gives, per axis, the step channel and the direction channel; direction low is taken as positive."""
import csv, sys
d = sys.argv[1]; spm = float(sys.argv[2]) if len(sys.argv) > 2 else 1280.0
AX = {k: tuple(int(c) for c in v.split(":")) for k, v in (item.split("=") for item in (sys.argv[3] if len(sys.argv) > 3 else "X=10:8,Y=9:7,Z=11:6").split(","))}
rows = csv.reader(open(d + "/digital.csv")); next(rows)
prev = None; p = []
for r in rows:
    v = r[1:]
    if prev:
        for a, (s, dr) in AX.items():
            if prev[s] == "0" and v[s] == "1": p.append((float(r[0]), a, "+" if v[dr] == "0" else "-"))
    prev = v
runs = []
for t, a, sg in p:
    if runs and runs[-1][0] == a + sg: runs[-1][1].append(t)
    else: runs.append((a + sg, [t]))
def spd(ts): return 60.0 / ((ts[-1] - ts[0]) / (len(ts) - 1) * spm) if len(ts) > 1 else float("nan")
print("total pulses", len(p), "duration %.6f s" % (p[-1][0] - p[0][0]))
for name, ts in runs:
    k = min(6, len(ts))
    print("%s  %6d pulses  t=%.6f..%.6f  entry %.1f mm/min  exit %.1f mm/min  peak %.1f" % (name, len(ts), ts[0], ts[-1], spd(ts[:k]), spd(ts[-k:]), max(spd(ts[i:i + k]) for i in range(0, max(1, len(ts) - k), max(1, k // 2)))))
