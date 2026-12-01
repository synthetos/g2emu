#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Run g2core-sim, compare main recordings, or regenerate references deliberately.

Normal runs emit main JSONL and metadata only. Optional seam traces are available
through the executable's --trace-* options, but are not regression fixtures.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
from itertools import zip_longest
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from simroot import sim_root
from schema import capture_header, main_record
import recording_lock
from store import LocalStore, cache_root

ROOT = sim_root()
CORPUS = ROOT / "corpus"
REFERENCES = ROOT / "recordings"
SETUP = CORPUS / "_setup.gcode"
BINARY = Path(os.environ.get("G2CORE_SIM", ROOT / "build/g2core-sim"))


def corpus_programs():
    return sorted(p for p in CORPUS.rglob("*.gcode") if not p.name.startswith("_"))


def write_recording(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(data, compresslevel=9, mtime=0))


def read_recording(path):
    return gzip.decompress(path.read_bytes())


def build(jobs=4):
    subprocess.run(["make", "-s", "-C", str(ROOT), f"-j{jobs}"], check=True)


def summarize(path):
    result = dict(segments=0, errors=0, machine_s=0.0, steps=[], kb=path.stat().st_size // 1024)
    last = None
    tick_hz = None
    with path.open() as stream:
        for ordinal, line in enumerate(stream):
            record = json.loads(line)
            main_record(record, ordinal)
            if ordinal == 0:
                tick_hz = capture_header(record)
            if last == "end":
                raise ValueError("records after end")
            last = record["t"]
            if last == "seg":
                result["segments"] += 1
            elif last == "tx":
                footer = record["s"].rsplit('"f":[1,', 1)
                result["errors"] += len(footer) == 2 and not footer[1].startswith("0,")
            elif last == "end":
                result["machine_s"] = record["k"] / tick_hz
                result["steps"] = record["steps"]
    if last != "end":
        raise ValueError("missing end record")
    return result


def run_one(program, output, binary, keep_steps=False):
    relative = program.relative_to(CORPUS).with_suffix("")
    out = output / relative.with_suffix(".jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    stderr = out.with_suffix(".stderr.txt")
    command = [str(binary), str(program), "--setup", str(SETUP), "--out", str(out),
               "--meta", str(out.with_suffix(".meta.jsonl")), "--max-seconds", "1800"]
    if keep_steps:
        command += ["--steps", str(out.with_suffix(".steps"))]
    start = time.monotonic()
    result = dict(program=str(relative), status=1)
    try:
        with stderr.open("w") as errors:
            result["status"] = subprocess.run(command, stderr=errors, timeout=600).returncode
        if result["status"] == 0:
            result.update(summarize(out))
        else:
            result["error"] = f"simulator exit {result['status']}; see {stderr}"
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        result.update(status=1, error=str(error))
    result["seconds"] = time.monotonic() - start
    return result


def run_corpus(programs, output, binary=BINARY, jobs=4, keep_steps=()):
    if jobs < 1:
        raise ValueError("jobs must be positive")
    if output.resolve() == REFERENCES.resolve():
        raise ValueError("capture output must differ from committed references")
    selected = set(keep_steps)
    names = {p.relative_to(CORPUS).with_suffix("").as_posix() for p in programs}
    if selected - names - {'*'}:
        raise ValueError('unknown program in --keep-steps')
    output.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=jobs) as workers:
        results = list(workers.map(lambda p: run_one(p, output, binary, "*" in selected or p.relative_to(CORPUS).with_suffix("").as_posix() in selected), programs))
    summary = dict(seconds=time.monotonic() - start, jobs=jobs, programs=results)
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    for result in results:
        print(json.dumps(result), flush=True)
    bad = sum(result["status"] != 0 for result in results)
    print(f"RUN {len(results) - bad}/{len(results)} completed in {summary['seconds']:.3f}s ({jobs} workers)")
    return int(bad != 0)


def compare_file(reference, actual):
    """Byte-exact decompressed lines, streamed; report the first difference without a giant diff."""
    opener = gzip.open if reference.suffix == ".gz" else open
    with opener(reference, "rb") as expected, actual.open("rb") as observed:
        for ordinal, (want, got) in enumerate(zip_longest(expected, observed)):
            if want != got:
                return f"record {ordinal}: expected {str(want)[:240]}; actual {str(got)[:240]}"
    return None


def check_legacy(output):
    names = {p.relative_to(CORPUS).with_suffix("") for p in corpus_programs()}
    refs = {Path(str(p.relative_to(REFERENCES))[:-9]) for p in REFERENCES.rglob("*.jsonl.gz")}
    captures = {p.relative_to(output).with_suffix("") for p in output.rglob("*.jsonl")
                if not p.name.endswith(".meta.jsonl")}
    bad = 0
    for label, actual in [("references", refs), ("captures", captures)]:
        if names != actual:
            print(f"FAIL {label} manifest: missing={sorted(map(str, names-actual))}; extra={sorted(map(str, actual-names))}")
            bad += 1
    for name in sorted(names):
        reference = REFERENCES / name.with_suffix(".jsonl.gz")
        actual = output / name.with_suffix(".jsonl")
        try:
            difference = compare_file(reference, actual)
        except OSError as error:
            difference = str(error)
        if difference:
            print(f"DIFF {name}: {difference}")
            bad += 1
    print(f"COMPARE {len(names)} programs, {bad} differences (main recordings, every byte)")
    return int(bad != 0)


def lock_path():
    return ROOT / "recordings.lock.json"


def check(output, object_store=None):
    # Old consumers remain supported until their explicit conversion.
    if not lock_path().exists():
        if REFERENCES.is_dir():
            return check_legacy(output)
        raise ValueError("missing recordings.lock.json (no legacy references either)")
    lock = recording_lock.load(lock_path())
    names = {p.relative_to(CORPUS).with_suffix("").as_posix() for p in corpus_programs()}
    entries = {e["program"]: e for e in lock["programs"]}
    captures = {p.relative_to(output).with_suffix("").as_posix() for p in output.rglob("*.jsonl")
                if not p.name.endswith(".meta.jsonl")}
    bad = 0
    for label, actual in (("lock", set(entries)), ("captures", captures)):
        if actual != names:
            print(f"FAIL {label} manifest: missing={sorted(names-actual)}; extra={sorted(actual-names)}")
            bad += 1
    store = LocalStore(object_store or cache_root())
    for name in sorted(names & entries.keys() & captures):
        expected = entries[name]
        path = output / (name + ".jsonl")
        try:
            actual, profile = recording_lock.entry(path, name)
            if profile != lock["profile"]:
                raise ValueError("capture profile differs from lock")
            if actual != expected:
                bad += 1
                print(f"DIFF {name}: expected {expected}; actual {actual}")
                if actual["sha256"] != expected["sha256"]:
                    try:
                        reference = store.get(expected["sha256"], expected["bytes"])
                        with path.open("rb") as observed:
                            for ordinal, (want, got) in enumerate(zip_longest(reference.splitlines(keepends=True), observed)):
                                if want != got:
                                    print(f"  record {ordinal}: expected {str(want)[:240]}; actual {str(got)[:240]}")
                                    break
                    except (OSError, ValueError, EOFError) as error:
                        print(f"  verified reference unavailable: {error}; regenerate the base revision with "
                              "python3 sim/tools/check/recordings.py run --output <base-captures>, "
                              "then compare that program with compare_file; hash mismatch remains a failure")
        except (OSError, ValueError) as error:
            print(f"FAIL {name}: {error}")
            bad += 1
    print(f"COMPARE {len(names)} programs, {bad} differences (SHA-256 of every byte and recorded summaries)")
    return int(bad != 0)


def regenerate_lock(programs, output, object_store=None):
    names = sorted(p.relative_to(CORPUS).with_suffix("").as_posix() for p in programs)
    all_names = sorted(p.relative_to(CORPUS).with_suffix("").as_posix() for p in corpus_programs())
    if names != all_names:
        raise ValueError("lock regeneration requires the complete corpus")
    entries, profile = [], None
    for name in names:
        path = output / (name + ".jsonl")
        item, current = recording_lock.entry(path, name)
        if profile is not None and current != profile:
            raise ValueError("mixed profiles in recording set")
        profile = current
        entries.append(item)
        if object_store:
            LocalStore(object_store).put(path.read_bytes())
    if not entries:
        raise ValueError("empty corpus")
    value = dict(schema=1, recipe="g2core-main-v1", profile=profile, programs=entries)
    target = lock_path()
    temporary = target.with_suffix('.json.new')
    try:
        temporary.write_text(json.dumps(value, indent=2) + "\n")
        recording_lock.load(temporary)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"REGENERATED lock for {len(entries)} programs; review git diff")


