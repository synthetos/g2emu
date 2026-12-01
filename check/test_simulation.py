# SPDX-License-Identifier: GPL-2.0-only
import copy,json,tempfile,unittest
from pathlib import Path
from request_snapshot import snapshot,verify,bounded,extract,sha
from simulation_comment import announcement,result
from simulation_contract import validate
from test_viewpack import fixture
from unittest.mock import patch
from simulate import simulate
from motion_coverage import motion,note
from store import canonical

class SimulationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.r=Path(self.tmp.name)
        self.setup=self.r/'setup';self.setup.write_text('G21\n')
        self.event={'action':'created','repository':{'full_name':'synthetos/g2'},'issue':{'number':42,'body':''},'sender':{'id':1,'type':'User'},'comment':{'id':5,'body':'/simulate\n```gcode\nG1 X1\n```'}}
    def make(self,event=None,dest='snapshot'):
        return snapshot(event or self.event,'issue_comment',self.r/dest,repository='synthetos/g2',run_id=10,run_attempt=1,commit='a'*40,tools_commit='b'*40,setup=self.setup)
    def test_freezes_bytes_and_rejects_changed_artifact_or_identity(self):
        m=self.make();self.event['comment']['body']='edited'
        self.assertEqual(verify(self.r/'snapshot'),m)
        with self.assertRaises(ValueError):verify(self.r/'snapshot',run_attempt=2)
        (self.r/'snapshot/reproducer.gcode').write_text('G1 X2\n')
        with self.assertRaises(ValueError):verify(self.r/'snapshot')
    def test_hostile_text_stays_data_and_is_not_announced(self):
        self.event['comment']['body']='/simulate\n```gcode\n; $(touch /tmp/PWN) `id` <script> x|y\n::set-output name=x::bad\nG1 X1\n```'
        m=self.make();text=announcement(m)
        self.assertNotIn('touch',text);self.assertNotIn('<script>',text);self.assertNotIn('::set-output',text)
        self.assertIn('$(touch', (self.r/'snapshot/reproducer.gcode').read_text())
    def test_bounds_and_ambiguous_fences(self):
        for text in ('x'*32769,'x\x00','x\r','☃','x'*257,'\n'*2001):
            with self.assertRaises(ValueError):bounded(text)
        for suffix in ('\n```gcode\nG0 X0\n```','\n```bash\nid\n```','\nextra prose'):
            e=copy.deepcopy(self.event);e['comment']['body']+=suffix
            with self.assertRaises(ValueError):self.make(e)
        self.assertEqual(bounded('G1 X1\r\n'),b'G1 X1\n')
    def test_form_gcode_requests_without_opt_in(self):
        e=copy.deepcopy(self.event);e['action']='opened'
        e['issue']['body']='### G-code reproducer\n\n```gcode\nG1 X1\n```\n\n### Control G-code\n\n_No response_\n'
        self.assertEqual(extract(e,'issues'),{'gcode':'G1 X1\n'})
        e['action']='edited';self.assertIsNone(extract(e,'issues'))
        e['action']='opened'
        for value in ('','_No response_','```gcode\n\n```','```gcode\n_No response_\n```'):
            e['issue']['body']='### G-code reproducer\n\n'+value+'\n\n### Control G-code\n\n_No response_\n'
            self.assertIsNone(extract(e,'issues'))
            self.assertIsNone(snapshot(e,'issues',self.r/'not-created',repository='synthetos/g2',run_id=10,run_attempt=1,commit='a'*40,tools_commit='b'*40,setup=self.setup))
            self.assertFalse((self.r/'not-created').exists())
        e['issue']['body']='Ordinary issue with ```gcode G1 X1```'
        self.assertIsNone(extract(e,'issues'))

    def test_single_control_and_failure_shapes(self):
        self.event['comment']['body']+='\n```control\nG1 X2\n```';m=self.make()
        def fake(source,binary,setup,prefix,timeout):fixture(prefix)
        with patch('simulate.run_piece',side_effect=fake), patch('simulate.scan',return_value={'violations':[]}):s=simulate(self.r/'snapshot','unused',self.setup,self.r/'result',{'name':'due','dda_hz':100000})
        validate(s,m);self.assertEqual(s['totals']['changed'],0);self.assertTrue(s['simulation']['overlay'])
        text=result(m,s,'https://example.test','10-1');self.assertIn('2 submitted programs',text);self.assertNotIn('before',text)
        from store import LocalStore
        image=LocalStore(self.r/'result/objects').get(s['programs'][0]['image']);self.assertIn(b'reproducer',image);self.assertNotIn(b'>before<',image)
        for mut in (lambda x:x['simulation'].update(extra=1),lambda x:x['programs'][0].update(status='changed'),lambda x:x['totals'].update(changed=1)):
            bad=copy.deepcopy(s);mut(bad)
            with self.assertRaises(ValueError):validate(bad,m)
        with patch('simulate.run_piece',side_effect=ValueError('simulator exceeded wall-time limit')):failed=simulate(self.r/'snapshot','unused',self.setup,self.r/'failed',{'name':'due','dda_hz':100000})
        validate(failed,m);self.assertEqual(failed['totals']['failed'],2);self.assertIsNone(failed['simulation']['overlay'])
    def test_coverage_is_machine_fact(self):
        self.assertTrue(motion('g2core/plan_exec.cpp'));self.assertTrue(motion('sim/host/main.cpp'));self.assertFalse(motion('g2core/README.md'))
        self.assertTrue(note(dict(motion_sources_changed=True,recordings_changed=0,programs_added=0)))
        self.assertFalse(note(dict(motion_sources_changed=True,recordings_changed=0,programs_added=1)))

    def test_preview_overlay_and_observed_failure(self):
        from preview import render,validate_image
        from viewpack import convert
        from store import LocalStore
        fixture(self.r/'control');fixture(self.r/'reproducer',((10,0),(25,1)))
        svg=render(convert([('control',self.r/'control'),('reproducer',self.r/'reproducer')],title='submitted/overlay'),'submitted/overlay',[0,25])
        validate_image(svg);self.assertIn(b'>control<',svg);self.assertIn(b'>reproducer<',svg);self.assertNotIn(b'>before<',svg)
        m=self.make()
        with patch('simulate.run_piece',side_effect=lambda source,binary,setup,prefix,timeout:fixture(prefix)),patch('simulate.scan',return_value={'violations':[{'program':'submitted/reproducer','check':'A','tick':20,'axis':'x','value':2.0}]}):
            s=simulate(self.r/'snapshot','unused',self.setup,self.r/'violation',{'name':'due','dda_hz':100000})
        validate(s,m);self.assertEqual(s['programs'][0]['failure']['stage'],'limits');self.assertIsNotNone(s['programs'][0]['trace'])
        self.assertIn('limit violation observed',result(m,s,'https://example.test','10-1'))

    def test_crlf_artifact_mutation_is_not_approved_bytes(self):
        self.make();p=self.r/'snapshot/reproducer.gcode';p.write_bytes(p.read_bytes().replace(b'\n',b'\r\n'))
        with self.assertRaises(ValueError):verify(self.r/'snapshot')

    def test_request_shapes_reject_duplicates_and_pr_comments(self):
        e=copy.deepcopy(self.event);e['comment']['body']+="\n```control\nG1 X2\n```\n```control\nG1 X3\n```"
        with self.assertRaises(ValueError):self.make(e)
        e=copy.deepcopy(self.event);e['issue']['pull_request']={'url':'ignored'};self.assertIsNone(extract(e,'issue_comment'))
        e=copy.deepcopy(self.event);e['sender']['type']='Bot';self.assertIsNone(extract(e,'issue_comment'))
        e=copy.deepcopy(self.event);e['comment']['body']='/simulate $(id)';self.assertIsNone(extract(e,'issue_comment'))

    def test_simulator_time_limit_and_nonzero_exit(self):
        from simulate import run_piece
        import os
        source=self.r/'program.gcode';source.write_text('G1 X1\n')
        for name,script,timeout,reason in [('timeout','#!/usr/bin/python3\nimport time\ntime.sleep(10)\n',.05,'wall-time'),('crash','#!/bin/sh\nexit 7\n',1,'code 7')]:
            binary=self.r/name;binary.write_text(script);binary.chmod(0o755)
            with self.assertRaisesRegex(ValueError,reason):run_piece(source,binary,self.setup,self.r/(name+'-out')/'capture',timeout)

    def test_snapshot_symlink_is_rejected(self):
        self.make();(self.r/'alias').symlink_to(self.r/'snapshot',target_is_directory=True)
        with self.assertRaises(ValueError):verify(self.r/'alias')

    def test_workflow_verification_binds_external_approved_digest(self):
        import os,sys
        from simulation_ci import main
        m=self.make()
        env=dict(GITHUB_REPOSITORY='synthetos/g2',GITHUB_RUN_ID='10',GITHUB_RUN_ATTEMPT='1',GITHUB_SHA='a'*40,SIM_TOOLS_COMMIT='b'*40,SIM_REQUEST_SHA256=sha(canonical(m)))
        with patch.dict(os.environ,env),patch.object(sys,'argv',['simulation_ci','verify','--snapshot',str(self.r/'snapshot')]):main()
        env['SIM_REQUEST_SHA256']='c'*64
        with patch.dict(os.environ,env),patch.object(sys,'argv',['simulation_ci','verify','--snapshot',str(self.r/'snapshot')]):
            with self.assertRaisesRegex(ValueError,'approved digest'):main()
