# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Capture rates and family-schema changes cannot be guessed or silently accepted."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from schema import capture_header
from limits_time import measurement, symmetry, symmetry_tolerance
from limits_core import scan
import test_limits_stream


def header(board="gquintic-g", hz=400000):
    return dict(t="header", harness=1, board=board, dda_hz=hz)


class ProfileSchema(unittest.TestCase):
    def test_unknown_profile_schema_and_invalid_rates(self):
        bad = [dict(header(), harness=2), dict(header(), harness=True), header("unknown"),
               header("due"), dict(t="header"), None]
        bad += [header(hz=value) for value in (0, -1, True, "400000", float('nan'), float('inf'), 1.5)]
        for value in bad:
            with self.subTest(value=value), self.assertRaises(ValueError):
                capture_header(value)

    def test_rate_mismatch_and_unsupported_axis_or_motion_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            for kind in ("rate", "axes", "motion", "version", "settings_version"):
                main, meta = test_limits_stream.StreamTest().fixture(Path(tmp), changed=False)
                rows = [json.loads(line) for line in meta.read_text().splitlines()]
                if kind == "rate": rows[0]['dda_hz'] = 100000
                if kind == "version": rows[0]['version'] = 2
                for row in rows:
                    if kind == "axes" and row['t'] == 'settings': row['axes'].pop()
                    if kind == "settings_version" and row['t'] == 'settings': row['version'] = 2
                    if kind == "motion" and row['t'] == 'planner': row['motion_profile'] = 2
                meta.write_text(''.join(json.dumps(row)+'\n' for row in rows))
                with self.subTest(kind=kind), self.assertRaises(ValueError):
                    scan('bad', main, meta)

    def test_one_tick_allowance_comes_from_capture(self):
        self.assertAlmostEqual(symmetry_tolerance([1, 1], [100000, 100000]), 1e-5 + 1e-5)
        self.assertAlmostEqual(symmetry_tolerance([1, 1], [400000, 400000]), 2.5e-6 + 1e-5)
        with self.assertRaisesRegex(ValueError, "different"):
            symmetry_tolerance([1, 1], [400000, 100000])

    def test_symmetry_reads_headers_not_a_fixed_clock(self):
        def emit(command, source, output, meta):
            rows = [header("due", 100000), dict(t="seg", dt=1/60), dict(t="end")]
            output.write_text(''.join(json.dumps(row)+'\n' for row in rows))
        with tempfile.TemporaryDirectory() as tmp, patch('limits_time.invoke', side_effect=emit):
            results, violations = symmetry('unused', tmp)
            self.assertEqual(violations, [])
            self.assertTrue(all(abs(r['tolerance']-2e-5) < 1e-12 for r in results))
