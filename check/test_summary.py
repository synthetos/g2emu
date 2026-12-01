# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from test_viewpack import fixture
from store import canonical,LocalStore
import recording_lock
import summary


class SummaryTests(unittest.TestCase):
    def test_changed_pair_determinism_and_untrusted_pr(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); before=root/'before';after=root/'after'
            fixture(before/'one');fixture(after/'one',((10,0),(21,1)))
            def lock(folder,dest):
                item,profile=recording_lock.entry(folder/'one.jsonl','one')
                dest.write_bytes(canonical(dict(schema=1,recipe='g2core-main-v1',profile=profile,programs=[item])))
            lock(before,root/'base.json');lock(after,root/'lock.json')
            (root/'known.json').write_bytes(canonical(dict(version=1,violations=[])))
            (root/'event.json').write_bytes(canonical(dict(pull_request=dict(number=1,title='<img>',html_url='https://example.test',user=dict(login='a'),body='x'*5000))))
            args=SimpleNamespace(base_lock=root/'base.json',lock=root/'lock.json',report=root/'known.json',known=root/'known.json',store=root/'store',captures=after,base_captures=before,pack_captures=root/'pack',binary=None,corpus=None,setup=None,base_binary=None,base_corpus=None,base_setup=None,lod=True,repository='a/b',commit='a'*40,base_commit='b'*40,event=root/'event.json')
            data=summary.generate(args);self.assertEqual(data,summary.generate(args))
            result=json.loads(data);p=result['programs'][0]
            self.assertEqual(p['status'],'changed');self.assertEqual(p['first_difference']['record'],2)
            self.assertEqual(result['pull_request']['title'],'<img>');self.assertEqual(len(result['pull_request']['body']),4000)
            self.assertIsNotNone(p['pack'])
            index=json.loads(LocalStore(args.store).get(p['pack']))
            self.assertEqual(index['meta']['bookmarks'], [['First difference',0,21]])
            saved=(root/'known.json').read_bytes()
            (root/'report.json').write_bytes(saved)
            args.report=root/'report.json'
            (root/'report.json').unlink()
            missing=json.loads(summary.generate(args))['programs'][0]
            self.assertEqual(missing['failure']['stage'],'limits')
            args.report=root/'known.json'
            (after/'one.jsonl').unlink()
            failed=json.loads(summary.generate(args))['programs'][0]
            self.assertEqual(failed['status'],'failed');self.assertEqual(failed['failure']['stage'],'run')

    def test_violation_annotations_are_not_new_measurements(self):
        old=dict(version=1,violations=[dict(program='a',check='B',delta=.1,finding=42,kind='explanation')])
        new=dict(version=1,violations=[dict(program='a',check='B',delta=.1)])
        self.assertEqual(summary.delta(summary.violations(old),summary.violations(new)),([],[]))

    def test_serialization_tolerance_and_unsafe_program(self):
        old=[dict(program='a',check='B',duration=1.0)]
        new=[dict(program='a',check='B',duration=1.00000001)]
        self.assertEqual(summary.delta(old,new),([],[]))
        with self.assertRaises(ValueError):
            summary.violations(dict(version=1,violations=[dict(program='../outside')]))

    def test_local_table_treats_text_as_data(self):
        value=dict(profile=dict(dda_hz=100000),totals=dict(programs=1,changed=1,failed=1),programs=[dict(
            program='<img>|[link]',status='failed',failure=dict(reason='bad\nnext'))])
        table=summary.local_markdown(value)
        self.assertNotIn('<img>',table)
        self.assertNotIn('|[link]',table)
        self.assertIn('bad next',table)

    def test_recapture_uses_explicit_binary_and_rejects_wrong_output(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);fixture(root/'one')
            expected,_=recording_lock.entry(root/'one.jsonl','one')
            (root/'one.steps').unlink()
            def run(command, **kwargs):
                self.assertEqual(command[0],str(root/'base-build/sim'))
                self.assertEqual(command[1],str(root/'base-corpus/one.gcode'))
                fixture(root/'one',((10,0),(21,1)))
                return SimpleNamespace(returncode=0)
            with patch('summary.subprocess.run',side_effect=run):
                with self.assertRaisesRegex(ValueError,'does not reproduce'):
                    summary.capture(root/'one',expected,'one',root/'base-build/sim',root/'base-corpus',root/'setup')
