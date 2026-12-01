#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Step rate over time on one channel of a Saleae digital.csv. usage: rate.py <dir> <ch> [steps_per_mm]"""
import csv, sys
d, ch, spm = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]) if len(sys.argv) > 3 else 1280.0
rows = csv.reader(open(d + "/digital.csv")); next(rows)
prev = None; t = []
for r in rows:
    v = r[1 + ch]
    if prev == "0" and v == "1": t.append(float(r[0]))
    prev = v
print("pulses", len(t), "first", round(t[0], 6), "last", round(t[-1], 6), "duration", round(t[-1] - t[0], 6))
feed = [60.0 / ((t[i + 1] - t[i]) * spm) for i in range(len(t) - 1)]      # mm/min from each pulse interval
# largest change of feed between consecutive intervals, smoothed over 8 intervals to ignore the DDA's one-tick jitter
W = 8
sm = [(t[i + W // 2], 60.0 * W / ((t[i + W] - t[i]) * spm)) for i in range(0, len(t) - W)]
best = max(range(len(sm) - W), key=lambda i: abs(sm[i + W][1] - sm[i][1]))
print("largest change over %d pulses: %.1f -> %.1f mm/min at t=%.6f s (pulse %d)" % (W, sm[best][1], sm[best + W][1], sm[best][0], best))
for k in range(best - 12, best + 28, 2):
    print("  pulse %6d  t=%.6f  dt=%.2f us  feed=%.1f" % (k, t[k], (t[k + 1] - t[k]) * 1e6, feed[k]))
json_out = [(round(a, 7), round(b, 2)) for a, b in sm[::64]]
import json; json.dump(json_out, open(d + "/feed_profile.json", "w"))
