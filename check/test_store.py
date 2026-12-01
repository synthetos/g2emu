# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
import contextlib
from concurrent.futures import ThreadPoolExecutor
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import recordings
from store import LocalStore, canonical, digest
import recording_lock

DATA = (b'{"t":"header","harness":1,"board":"gquintic-g","dda_hz":400000}\n'
        b'{"t":"end","k":1,"steps":[2],"pos":[0]}\n')


class StoreTests(unittest.TestCase):
    def test_identity_concurrent_writes_and_compression(self):
        with tempfile.TemporaryDirectory() as d:
            store = LocalStore(d)
            with ThreadPoolExecutor(4) as pool:
                hashes = list(pool.map(store.put, [DATA] * 8))
            self.assertEqual(set(hashes), {digest(DATA)})
            self.assertEqual(store.get(hashes[0], len(DATA)), DATA)
            original = store.path(hashes[0]).read_bytes()
            self.assertEqual(store.put(DATA), hashes[0])
            self.assertEqual(store.path(hashes[0]).read_bytes(), original)
            store.path(hashes[0]).write_bytes(gzip.compress(DATA, compresslevel=1, mtime=77))
            self.assertEqual(store.get(hashes[0]), DATA)
            self.assertEqual(store.put_manifest({'z': 1, 'a': 2}), digest(canonical({'a': 2, 'z': 1})))

    def test_corruption_size_and_traversal_fail(self):
        with tempfile.TemporaryDirectory() as d:
            store = LocalStore(d)
            key = store.put(DATA)
            for size in (len(DATA)-1, len(DATA)+1, -1, True):
                with self.assertRaises(ValueError):
                    store.get(key, size)
            with self.assertRaises(ValueError):
                store.get('../escape')
            store.path(key).write_bytes(gzip.compress(b'wrong'))
            with self.assertRaises(ValueError):
                store.get(key)
            with self.assertRaises(ValueError):
                store.put(DATA)

    def test_lock_mismatch_fails_with_or_without_reference_and_checks_summary(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            corpus, captures, objects = root/'corpus', root/'captures', root/'objects'
            corpus.mkdir(); captures.mkdir()
            program = corpus/'one.gcode'; program.write_text('G1 X1\n')
            capture = captures/'one.jsonl'; capture.write_bytes(DATA)
            with patch.multiple(recordings, ROOT=root, CORPUS=corpus, REFERENCES=root/'absent'):
                recordings.regenerate_lock([program], captures, objects)
                self.assertEqual(recordings.check(captures, objects), 0)
                lock = recording_lock.load(recordings.lock_path())
                self.assertEqual(lock['programs'][0]['final_steps'], [0])
                capture.write_bytes(DATA.replace(b'"k":1', b'"k":2'))
                with contextlib.redirect_stdout(io.StringIO()) as log:
                    self.assertEqual(recordings.check(captures, objects), 1)
                self.assertIn('record 1:', log.getvalue())
                self.assertEqual(recordings.check(captures, root/'missing'), 1)
                capture.write_bytes(DATA)
                lock['programs'][0]['segments'] = 99
                recordings.lock_path().write_text(json.dumps(lock))
                self.assertEqual(recordings.check(captures, objects), 1)
                lock['programs'][0]['segments'] = 0
                recordings.lock_path().write_text(json.dumps(lock))
                (captures/'extra.jsonl').write_bytes(DATA)
                self.assertEqual(recordings.check(captures, objects), 1)
                (captures/'extra.jsonl').unlink(); capture.unlink()
                self.assertEqual(recordings.check(captures, objects), 1)

    def test_lock_rejects_duplicate_keys_unknown_schema_and_unsafe_names(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'lock.json'
            for data in ('{"schema":1,"schema":1}', '{}'):
                path.write_text(data)
                with self.assertRaises(ValueError):
                    recording_lock.load(path)
            capture = Path(d)/'one.jsonl'; capture.write_bytes(DATA)
            item, profile = recording_lock.entry(capture, '../one')
            path.write_text(json.dumps(dict(schema=1, recipe='g2core-main-v1', profile=profile, programs=[item])))
            with self.assertRaisesRegex(ValueError, 'unsafe'):
                recording_lock.load(path)