def regenerate(programs, output):
    changed = []
    for program in programs:
        relative = program.relative_to(CORPUS)
        target = REFERENCES / relative.with_suffix(".jsonl.gz")
        data = (output / relative.with_suffix(".jsonl")).read_bytes()
        if not target.exists() or read_recording(target) != data:
            write_recording(target, data)
            changed.append(str(relative))
    print(f"REGENERATED {len(changed)} changed main recordings: {', '.join(changed)}; review git diff")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ["run", "check", "regen"]:
        command = sub.add_parser(name)
        command.add_argument("--jobs", type=int, default=4)
        command.add_argument("--keep-steps", action="append", default=[], help="retain steps for program name, or * for all (repeatable)")
        command.add_argument("--binary", type=Path, default=BINARY)
        command.add_argument("--no-build", action="store_true")
        command.add_argument("--store", type=Path, help="local object store for verified diagnostics or regen export")
        command.add_argument("--lock", action="store_true", help="regen a hash lock instead of legacy references")
        command.add_argument("--output", type=Path, default=ROOT / "build/run")
        if name == "check":
            command.add_argument("--recordings", type=Path, help="compare existing captures without rebuilding/running")
        else:
            command.add_argument("files", nargs="*")
    args = parser.parse_args()
    if args.command == "check" and args.recordings is not None:
        return check(args.recordings.resolve(), args.store)
    if not args.no_build:
        build(args.jobs)
    programs = [Path(p).resolve() for p in getattr(args, "files", [])] or corpus_programs()
    output = args.output.resolve()
    status = run_corpus(programs, output, args.binary.resolve(), args.jobs, args.keep_steps)
    if status:
        return status
    if args.command == "check":
        return check(output, args.store)
    if args.command == "regen":
        if args.lock or lock_path().exists():
            regenerate_lock(programs, output, args.store)
        else:
            regenerate(programs, output)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"recordings: {error}")
