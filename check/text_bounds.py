# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Text bounds shared with the service's JavaScript string-length checks."""
def bounded_text(value, units):
    if not isinstance(value, str):
        raise ValueError('field must be text')
    # Replace lone surrogate code points, and drop a pair cut at its midpoint.
    return value.encode('utf-16-le', errors='replace')[:2*units].decode('utf-16-le', errors='ignore')
