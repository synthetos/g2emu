# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import recording_lock
import summary
from store import LocalStore, canonical
from test_viewpack import fixture


class AddedBeforeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        r = self.root
        fixture(r/'after/new', ((10, 0), (21, 1)))
        entry, profile = recording_lock.entry(r/'after/new.jsonl', 'new')
        for name, entries in [('base-lock', []), ('lock', [entry])]:
            (r/(name+'.json')).write_bytes(canonical(dict(schema=1, recipe='g2core-main-v1', profile=profile, programs=entries)))
        (r/'known.json').write_bytes(canonical(dict(version=1, violations=[])))
        (r/'pr-corpus').mkdir()
        (r/'pr-corpus/new.gcode').write_text('G1 X1 F100\n')
        (r/'base-setup.gcode').write_text('G21\n')
        self.args = SimpleNamespace(base_lock=r/'base-lock.json', lock=r/'lock.json', report=r/'known.json', known=r/'known.json',
            base_known=r/'known.json', store=r/'store', captures=r/'after', base_captures=r/'before', pack_captures=r/'pack',
            binary=None, corpus=r/'pr-corpus', setup=r/'after-setup.gcode', base_binary=r/'base-build/sim',
            base_corpus=r/'base-corpus', base_setup=r/'base-setup.gcode', lod=True,
            repository='synthetos/g2', commit='a'*40, base_commit='b'*40, event=None)
        self.violation = dict(program='new', check='A', tick=10, axis='X', phase='junction', step=3, bound=2, uncertainty=0)

    def run_base(self, command, **kwargs):
        self.assertEqual(command[:4], [str(self.args.base_binary), str(self.args.corpus/'new.gcode'), '--setup', str(self.args.base_setup)])
        self.assertEqual(kwargs['timeout'], 600)
        self.assertEqual(command[-2:], ['--max-seconds', '1800'])
        prefix = Path(command[command.index('--out')+1]).with_suffix('')
        self.assertEqual(command[command.index('--steps')+1], str(prefix)+'.steps')
        fixture(prefix)
        return SimpleNamespace(returncode=0, stderr=b'')

    def generate(self, runner=None, scan=None):
        with patch('summary.subprocess.run', side_effect=runner or self.run_base) as run, \
             patch('summary.scan', side_effect=scan, return_value={'violations':[self.violation]}) as scanned:
            data = summary.generate(self.args)
        return json.loads(data), run, scanned

    def test_pair_facts_provenance_and_measured_removed_limits(self):
        result, run, scanned = self.generate()
        p = result['programs'][0]
        self.assertEqual(p['status'], 'added')
        self.assertEqual(p['base_probe'], {'status':'measured', 'program_sha256':hashlib.sha256((self.args.corpus/'new.gcode').read_bytes()).hexdigest()})
        self.assertIsNotNone(p['before'])
        self.assertEqual(p['first_difference'], {'record':2, 'tick':21})
        self.assertEqual(p['violations_removed'], [self.violation])
        self.assertEqual(p['violations_added'], [])
        self.assertEqual(result['totals']['violations_removed'], 1)
        self.assertEqual(result['totals']['failed'], 0)
        store = LocalStore(self.args.store)
        pack = json.loads(store.get(p['pack']))
        self.assertEqual(pack['meta']['runs'], ['before', 'after'])
        self.assertEqual(pack['meta']['bookmarks'], [['First difference',0,21]])
        self.assertIn(b'before', store.get(p['image']))
        self.assertIn('base build, new PR program', summary.local_markdown(result))
        run.assert_called_once(); scanned.assert_called_once()
        self.assertEqual(scanned.call_args.args[0], 'new')

    def test_probe_is_fresh_and_summary_deterministic(self):
        a, first, _ = self.generate()
        b, second, _ = self.generate()
        self.assertEqual(a, b)
        self.assertNotEqual(first.call_args.args[0], second.call_args.args[0])
        self.assertEqual(len(list(self.args.base_captures.rglob('*.steps'))), 2)

    def test_identical_base_run_is_still_an_added_program(self):
        def same(command, **kwargs):
            self.run_base(command, **kwargs)
            fixture(Path(command[command.index('--out')+1]).with_suffix(''), ((10,0),(21,1)))
            return SimpleNamespace(returncode=0, stderr=b'')
        result, _, _ = self.generate(runner=same, scan=lambda *a: {'violations':[]})
        self.assertEqual(result['programs'][0]['status'], 'added')
        self.assertIsNone(result['programs'][0]['first_difference'])
        self.assertEqual(result['totals']['changed'], 1)

    def assert_fallback(self, result, reason):
        p = result['programs'][0]
        self.assertEqual(p['status'], 'added')
        self.assertIsNone(p['before']); self.assertIsNone(p['first_difference'])
        self.assertEqual(p['base_probe']['status'], 'unavailable')
        self.assertIn(reason, p['base_probe']['reason'])
        self.assertNotIn(str(self.root), p['base_probe']['reason'])
        self.assertNotIn('failure', p)
        self.assertEqual(p['violations_removed'], [])
        pack = json.loads(LocalStore(self.args.store).get(p['pack']))
        self.assertEqual(pack['meta']['runs'], ['after'])
        self.assertIsNotNone(p['image'])
        self.assertIn('unavailable:', summary.local_markdown(result))

    def test_crash_timeout_and_missing_binary_keep_after_only(self):
        cases = [(lambda *a, **k: SimpleNamespace(returncode=-11, stderr=b''), 'simulator exit -11'),
                 (subprocess.TimeoutExpired(['private/path'],600), '600-second'),
                 (FileNotFoundError(2, 'No such file or directory'), 'No such file')]
        for action, reason in cases:
            with self.subTest(reason=reason):
                result, _, _ = self.generate(runner=action)
                self.assert_fallback(result, reason)

    def test_missing_inputs_and_limit_scan_failure_keep_after_only(self):
        result, _, _ = self.generate(scan=ValueError('incomplete metadata'))
        self.assert_fallback(result, 'incomplete metadata')
        self.args.base_binary = None
        result, run, _ = self.generate()
        self.assert_fallback(result, 'base binary, base setup')
        run.assert_not_called()

    def test_unknown_base_setting_with_success_exit_is_unavailable(self):
        for response in [json.dumps({'r':{},'f':[1,100,1]}), 'g2core[mm] err[100]: unknown setting: $new=1']:
            def rejected(command, **kwargs):
                answer = self.run_base(command, **kwargs)
                path = Path(command[command.index('--out')+1]);rows=path.read_bytes().splitlines(keepends=True)
                rows.insert(-1, canonical(dict(t='tx', k=19, s=response)))
                path.write_bytes(b''.join(rows));return answer
            result, _, scanned = self.generate(runner=rejected)
            self.assert_fallback(result, 'status 100 at tick 19')
            scanned.assert_not_called()

    def test_bad_step_sidecar_does_not_claim_before_facts(self):
        def bad(command, **kwargs):
            answer=self.run_base(command, **kwargs)
            Path(command[command.index('--steps')+1]).write_text('10 0 0\n22 0 1\n')
            return answer
        result, _, _ = self.generate(runner=bad)
        self.assert_fallback(result, 'step')

    def test_provenance_reason_is_escaped_in_markdown(self):
        result, _, _ = self.generate(scan=ValueError('<img>|[bad]\nsecond line'))
        text=summary.local_markdown(result)
        self.assertNotIn('<img>',text);self.assertIn('&lt;img&gt;',text)
        self.assertNotIn('second line',text)
