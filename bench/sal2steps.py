#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Convert a Saleae digital.csv into the g2core-sim step-timeline format ("tick motor dir" per pulse, 400 kHz ticks).

usage: sal2steps.py <capture_dir> [--map X=10:8,Y=9:7,Z=11:6] [--out file]
Tick 0 is the capture start, so compare tools must align on the first pulse. A pulse is a rising edge of the
step channel; dir is 0 when the direction channel is low at that edge (positive on this bench), else 1.
Writes <capture_dir>/board.steps and board.steps.json (what it was made from)."""
import csv, json, sys, os, hashlib
d = sys.argv[1]
amap = "X=10:8,Y=9:7,Z=11:6"; out = os.path.join(d, "board.steps")
a = sys.argv[2:]
while a:
    k = a.pop(0)
    if k == "--map": amap = a.pop(0)
    elif k == "--out": out = a.pop(0)
    else: sys.exit("unknown argument " + k)
motors = []
for i, item in enumerate(amap.split(",")):
    name, chans = item.split("="); s, dr = chans.split(":"); motors.append((i, name, int(s), int(dr)))
TICK_HZ = 400_000
src = os.path.join(d, "digital.csv")
rows = csv.reader(open(src)); next(rows)
prev = None; n = [0] * len(motors); rev = [0] * len(motors); min_gap = [None] * len(motors); last_t = [None] * len(motors)
with open(out, "w") as f:
    for r in rows:
        v = r[1:]
        if prev:
            for i, name, s, dr in motors:
                if prev[s] == "0" and v[s] == "1":
                    t = float(r[0]); direction = 0 if v[dr] == "0" else 1
                    f.write("%d %d %d\n" % (round(t * TICK_HZ), i, direction))
                    n[i] += 1; rev[i] += direction
                    if last_t[i] is not None:
                        g = t - last_t[i]; min_gap[i] = g if min_gap[i] is None else min(min_gap[i], g)
                    last_t[i] = t
        prev = v
meta = {"source": src, "source_sha256": hashlib.sha256(open(src, "rb").read()).hexdigest(), "tick_hz": TICK_HZ,
        "map": amap, "pulses": dict((m[1], n[m[0]]) for m in motors),
        "net": dict((m[1], n[m[0]] - 2 * rev[m[0]]) for m in motors),
        "min_pulse_gap_us": dict((m[1], None if min_gap[m[0]] is None else round(min_gap[m[0]] * 1e6, 2)) for m in motors)}
run = os.path.join(d, "run.json")
if os.path.exists(run):
    j = json.load(open(run)); meta["setup"] = j.get("setup"); meta["program"] = j.get("program"); meta["sample_rate"] = j.get("sample_rate")
json.dump(meta, open(out + ".json", "w"), indent=1)
print(json.dumps({k: meta[k] for k in ("pulses", "net", "min_pulse_gap_us")}))
