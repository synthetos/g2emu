#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Run an ARM simulator ELF once or over a corpus; replay captures without changing them."""
import argparse
import concurrent.futures
import json
from pathlib import Path
import sys
from capture import execute, replay


def program(elf, manifest, source, setup, output, timeout, max_seconds, qemu):
    name = Path(source).name
    inputs = {name: source}
    argv = ["simulator", name, "--out", "main.jsonl", "--meta", "meta.jsonl",
            "--max-seconds", str(max_seconds)]
    if setup:
        setup_name = Path(setup).name
        if setup_name == name:
            raise ValueError("program and setup must have different basenames")
        inputs[setup_name] = setup
        argv += ["--setup", setup_name]
    result = execute(elf, manifest, output, argv, inputs, timeout, qemu)
    if result["exit_code"] == 0:
        missing = [name for name in ("main.jsonl", "meta.jsonl")
                   if not (Path(output) / "work" / name).is_file()]
        if missing:
            result.update(status="missing-output", exit_code=126, missing=missing)
            (Path(output) / "manifest.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "corpus"):
        p = commands.add_parser(name)
        p.add_argument("--elf", type=Path, required=True)
        p.add_argument("--build-manifest", type=Path, required=True)
        p.add_argument("--program" if name == "run" else "--corpus", type=Path, required=True)
        p.add_argument("--setup", type=Path)
        p.add_argument("--output", type=Path, required=True)
        p.add_argument("--timeout", type=float, default=60)
        p.add_argument("--max-seconds", type=float, default=1800)
        p.add_argument("--qemu", default="qemu-system-arm")
        if name == "corpus": p.add_argument("--jobs", type=int, default=1)
    p = commands.add_parser("replay")
    p.add_argument("capture", type=Path)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--qemu", default="qemu-system-arm")
    args = parser.parse_args()
    if args.command == "replay":
        return int(replay(args.capture, args.output, args.qemu)["exit_code"] != 0)
    import math
    if not math.isfinite(args.max_seconds) or args.max_seconds <= 0:
        parser.error("max-seconds must be finite and positive")
    def one(source, output):
        return program(args.elf, args.build_manifest, source, args.setup, output,
                       args.timeout, args.max_seconds, args.qemu)
    if args.command == "run":
        return int(one(args.program, args.output)["exit_code"] != 0)
    if args.jobs < 1: parser.error("jobs must be positive")
    sources = sorted(p for p in args.corpus.rglob("*.gcode") if not p.name.startswith("_"))
    if not sources: parser.error("corpus has no programs")
    args.output.mkdir(parents=True, exist_ok=False)
    def capture(source):
        relative = source.relative_to(args.corpus)
        result = one(source, args.output / relative.with_suffix(""))
        return dict(program=str(relative), status=result["status"], exit_code=result["exit_code"],
                    wall_seconds=result["wall_seconds"])
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(capture, sources))
    (args.output / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    print(f"{len(results)} programs; {sum(r['exit_code'] != 0 for r in results)} failed")
    return int(any(r["exit_code"] != 0 for r in results))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(str(error))
