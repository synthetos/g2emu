# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Bounded, shell-independent argument transport shared with runtime/arguments.c."""
import struct


def encode(arguments):
    if not 1 <= len(arguments) <= 64:
        raise ValueError("expected 1..64 arguments including argv[0]")
    chunks, used = [b"G2A1", struct.pack("<I", len(arguments))], 0
    for argument in arguments:
        if not isinstance(argument, str):
            raise ValueError("arguments must be strings")
        data = argument.encode("utf-8")
        if b"\0" in data:
            raise ValueError("NUL in argument")
        used += len(data) + 1
        if used > 8192:
            raise ValueError("arguments exceed 8192 bytes including terminators")
        chunks.extend((struct.pack("<I", len(data)), data))
    return b"".join(chunks)
