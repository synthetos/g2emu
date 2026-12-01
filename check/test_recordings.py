# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
"""Regression-driver failures must stay visible; reference writes are deliberate and reproducible."""
import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import recordings


class RecordingChecks(unittest.TestCase):
    def test_comparison_is_byte_exact_and_reports_first_difference(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            expected, actual = root / "expected.gz", root / "actual.jsonl"
            expected.write_bytes(gzip.compress(b'{"t":"seg","k":16777216}\n'))
            actual.write_bytes(b'{"t":"seg","k":16777217}\n')
            self.assertIn("record 0", recordings.compare_file(expected, actual))
            actual.write_bytes(gzip.decompress(expected.read_bytes()))
            self.assertIsNone(recordings.compare_file(expected, actual))
            actual.write_bytes(actual.read_bytes() + b'{"t":"end"}\n')
            self.assertIn("record 1", recordings.compare_file(expected, actual))

    def test_plain_reference_comparison_is_byte_exact(self):
        with tempfile.TemporaryDirectory() as directory:
            expected, actual = Path(directory)/'expected.jsonl', Path(directory)/'actual.jsonl'
            expected.write_bytes(b'{"t":"end","k":1}\n')
            actual.write_bytes(expected.read_bytes())
            self.assertIsNone(recordings.compare_file(expected, actual))
            actual.write_bytes(b'{"t":"end","k":2}\n')
            self.assertIn('record 0', recordings.compare_file(expected, actual))

    def test_missing_or_extra_capture_cannot_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            corpus, references, captures = (root / name for name in ("corpus", "references", "captures"))
            for path in (corpus, references, captures):
                path.mkdir()
            program = corpus / "one.gcode"
            program.write_text("G1 X1 F600\n")
            data = b'{"t":"header"}\n{"t":"end"}\n'
            recordings.write_recording(references / "one.jsonl.gz", data)
            with patch.multiple(recordings, ROOT=root, CORPUS=corpus, REFERENCES=references):
                self.assertEqual(recordings.check(captures), 1)
                (captures / "one.jsonl").write_bytes(data)
                self.assertEqual(recordings.check(captures), 0)
                (captures / "extra.jsonl").write_bytes(data)
                self.assertEqual(recordings.check(captures), 1)

    def test_summary_uses_recorded_tick_rate(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "out.jsonl"
            for board, hz, seconds in (("gquintic-g", 400000, .25), ("due", 100000, 1.0)):
                output.write_text(json.dumps(dict(t="header", harness=1, board=board, dda_hz=hz)) + "\n" +
                                  json.dumps(dict(t="end", k=100000, steps=[0])) + "\n")
                self.assertEqual(recordings.summarize(output)["machine_s"], seconds)

    def test_successful_process_without_end_is_not_a_completed_recording(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "out.jsonl"
            output.write_text(json.dumps({"t": "header", "harness": 1, "board": "gquintic-g", "dda_hz": 400000}) + "\n")
            with self.assertRaisesRegex(ValueError, "missing end"):
                recordings.summarize(output)


if __name__ == "__main__":
    unittest.main()
