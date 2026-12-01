# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Immutable local content store. Identity always covers uncompressed bytes."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

MAX_BYTES = 512 * 1024 * 1024


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                       allow_nan=False) + '\n').encode('utf-8')


def valid_hash(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('invalid SHA-256')
    return value


def cache_root():
    return Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'g2emu/objects'


class LocalStore:
    def __init__(self, root):
        self.root = Path(root)

    def path(self, sha256):
        return self.root / 'sha256' / valid_hash(sha256)

    def get(self, sha256, size=None):
        if size is not None and (type(size) is not int or not 0 <= size <= MAX_BYTES):
            raise ValueError('invalid object size')
        limit = MAX_BYTES if size is None else size
        with gzip.open(self.path(sha256), 'rb') as stream:
            data = stream.read(limit + 1)
        if len(data) > limit or (size is not None and len(data) != size):
            raise ValueError('object size mismatch')
        if digest(data) != sha256:
            raise ValueError('object hash mismatch')
        return data

    def put(self, data):
        if len(data) > MAX_BYTES:
            raise ValueError('object too large')
        sha256 = digest(data)
        target = self.path(sha256)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            self.get(sha256, len(data))
            return sha256
        fd, name = tempfile.mkstemp(dir=target.parent, prefix='.object-')
        try:
            with os.fdopen(fd, 'wb') as raw:
                with gzip.GzipFile(filename='', mode='wb', compresslevel=9, mtime=0, fileobj=raw) as stream:
                    stream.write(data)
                raw.flush()
                os.fsync(raw.fileno())
            try:
                os.link(name, target)  # atomic create; never overwrite an existing object
            except FileExistsError:
                pass
            self.get(sha256, len(data))
        finally:
            os.unlink(name)
        return sha256

    def put_manifest(self, manifest):
        return self.put(canonical(manifest))
