# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import recording_lock
import summary
from store import canonical
from test_viewpack import fixture
from text_bounds import bounded_text


class ReportFixTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        r = self.root = Path(self.temp.name)
        fixture(r/'before/one'); fixture(r/'after/one', ((10,0),(21,1)))
        for folder, dest in [('before','base-lock'),('after','lock')]:
            entry, profile = recording_lock.entry(r/folder/'one.jsonl', 'one')
            (r/(dest+'.json')).write_bytes(canonical(dict(schema=1, recipe='g2core-main-v1', profile=profile, programs=[entry])))
        for file in ('known','base-known','report'):
            (r/(file+'.json')).write_bytes(canonical(dict(version=1, violations=[])))
        self.args = SimpleNamespace(base_lock=r/'base-lock.json', lock=r/'lock.json', report=r/'report.json', known=r/'known.json', base_known=r/'base-known.json', store=r/'store', captures=r/'after', base_captures=r/'before', pack_captures=r/'pack', binary=None, corpus=None, setup=None, base_binary=None, base_corpus=None, base_setup=None, lod=True, repository='synthetos/g2', commit='a'*40, base_commit='b'*40, event=None)
        self.probe = dict(program='short_collinear_stop', check='B', forward=1.0, reverse=2.0, delta=1.0, tolerance=0.01)

    def write(self, name, value):
        (self.root/(name+'.json')).write_bytes(canonical(value))

    def test_reviewed_synthetic_removal_does_not_create_corpus_failure(self):
        self.write('base-known', dict(version=1, violations=[self.probe]))
        self.write('report', dict(version=1, violations=[], symmetry=[{**self.probe,'delta':0.0,'reverse':1.0}]))
        s=json.loads(summary.generate(self.args))
        self.assertEqual(s['totals'],dict(programs=1,changed=1,failed=0,violations_added=0,violations_removed=0))
        self.assertEqual([p['program'] for p in s['programs']], ['one'])
        self.assertEqual(s['limit_only'],[dict(program='short_collinear_stop',status='passed',violations=[],violations_added=[],violations_removed=[self.probe])])
        self.assertIn('short_collinear_stop', summary.local_markdown(s))
        self.assertIn('| short_collinear_stop | passed | 0 | 0 | 1 |', summary.local_markdown(s))

    def test_unexpected_synthetic_violation_remains_visible_and_failed(self):
        self.write('report',dict(version=1,violations=[self.probe]))
        s=json.loads(summary.generate(self.args));p=s['limit_only'][0]
        self.assertEqual(p['status'],'failed');self.assertEqual(p['violations_added'],[self.probe]);self.assertEqual(p['violations'],[self.probe])
        self.assertEqual(p['failure']['stage'],'limits');self.assertEqual(s['totals']['failed'],0)
        self.assertIn('failed',summary.local_markdown(s))

    def test_missing_expected_synthetic_violation_is_still_failed(self):
        self.write('known',dict(version=1,violations=[self.probe]))
        s=json.loads(summary.generate(self.args));self.assertEqual(s['limit_only'][0]['status'],'failed')
        self.assertIn('removed violation',s['limit_only'][0]['failure']['reason'])

    def test_real_corpus_limit_failure_stays_on_the_program(self):
        self.write('report',dict(version=1,violations=[{**self.probe,'program':'one'}]))
        s=json.loads(summary.generate(self.args));self.assertEqual(s['programs'][0]['status'],'failed')
        self.assertEqual(s['totals']['failed'],1);self.assertNotIn('limit_only',s)

    def test_utf16_bounds_do_not_split_pairs(self):
        for bound in (200,500,1000,2000,4000):
            for value in ('😀'*(bound+1), 'x'*(bound-1)+'😀more', 'x'*(bound-2)+'😀more'):
                out=bounded_text(value,bound)
                self.assertLessEqual(len(out.encode('utf-16-le'))//2,bound)
                self.assertTrue(value.startswith(out));out.encode('utf-8')
        self.assertEqual(bounded_text('x'*199+'😀',200),'x'*199)

    @unittest.skipUnless(os.environ.get('G2VIEW_SCHEMA'), 'set G2VIEW_SCHEMA to run actual Worker schema interoperability')
    def test_every_bounded_field_against_actual_worker_schema(self):
        # Exercise producer paths, not just the truncation helper. Cases straddle
        # a pair at the boundary and end exactly on a complete supplementary pair.
        inputs=[]
        for pad in (0,1,2):
            text=lambda bound: ('x'*(bound-pad)+'😀'*bound)
            event={'pull_request':dict(number=1,title=text(1000),html_url=text(2000),user=dict(login=text(200)),body=text(4000))}
            self.write('event',event);self.args.event=self.root/'event.json'
            with patch('summary.capture',side_effect=ValueError(text(500))):
                s=json.loads(summary.generate(self.args))
            self.assertEqual(s['programs'][0]['status'],'failed');inputs.append(s)
            for field,bound in [('title',1000),('url',2000),('author',200),('body',4000)]:
                self.assertLessEqual(len(s['pull_request'][field].encode('utf-16-le'))//2,bound)
            self.assertLessEqual(len(s['programs'][0]['failure']['reason'].encode('utf-16-le'))//2,500)
        script="""import {pathToFileURL} from 'node:url';import fs from 'node:fs';
const {validateSummary}=await import(pathToFileURL(process.env.G2VIEW_SCHEMA));
for(const s of JSON.parse(fs.readFileSync(0,'utf8')))validateSummary(s,'synthetos/g2');
console.log('actual Worker accepted all supplementary-character field boundaries');"""
        result=subprocess.run(['node','--input-type=module','-e',script],input=json.dumps(inputs),text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_unchanged_program_has_single_trace_without_pair(self):
        self.args.base_lock=self.args.lock
        s=json.loads(summary.generate(self.args));p=s['programs'][0]
        self.assertEqual(p['status'],'unchanged');self.assertIsNone(p['pack'])
        from store import LocalStore
        index=json.loads(LocalStore(self.args.store).get(p['trace']))
        self.assertEqual(index['kind'],'viewpack-index')
        self.assertEqual(index['meta']['runs'],['run'])
        self.assertEqual(s['totals']['changed'],0)

    def test_missing_trace_inputs_are_explicit_failure(self):
        self.args.base_lock=self.args.lock
        (self.args.captures/'one.steps').unlink()
        s=json.loads(summary.generate(self.args));p=s['programs'][0]
        self.assertIsNone(p['trace']);self.assertEqual(p['status'],'failed')
        self.assertIn('trace unavailable',p['failure']['reason'])

    def test_coverage_field_and_shared_note(self):
        self.args.source_root=self.root
        value=dict(motion_sources_changed=True,recordings_changed=0,programs_added=0)
        with patch('motion_coverage.measure',return_value=value):s=json.loads(summary.generate(self.args))
        self.assertEqual(s['coverage'],value)
        self.assertIn('review coverage',summary.local_markdown(s))
