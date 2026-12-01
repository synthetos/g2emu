# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Locate the firmware repository's simulator directory: the one holding corpus/, recordings/ and the Makefile.

These tools carry no firmware-specific data. The firmware repository keeps its simulator build, test programs,
expected recordings and known lists in one directory and takes this repository as a submodule below it.
G2EMU_SIM_ROOT names that directory explicitly; otherwise it is the nearest directory above this file that
contains corpus/ and recordings/.
"""
import os
from pathlib import Path


def sim_root():
    named = os.environ.get("G2EMU_SIM_ROOT")
    if named:
        root = Path(named).resolve()
        if not (root / "corpus").is_dir():
            raise SystemExit(f"G2EMU_SIM_ROOT={named}: no corpus/ directory there")
        return root
    for candidate in Path(__file__).resolve().parents:
        if (candidate / "corpus").is_dir() and (candidate / "recordings").is_dir():
            return candidate
    raise SystemExit("cannot find the simulator directory: set G2EMU_SIM_ROOT to the directory holding corpus/ and recordings/")


TOOLS = Path(__file__).resolve().parent
