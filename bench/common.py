# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Validated streaming readers shared by the offline bench tools."""
import csv
import math
import re

DEFAULT_MAP = 'X=10:8,Y=9:7,Z=11:6'


def positive(value):
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError('value must be finite and positive')
    return value


def channel(value):
    value = int(value)
    if value < 0:
        raise ValueError('channel must be nonnegative')
    return value


def motor_map(value):
    result = []
    used = set()
    for part in value.split(','):
        match = re.fullmatch(r'([A-Za-z][A-Za-z0-9_]*)=(\d+):(\d+)', part)
        if not match:
            raise ValueError('map must be NAME=STEP:DIR entries separated by commas')
        name, step, direction = match.groups()
        step, direction = int(step), int(direction)
        if name in {m[0] for m in result} or step == direction or step in used or direction in used:
            raise ValueError('map names and channels must be distinct')
        used.update((step, direction))
        result.append((name, step, direction))
    return result


def digital_rows(path, required):
    with open(path, newline='') as stream:
        rows = csv.reader(stream)
        header = next(rows, None)
        if not header or header[0].strip() != 'Time [s]':
            raise ValueError('CSV requires Time [s] and Channel N headers')
        channels = {}
        for i, name in enumerate(header[1:], 1):
            match = re.fullmatch(r'Channel (\d+)', name.strip())
            if not match or int(match[1]) in channels:
                raise ValueError(f'invalid or duplicate channel header: {name}')
            channels[int(match[1])] = i
        if not set(required) <= channels.keys():
            raise ValueError(f'missing channels: {sorted(set(required) - channels.keys())}')
        previous = -1.0
        for line, row in enumerate(rows, 2):
            if len(row) != len(header):
                raise ValueError(f'{path}:{line}: incorrect column count')
            t = float(row[0])
            if not math.isfinite(t) or t < 0 or t <= previous:
                raise ValueError(f'{path}:{line}: timestamps must increase and be finite/nonnegative')
            if any(v not in ('0', '1') for v in row[1:]):
                raise ValueError(f'{path}:{line}: digital values must be 0 or 1')
            previous = t
            yield t, {ch: int(row[i]) for ch, i in channels.items()}


def pulses(path, mapping):
    required = {ch for _, step, direction in mapping for ch in (step, direction)}
    previous = None
    for t, values in digital_rows(path, required):
        if previous is not None:
            for motor, (_, step, direction) in enumerate(mapping):
                if previous[step] == 0 and values[step] == 1:
                    yield t, motor, values[direction]
        previous = values


def timeline(path, hz):
    hz = positive(hz)
    motors, first, last = {}, None, None
    last_motor = {}
    with open(path) as stream:
        for line, text in enumerate(stream, 1):
            fields = text.split()
            if len(fields) != 3 or any(not re.fullmatch(r'\d+', f) for f in fields):
                raise ValueError(f'{path}:{line}: expected nonnegative integer tick motor dir')
            tick, motor, direction = map(int, fields)
            if direction not in (0, 1) or (last is not None and tick < last):
                raise ValueError(f'{path}:{line}: invalid direction or decreasing tick')
            if motor in last_motor and tick <= last_motor[motor]:
                raise ValueError(f'{path}:{line}: duplicate/nonincreasing tick for motor {motor}')
            if first is None: first = tick
            last = last_motor[motor] = tick
            motors.setdefault(motor, []).append(((tick-first)/hz, direction))
    return motors, 0.0 if first is None else (last-first)/hz

