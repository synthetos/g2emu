# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Resolve timeline clock units from recording headers or board sidecars, without guessing."""
import gzip
import json
import math
from pathlib import Path


def positive_rate(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError("invalid or missing tick rate: expected a finite positive number")
    return value


def tick_rate(path, explicit=None):
    path = Path(path)
    plain = path.with_suffix("") if path.suffix == ".gz" else path
    sources = []
    sidecars = dict.fromkeys((Path(str(path) + ".json"), Path(str(plain) + ".json")))
    for sidecar in sidecars:
        if sidecar.exists():
            document = json.loads(sidecar.read_text())
            if not isinstance(document, dict):
                raise ValueError(f"{sidecar}: invalid rate sidecar")
            sources.append((str(sidecar), positive_rate(document.get("tick_hz"))))
    for recording in (plain.with_suffix(".jsonl"), plain.with_suffix(".jsonl.gz")):
        if recording.exists():
            opener = gzip.open if recording.suffix == ".gz" else open
            with opener(recording, "rt") as stream:
                first = stream.readline()
            if not first:
                raise ValueError(f"{recording}: missing first header record")
            header = json.loads(first)
            if not isinstance(header, dict) or header.get("t") != "header":
                raise ValueError(f"{recording}: missing first header record")
            sources.append((str(recording), positive_rate(header.get("dda_hz"))))
    if explicit is not None:
        sources.append(("explicit --hz", positive_rate(explicit)))
    if not sources:
        raise ValueError(f"{path}: missing recorded tick rate; supply a recording header, sidecar or explicit --hz")
    if any(value != sources[0][1] for _, value in sources):
        raise ValueError(f"{path}: conflicting tick rates: {sources}")
    return sources[0][1]
