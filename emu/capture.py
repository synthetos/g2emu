# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""One fresh QEMU process per immutable capture; no firmware symbols or clock constants."""
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import time

from transport import encode

MACHINES = {"mps2-an500": "cortex-m7", "mps2-an385": "cortex-m3"}


def digest(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def build_info(elf, manifest):
    data = json.loads(Path(manifest).read_text())
    if data.get("version") != 1 or type(data.get("version")) is not int:
        raise ValueError("unsupported build manifest version")
    if data.get("machine") not in MACHINES or data.get("cpu") != MACHINES[data["machine"]]:
        raise ValueError("unsupported machine/CPU pair")
    if data.get("variant") not in ("strict", "board-flags"):
        raise ValueError("unsupported arithmetic variant")
    for key in ("profile", "abi", "compiler", "newlib", "source"):
        if not isinstance(data.get(key), str) or not data[key]:
            raise ValueError(f"missing build field: {key}")
    for key in ("compile_flags", "link_flags"):
        if not isinstance(data.get(key), list) or not all(isinstance(x, str) for x in data[key]):
            raise ValueError(f"invalid build field: {key}")
    if data.get("elf_sha256") != digest(elf):
        raise ValueError("ELF does not match its build manifest")
    with Path(elf).open("rb") as f:
        header = f.read(52)
    if len(header) != 52 or header[:7] != b"\x7fELF\x01\x01\x01" or struct.unpack_from("<H", header, 18)[0] != 40:
        raise ValueError("expected a little-endian ELF32 ARM executable")
    if struct.unpack_from("<H", header, 16)[0] != 2:
        raise ValueError("ELF is not executable")
    return data


def execute(elf, manifest, output, arguments, inputs=None, timeout=60, qemu="qemu-system-arm"):
    elf, manifest, output = Path(elf).resolve(), Path(manifest).resolve(), Path(output).resolve()
    info = build_info(elf, manifest)
    arguments = list(arguments)
    payload = encode(arguments)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    binary = shutil.which(qemu)
    if binary is None:
        raise ValueError(f"QEMU executable not found: {qemu}")
    inputs = inputs or {}
    for name, source in inputs.items():
        if name != Path(name).name or name in ("image.elf", "build.json", "emu-argv.bin"):
            raise ValueError("input names must be simple, nonreserved basenames")
        if not Path(source).is_file():
            raise ValueError(f"input is not a file: {source}")
    version = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=10, check=True).stdout
    output.mkdir(parents=True, exist_ok=False)
    work = output / "work"
    work.mkdir()
    shutil.copyfile(elf, output / "image.elf")
    shutil.copyfile(manifest, output / "build.json")
    if build_info(output / "image.elf", output / "build.json") != info:
        raise ValueError("build changed while being captured")
    (work / "emu-argv.bin").write_bytes(payload)
    for name, source in inputs.items():
        shutil.copyfile(source, work / name)
    # Snapshot inputs separately: guest writes cannot silently alter replay inputs.
    saved = output / "inputs"
    saved.mkdir()
    for p in work.iterdir():
        shutil.copyfile(p, saved / p.name)
    command = [binary, "-M", info["machine"], "-display", "none", "-serial", "none",
               "-monitor", "none", "-nic", "none", "-semihosting-config", "enable=on,target=native",
               "-kernel", str(output / "image.elf")]
    result = dict(version=1, status="running", exit_code=None, build=info, argv=arguments, command=command, qemu_version=version.strip(),
                  timeout_seconds=timeout, runner_sha256={p.name: digest(p) for p in Path(__file__).parent.glob("*.py")},
                  input_sha256={p.name: digest(p) for p in saved.iterdir()})
    (output / "manifest.json").write_text(json.dumps(result, indent=2) + "\n")
    start = time.monotonic()
    with (output / "stdout.txt").open("wb") as stdout, (output / "stderr.txt").open("wb") as stderr:
        try:
            process = subprocess.run(command, cwd=work, stdout=stdout, stderr=stderr, timeout=timeout)
            result.update(status="exited", exit_code=process.returncode)
        except subprocess.TimeoutExpired:
            result.update(status="timeout", exit_code=124)
        except OSError as error:
            result.update(status="launch-error", exit_code=126, error=str(error))
    result["wall_seconds"] = time.monotonic() - start
    result["output_sha256"] = {str(p.relative_to(output)): digest(p) for p in output.rglob("*")
                               if p.is_file() and p.name != "manifest.json"}
    (output / "manifest.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def replay(capture, output, qemu="qemu-system-arm"):
    capture = Path(capture)
    result = json.loads((capture / "manifest.json").read_text())
    if result.get("version") != 1 or type(result.get("version")) is not int:
        raise ValueError("unsupported capture version")
    for name, checksum in result["input_sha256"].items():
        if name != Path(name).name or digest(capture / "inputs" / name) != checksum:
            raise ValueError("saved input checksum mismatch")
    if (capture / "inputs/emu-argv.bin").read_bytes() != encode(result["argv"]):
        raise ValueError("saved arguments disagree with manifest")
    info = build_info(capture / "image.elf", capture / "build.json")
    if info != result["build"]:
        raise ValueError("saved build disagrees with manifest")
    inputs = {n: capture / "inputs" / n for n in result["input_sha256"] if n != "emu-argv.bin"}
    return execute(capture / "image.elf", capture / "build.json", output, result["argv"],
                   inputs, result["timeout_seconds"], qemu)
