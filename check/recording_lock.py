# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Exact-byte main recording locks with summaries derived from those same bytes."""
import hashlib
import json
from pathlib import PurePosixPath
from schema import capture_header, main_record
from store import valid_hash

PROFILES = {'gquintic-g': {'name': 'gquintic', 'dda_hz': 400000, 'min_segment_ms': 0.5},
            'due': {'name': 'due', 'dda_hz': 100000, 'min_segment_ms': 1}}
ENTRY_KEYS = {'program', 'sha256', 'bytes', 'records', 'segments', 'end_tick', 'final_steps'}


def entry(path, program):
    sha = hashlib.sha256()
    size = records = segments = 0
    end = None
    profile = None
    with path.open('rb') as stream:
        for ordinal, line in enumerate(stream):
            sha.update(line)
            size += len(line)
            r = json.loads(line)
            main_record(r, ordinal)
            if end is not None:
                raise ValueError('records after end')
            if ordinal == 0:
                capture_header(r)
                profile = PROFILES[r['board']]
            records += 1
            segments += r['t'] == 'seg'
            if r['t'] == 'end':
                end = r
    if end is None:
        raise ValueError('missing end record')
    if type(end.get('k')) is not int or end['k'] < 0:
        raise ValueError('invalid end tick')
    # pos is the signed net position; steps is the unsigned pulse count.
    steps = end.get('pos')
    if not isinstance(steps, list) or not steps or any(type(s) is not int for s in steps):
        raise ValueError('invalid final motor positions')
    return dict(program=program, sha256=sha.hexdigest(), bytes=size, records=records,
                segments=segments, end_tick=end['k'], final_steps=steps), profile


def load(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'duplicate JSON key: {key}')
            result[key] = value
        return result
    lock = json.loads(path.read_text(), object_pairs_hook=unique)
    if set(lock) != {'schema', 'recipe', 'profile', 'programs'} or type(lock['schema']) is not int or lock['schema'] != 1 or lock['recipe'] != 'g2core-main-v1':
        raise ValueError('unsupported recording lock schema or recipe')
    if lock['profile'] not in PROFILES.values():
        raise ValueError('unsupported lock profile')
    names = []
    for item in lock['programs']:
        if set(item) != ENTRY_KEYS:
            raise ValueError('invalid lock entry fields')
        name = item['program']
        if not isinstance(name, str) or not name or '\\' in name or PurePosixPath(name).is_absolute() or any(p in ('', '.', '..') for p in name.split('/')):
            raise ValueError('unsafe program name')
        valid_hash(item['sha256'])
        for key in ('bytes', 'records', 'segments', 'end_tick'):
            if type(item[key]) is not int or item[key] < 0:
                raise ValueError(f'invalid {key}')
        if not isinstance(item['final_steps'], list) or not item['final_steps'] or any(type(s) is not int for s in item['final_steps']):
            raise ValueError('invalid final_steps')
        names.append(name)
    if names != sorted(set(names)):
        raise ValueError('lock programs must be unique and sorted')
    return lock
