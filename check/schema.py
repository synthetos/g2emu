# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Supported g2core-family capture contract; see docs/adapter-contract.md."""
import math

PROFILES = {"gquintic-g": 400000, "due": 100000}
MAIN_TYPES = {"header", "seg", "dwell", "oobdwell", "cmd", "out", "in", "pm", "en", "me", "md", "tx", "end"}


def rate(value):
    if type(value) is not int or value <= 0:
        raise ValueError("missing or invalid dda_hz: expected a positive integer")
    return value


def capture_header(header):
    if not isinstance(header, dict) or header.get("t") != "header":
        raise ValueError("missing recording header")
    if type(header.get("harness")) is not int or header["harness"] != 1:
        raise ValueError("unsupported recording schema: expected harness 1")
    hz = rate(header.get("dda_hz"))
    board = header.get("board")
    if not isinstance(board, str) or board not in PROFILES:
        raise ValueError(f"unsupported timing profile: {board!r}")
    if hz != PROFILES[board]:
        raise ValueError(f"dda_hz {hz} disagrees with timing profile {board}")
    return hz


def main_record(record, ordinal):
    if not isinstance(record, dict) or not isinstance(record.get("t"), str) or record["t"] not in MAIN_TYPES:
        raise ValueError("unsupported main record type")
    if (record["t"] == "header") != (ordinal == 0):
        raise ValueError("recording must have exactly one first header")


def finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("schema requires finite numeric values")
    return value


def settings(snapshot):
    if type(snapshot.get("version")) is not int or snapshot["version"] != 1:
        raise ValueError("unsupported settings schema: expected version 1")
    axes, motors = snapshot.get("axes"), snapshot.get("motors")
    if not isinstance(axes, list) or len(axes) != 6:
        raise ValueError("unsupported axis schema: expected six XYZABC axes")
    if finite(snapshot.get("jt")) <= 0:
        raise ValueError("junction time must be positive")
    for axis in axes:
        if not isinstance(axis, dict) or any(finite(axis.get(k)) <= 0 for k in ("jerk_max", "jerk_high")):
            raise ValueError("invalid axis jerk settings")
    if not isinstance(motors, list) or not motors:
        raise ValueError("unsupported motor schema")
    for motor in motors:
        if not isinstance(motor, dict) or type(motor.get("axis")) is not int:
            raise ValueError("motor axis must be an integer")
        if 0 <= motor["axis"] < 6 and finite(motor.get("steps_per_unit")) <= 0:
            raise ValueError("mapped motor steps_per_unit must be positive")
