#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Compare two step timelines ("tick motor dir", recorded clock units), aligned on the first pulse of each.

usage: compare_steps.py <a.steps> <b.steps> [--plot out.png] [--label-a A] [--label-b B] [--steps-per-mm N] [--hz-a N] [--hz-b N]
Tick units come from adjacent .jsonl[.gz] headers or .steps.json sidecars; --hz supplies a legacy rate.
Prints, per motor: pulse counts and net position on each side, and for the pulses both have, the time difference
of pulse n (b minus a): maximum, where, and the value at the end (drift). Exit 0 if counts, directions and
net positions agree, 1 otherwise; timing differences are reported, not judged."""
import argparse
from common import positive, timeline
from tick_rate import tick_rate

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('fa'); p.add_argument('fb')
p.add_argument('--plot'); p.add_argument('--label-a', default='a'); p.add_argument('--label-b', default='b')
p.add_argument('--steps-per-mm', type=positive, default=1280.0)
# The tick rate comes from the recording header or the sidecar beside each file; --hz is for a file that has neither.
p.add_argument('--hz-a', type=positive, default=None); p.add_argument('--hz-b', type=positive, default=None)
args = p.parse_args()
fa, fb, plot, la, lb, spm = args.fa, args.fb, args.plot, args.label_a, args.label_b, args.steps_per_mm
try:
    hza, hzb = tick_rate(fa, args.hz_a), tick_rate(fb, args.hz_b)
except (OSError, ValueError) as e:
    p.error(str(e))

def load(path, hz):
    try: return timeline(path, hz)
    except (OSError, ValueError) as e: p.error(str(e))

A, da = load(fa, hza); B, db = load(fb, hzb)
ok = True
print("%s: %.6f s first to last pulse;  %s: %.6f s;  difference %.3f ms" % (la, da, lb, db, (db - da) * 1e3))
for mo in sorted(set(A) | set(B)):
    pa, pb = A.get(mo, []), B.get(mo, [])
    na, nb = len(pa), len(pb); neta = na - 2 * sum(d for _, d in pa); netb = nb - 2 * sum(d for _, d in pb)
    n = min(na, nb); dirdiff = sum(1 for i in range(n) if pa[i][1] != pb[i][1])
    line = "motor %d: pulses %d / %d, net %d / %d, direction differs on %d of the first %d" % (mo, na, nb, neta, netb, dirdiff, n)
    if n:
        diffs = [pb[i][0] - pa[i][0] for i in range(n)]
        w = max(range(n), key=lambda i: abs(diffs[i]))
        line += "; pulse-time difference max %.1f us at pulse %d, at the last common pulse %.1f us" % (diffs[w] * 1e6, w, diffs[-1] * 1e6)
        # clock-rate fit: b_time = offset + ratio * a_time over the common pulses; what is left is real timing difference
        xs = [pa[i][0] for i in range(n)]; ys = [pb[i][0] for i in range(n)]
        mx = sum(xs) / n; my = sum(ys) / n
        sxx = sum((x - mx) ** 2 for x in xs)
        if sxx > 0:
            ratio = sum((xs[i] - mx) * (ys[i] - my) for i in range(n)) / sxx; off = my - ratio * mx
            res = [ys[i] - (off + ratio * xs[i]) for i in range(n)]
            wr = max(range(n), key=lambda i: abs(res[i]))
            line += "\n         fitted clock ratio %s/%s = %.6f (%+.0f ppm), offset %.1f us; residual after the fit: max %.1f us at pulse %d, rms %.1f us" % (
                lb, la, ratio, (ratio - 1) * 1e6, off * 1e6, res[wr] * 1e6, wr, (sum(r * r for r in res) / n) ** 0.5 * 1e6)
    print(line)
    if na != nb or neta != netb or dirdiff: ok = False
if plot:
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    fig, ax = plt.subplots(2, 1, figsize=(11, 7))
    for M, lab, c in ((A, la, "tab:blue"), (B, lb, "tab:red")):
        for mo, p in M.items():
            t = [x[0] for x in p]; W = 8
            ax[0].plot([t[i + W // 2] for i in range(0, len(t) - W, 4)], [60.0 * W / ((t[i + W] - t[i]) * spm) for i in range(0, len(t) - W, 4)], color=c, lw=0.8, alpha=0.8, label="%s motor %d" % (lab, mo))
    ax[0].set_ylabel("speed from pulse spacing, mm/min"); ax[0].set_xlabel("seconds after first pulse"); ax[0].legend(fontsize=8); ax[0].grid(alpha=0.3)
    for mo in sorted(set(A) & set(B)):
        n = min(len(A[mo]), len(B[mo]))
        ax[1].plot(range(0, n, 4), [(B[mo][i][0] - A[mo][i][0]) * 1e3 for i in range(0, n, 4)], lw=0.8, label="motor %d" % mo)
    ax[1].set_ylabel("%s minus %s, ms" % (lb, la)); ax[1].set_xlabel("pulse number"); ax[1].legend(fontsize=8); ax[1].grid(alpha=0.3)
    fig.tight_layout()
    try:
        with open(plot, 'xb') as output: fig.savefig(output, format='png', dpi=110)
    except OSError as e: p.error(str(e))
raise SystemExit(0 if ok else 1)
