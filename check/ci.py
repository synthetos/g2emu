#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""The local/CI recipe: build, test the simulator, run the corpus, compare, check motion limits."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

from simroot import sim_root, TOOLS

ROOT = sim_root()
STAGES = ("build", "tests", "run", "compare", "limits")


def commands(output, jobs):
    binary = Path(os.environ.get("G2CORE_SIM", ROOT / "build/g2core-sim")).resolve()
    setup = ROOT / "corpus/_setup.gcode"
    template = shlex.join([str(binary), "{program}", "--setup", str(setup), "--out", "{out}", "--meta", "{meta}"])
    runner = [sys.executable, str(TOOLS / "recordings.py")]
    return {
        "build": ["make", "-C", str(ROOT), f"-j{jobs}"],
        "tests": [sys.executable, "-c",
                  "import sys, unittest; "
                  "suite = unittest.TestSuite(unittest.TestLoader().discover(d) for d in sys.argv[1:]); "
                  "sys.exit(not unittest.TextTestRunner().run(suite).wasSuccessful())",
                  str(TOOLS), str(ROOT / "scripts")],
        "run": runner + ["run", "--no-build", "--jobs", str(jobs), "--output", str(output / "recordings"), "--keep-steps", "*"],
        "compare": runner + ["check", "--recordings", str(output / "recordings")],
        "limits": [sys.executable, str(TOOLS / "limits.py"), "--recordings", str(output / "recordings"),
                   "--known", str(ROOT / "limits-known.json"), "--sim", template,
                   "--work-dir", str(output / "limits"), "--report", str(output / "limits-report.json"), "--survey"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("all",) + STAGES, nargs="?", default="all")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--output", type=Path, default=ROOT / "build/ci")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("jobs must be positive")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if "G2CORE_SIM" in os.environ:
        os.environ["G2CORE_SIM"] = str(Path(os.environ["G2CORE_SIM"]).resolve())
    recipe = commands(output, args.jobs)
    results = []
    for stage in STAGES if args.stage == "all" else (args.stage,):
        print(f"\n== {stage}", flush=True)
        start = time.monotonic()
        status = subprocess.run(recipe[stage], cwd=ROOT).returncode
        result = dict(stage=stage, status=status, seconds=time.monotonic() - start, jobs=args.jobs)
        results.append(result)
        (output / f"stage-{stage}.json").write_text(json.dumps(result, indent=2) + "\n")
        if status and stage in ("build", "tests"):
            break
        # A recording mismatch must not hide the independent motion-limit result.
    (output / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results), flush=True)
    return int(any(result["status"] for result in results))


if __name__ == "__main__":
    sys.exit(main())
