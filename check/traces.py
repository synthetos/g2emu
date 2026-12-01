# SPDX-License-Identifier: GPL-2.0-only
"""Deterministic single-run indexed traces, built independently in worker processes."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import subprocess
from store import LocalStore, canonical
from viewpack import convert
from viewpack_lod import build_index


def build_trace(task):
    name, entry, captures, fallback, binary, corpus, setup, root = task
    try:
        # Reuse only complete, validated capture inputs; never infer a trace from
        # the main recording hash alone (metadata also affects the picture).
        from summary import capture
        gate = Path(captures) / name
        prefix = gate if all(Path(str(gate)+s).exists() for s in ('.jsonl','.meta.jsonl','.steps')) else Path(fallback) / name
        capture(prefix, entry, name, binary, corpus, setup)
        store = LocalStore(root)
        pack = convert([('run', prefix)], title=name)
        return name, store.put(canonical(build_index(pack, store))), None
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        reason = error.strerror if isinstance(error, OSError) else str(error)
        for path in (captures, fallback):
            reason = reason.replace(str(path), '<captures>')
        return name, None, reason


def build_traces(tasks, jobs=6):
    if type(jobs) is not int or jobs < 1 or jobs > 32:
        raise ValueError('trace jobs must be between 1 and 32')
    if jobs == 1 or not tasks:
        return list(map(build_trace, tasks))
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(build_trace, tasks))
