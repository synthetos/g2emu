#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Build a fresh test ELF and exercise the runtime under QEMU (no hardware)."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import subprocess
from capture import execute, digest, replay

ROOT = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", required=True, help="installed arm-none-eabi-gcc path")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--qemu", default="qemu-system-arm")
    parser.add_argument("--cpu", choices=["cortex-m7", "cortex-m3"], default="cortex-m7")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    cc = str(Path(args.cc).resolve())
    cxx = cc.removesuffix("gcc") + "g++"
    machine = "mps2-an500" if args.cpu == "cortex-m7" else "mps2-an385"
    abi_flags = ["-mcpu=" + args.cpu, "-mthumb"] + (["-mfloat-abi=hard", "-mfpu=fpv5-d16"] if args.cpu == "cortex-m7" else ["-mfloat-abi=soft"])
    flags = [*abi_flags, "-O2",
             "-ffp-contract=off", "-fno-fast-math", "-ffunction-sections", "-fdata-sections",
             "-Wall", "-Wextra", "-Werror", "-DEMU_SELFTEST_POISON=1"]
    objects, commands = [], []
    for source in sorted((ROOT / "runtime").glob("*.c")) + [ROOT / "tests/selftest.cpp"]:
        obj = out / (source.stem + ".o")
        compiler = cxx if source.suffix == ".cpp" else cc
        extra = ["-fno-exceptions", "-fno-rtti"] if source.suffix == ".cpp" else []
        command = [compiler, *flags, *extra, "-c", str(source), "-o", str(obj)]
        subprocess.run(command, check=True)
        objects.append(str(obj)); commands.append(command)
    elf = out / "selftest.elf"
    link = ["-nostartfiles", "-T", str(ROOT / "runtime" / (machine + ".ld")), "-Wl,--gc-sections"]
    command = [cxx, *flags, *link, *objects, "-o", str(elf), "-lm"]
    subprocess.run(command, check=True); commands.append(command)
    version = subprocess.check_output([cc, "--version"], text=True).splitlines()[0]
    libc = subprocess.check_output([cc, *abi_flags, "-print-file-name=libc.a"], text=True).strip()
    manifest = out / "build.json"
    source_hash = hashlib.sha256(b"".join(p.read_bytes() for p in sorted((ROOT / 'runtime').glob('*')))
                                + (ROOT / 'tests/selftest.cpp').read_bytes()).hexdigest()
    info = dict(version=1, machine=machine, cpu=args.cpu, abi="hard-float fpv5-d16" if args.cpu == "cortex-m7" else "soft-float",
                variant="strict", profile="selftest", compiler=version, newlib="libc.a sha256:" + digest(libc),
                source="runtime+selftest sha256:" + source_hash, compile_flags=flags, link_flags=link,
                elf_sha256=digest(elf), commands=commands)
    manifest.write_text(json.dumps(info, indent=2) + "\n")
    results = []
    for mode, expected in [("io", 0), ("exit", 7), ("fault", 125), ("timeout", 124)]:
        argv = ["self test", mode, "space and 'quotes'", "", "line\nbreak", "Unicode: λ"]
        result = execute(elf, manifest, out / mode, argv, timeout=1 if mode == "timeout" else 10, qemu=args.qemu)
        require(result['exit_code'] == expected, f'{mode}: {result}')
        results.append(dict(mode=mode, exit_code=result['exit_code'], status=result['status']))
        if mode == "io":
            expected_bytes = b''.join(struct.pack('<I', len(a.encode())) + a.encode() for a in argv) + b'END'
            require((out / mode / 'work/round trip.bin').read_bytes() == expected_bytes, 'argv round trip')
            require(b'selftest destructor' in (out / mode / 'stdout.txt').read_bytes(), 'destructor')
            require(b'initialized argv io heap float OK' in (out / mode / 'stdout.txt').read_bytes(), 'stdout')
            require(b'selftest stderr' in (out / mode / 'stderr.txt').read_bytes(), 'stderr')
        if mode == 'fault': require(b'emu:fault HardFault' in (out / mode / 'stderr.txt').read_bytes(), 'fault report')
        if mode == 'exit': require(b'flushed before exit' in (out / mode / 'stdout.txt').read_bytes(), 'exit flush')
    result = replay(out / 'io', out / 'replay', args.qemu)
    require(result['exit_code'] == 0, 'replay exit')
    require(digest(out / 'io/work/round trip.bin') == digest(out / 'replay/work/round trip.bin'), 'replay bytes')
    malformed = out / 'malformed'
    malformed.mkdir()
    (malformed / 'emu-argv.bin').write_bytes(b'G2A1' + struct.pack('<I', 65))
    bad = subprocess.run(result['command'], cwd=malformed, capture_output=True, timeout=10)
    require(bad.returncode == 125 and b'emu:argv invalid count' in bad.stderr, 'malformed argv')
    (malformed / 'stderr.txt').write_bytes(bad.stderr)
    corpus = out / 'corpus-inputs'; corpus.mkdir()
    (corpus / 'one.gcode').write_text('OK')
    (corpus / 'two spaces.gcode').write_text('OK')
    (corpus / '_setup.gcode').write_text('setup')
    common = ['--elf', str(elf), '--build-manifest', str(manifest), '--qemu', args.qemu,
              '--setup', str(corpus / '_setup.gcode')]
    subprocess.run([sys.executable, str(ROOT/'run.py'), 'run', *common, '--program',
                    str(corpus/'one.gcode'), '--output', str(out/'one-program')], check=True)
    base = [sys.executable, str(ROOT/'run.py'), 'corpus', *common, '--corpus', str(corpus), '--jobs', '2']
    subprocess.run([*base, '--output', str(out/'corpus-pass')], check=True)
    (corpus / 'failure.gcode').write_text('FAIL')
    failed = subprocess.run([*base, '--output', str(out/'corpus-fail')])
    require(failed.returncode == 1, 'corpus must fail when one guest fails')
    summary = json.loads((out/'corpus-fail/summary.json').read_text())
    require(len(summary) == 3 and sorted(x['exit_code'] for x in summary) == [0, 0, 9], 'corpus summary')
    (out / 'selftest.json').write_text(json.dumps(results, indent=2) + '\n')
    print('QEMU self-test: initialization, argv, I/O, heap, float arithmetic, exit, fault, timeout, replay passed')


if __name__ == "__main__": main()
