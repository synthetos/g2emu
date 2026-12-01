# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Recorded clock evidence must agree; rate inference must preserve the existing comparison."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from tick_rate import tick_rate

BENCH = Path(__file__).resolve().parent


class TickRates(unittest.TestCase):
    def test_gzip_header_and_board_sidecar(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'sim.jsonl.gz').write_bytes(gzip.compress(b'{"t":"header","dda_hz":100000}\n'))
            self.assertEqual(tick_rate(root/'sim.steps.gz'), 100000)
            (root/'board.steps.json').write_text('{"tick_hz":400000}')
            self.assertEqual(tick_rate(root/'board.steps'), 400000)

    def test_missing_invalid_conflicting_rates_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); path = root/'p.steps'
            with self.assertRaisesRegex(ValueError, 'missing'):
                tick_rate(path)
            self.assertEqual(tick_rate(path, 100000), 100000)
            for value in (0, -1, True, '400000', None, float('nan'), float('inf')):
                (root/'p.steps.json').write_text(json.dumps(dict(tick_hz=value)))
                with self.subTest(value=value), self.assertRaises(ValueError):
                    tick_rate(path, 100000)
            (root/'p.steps.json').write_text('{"tick_hz":100000}')
            with self.assertRaisesRegex(ValueError, 'conflicting'):
                tick_rate(path, 400000)
            (root/'p.jsonl').write_text('{"t":"header","dda_hz":400000}\n')
            with self.assertRaisesRegex(ValueError, 'conflicting'):
                tick_rate(path)

    def test_cli_matches_equal_physical_timelines_at_different_clocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); a=root/'sim.steps'; b=root/'board.steps'
            a.write_text('100 0 0\n200 0 0\n300 0 1\n')
            b.write_text('4000 0 0\n4400 0 0\n4800 0 1\n')
            (root/'sim.jsonl').write_text('{"t":"header","dda_hz":100000}\n')
            (root/'board.steps.json').write_text('{"tick_hz":400000}')
            command=[sys.executable,str(BENCH/'compare_steps.py'),str(a),str(b)]
            result=subprocess.run(command,text=True,capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn('1.000000',result.stdout)
            self.assertIn('difference 0.000 ms',result.stdout)
            b.write_text('4000 0 0\n4400 0 0\n4800 0 0\n')
            self.assertEqual(subprocess.run(command,capture_output=True).returncode,1)
            b.write_text('4000 0 0\n4400 0 0\n')
            self.assertEqual(subprocess.run(command,capture_output=True).returncode,1)

    def test_sal2steps_sidecar_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'digital.csv').write_text('Time [s],Channel 0,Channel 1\n0,0,0\n0.001,1,0\n0.002,0,0\n0.003,1,0\n')
            subprocess.run([sys.executable,str(BENCH/'sal2steps.py'),str(root),'--map','X=0:1'],check=True,capture_output=True)
            self.assertEqual(tick_rate(root/'board.steps'),400000)
