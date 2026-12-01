# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
import copy
from pathlib import Path
import tempfile
import unittest
from fork_report import verify, resolve, measurements
from store import LocalStore,canonical


class ForkReportTests(unittest.TestCase):
    def test_hashes_source_binding_and_symlinks(self):
        sha='a'*40
        event=dict(repository=dict(full_name='base/repo'),workflow_run=dict(event='pull_request',status='completed',path='.github/workflows/sim.yml',head_sha=sha,head_branch='feature',head_repository=dict(full_name='fork/repo',owner=dict(login='fork')),pull_requests=[]))
        pr=dict(number=3,state='open',base=dict(sha='b'*40,repo=dict(full_name='base/repo')),head=dict(sha=sha,ref='feature',repo=dict(full_name='fork/repo')))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);store=LocalStore(root/'view-objects');key=store.put(b'[]\n')
            value=dict(schema=1,profile=dict(name='due',dda_hz=100000),repository='forged/repo',commit='c'*40,base_commit='c'*40,pull_request=dict(number=99,title='forged'),verified={'fake':True},programs=[])
            (root/'run-summary.json').write_bytes(canonical(value))
            clean=verify(root,event,pr,'base/repo')
            self.assertEqual(clean['repository'],'base/repo')
            self.assertEqual(clean['commit'],sha)
            self.assertEqual(clean['base_commit'],'b'*40)
            self.assertEqual(clean['pull_request']['number'],3)
            self.assertNotIn('verified',clean)
            self.assertEqual(resolve(event,[pr]),pr)
            self.assertIsNone(resolve(event,[]))
            self.assertIsNone(resolve(event,[pr,pr]))
            bad=copy.deepcopy(event);bad['workflow_run']['head_sha']='b'*40
            with self.assertRaisesRegex(ValueError,'stale'):verify(root,bad,pr,'base/repo')
            (root/'link').symlink_to(root/'run-summary.json')
            with self.assertRaisesRegex(ValueError,'unsafe'):verify(root,event,pr,'base/repo')
            (root/'link').unlink();store.path(key).write_bytes(b'corrupted gzip')
            with self.assertRaises((ValueError,OSError)):verify(root,event,pr,'base/repo')

    def test_measurement_fields_cannot_inject_comment_text(self):
        entry=dict(program='feature/one',sha256='a'*64,bytes=100,records=2,segments=0,end_tick=10,final_steps=[0])
        row=dict(program='feature/one',status='failed',before=entry,after=entry,
                 first_difference=None,pack=None,image=None,violations_added=[],violations_removed=[],
                 failure=dict(stage='run',reason='[click](https://evil) <img>',exit_status=1))
        value=dict(schema=1,profile=dict(name='due',dda_hz=100000),programs=[row])
        clean=measurements(value)
        self.assertEqual(clean['programs'][0]['failure']['reason'],'Contributor-reported run failure')
        for field,bad in [('program','x|[click]'),('status','<img>'),('image','not-a-hash')]:
            changed=copy.deepcopy(value);changed['programs'][0][field]=bad
            with self.assertRaises(ValueError):measurements(changed)
        for bad in ('1',True,-1,float('nan')):
            changed=copy.deepcopy(value);changed['programs'][0]['after']['segments']=bad
            with self.assertRaises(ValueError):measurements(changed)
        changed=copy.deepcopy(value)
        changed['programs'][0]['violations_added']=[dict(program='feature/one',check='A',bound='not numeric')]
        with self.assertRaises(ValueError):measurements(changed)
