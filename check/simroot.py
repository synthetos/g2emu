# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Locate an unambiguous simulator directory, or require G2EMU_SIM_ROOT explicitly."""
import os
from pathlib import Path


def checked_root(root):
    missing = [name for name in ('corpus',) if not (root / name).is_dir()]
    if not (root / 'recordings').is_dir() and not (root / 'recordings.lock.json').is_file():
        missing.append('recordings.lock.json or recordings/')
    if not (root / 'Makefile').is_file():
        missing.append('Makefile')
    if missing:
        raise SystemExit(f"invalid simulator directory {root}: missing {', '.join(missing)}; "
                         "set G2EMU_SIM_ROOT to the directory holding corpus/, recordings.lock.json (or recordings/) and Makefile")
    return root


def sim_root():
    named = os.environ.get('G2EMU_SIM_ROOT')
    if named is not None:
        if not named.strip():
            raise SystemExit('G2EMU_SIM_ROOT is empty; set it to the simulator directory or unset it for discovery')
        return checked_root(Path(named).expanduser().resolve())
    candidates = [p for p in Path(__file__).resolve().parents
                  if (p / 'corpus').is_dir() and ((p / 'recordings').is_dir() or (p / 'recordings.lock.json').is_file())]
    if len(candidates) > 1:
        raise SystemExit('ambiguous simulator directories: ' + ', '.join(map(str, candidates))
                         + '; select one with G2EMU_SIM_ROOT')
    if candidates:
        return checked_root(candidates[0])
    raise SystemExit('cannot find the simulator directory: set G2EMU_SIM_ROOT to the directory holding '
                     'corpus/, recordings.lock.json (or recordings/) and Makefile')


TOOLS = Path(__file__).resolve().parent
