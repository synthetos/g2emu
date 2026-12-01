# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
import copy
from pathlib import Path
import tempfile
import unittest
from fork_report import verify
from store import LocalStore,canonical


class ForkReportTests(unittest.TestCase):
    def test_hashes_source_binding_and_symlinks(self):
        sha='a'*40
        event=dict(repository=dict(full_name='base/repo'),workflow_run=dict(event='pull_request',status='completed',path='.github/workflows/sim.yml',head_sha=sha,head_repository=dict(full_name='fork/repo'),pull_requests=[dict(number=3)]))
        pr=dict(number=3,state='open',base=dict(repo=dict(full_name='base/repo')),head=dict(sha=sha,repo=dict(full_name='fork/repo')))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);store=LocalStore(root/'view-objects');key=store.put(b'[]\n')
            value=dict(repository='base/repo',commit=sha,pull_request=dict(number=3),programs=[])
            (root/'run-summary.json').write_bytes(canonical(value))
            self.assertEqual(verify(root,event,pr,'base/repo'),value)
            bad=copy.deepcopy(event);bad['workflow_run']['head_sha']='b'*40
            with self.assertRaisesRegex(ValueError,'stale'):verify(root,bad,pr,'base/repo')
            (root/'link').symlink_to(root/'run-summary.json')
            with self.assertRaisesRegex(ValueError,'unsafe'):verify(root,event,pr,'base/repo')
            (root/'link').unlink();store.path(key).write_bytes(b'corrupted gzip')
            with self.assertRaises((ValueError,OSError)):verify(root,event,pr,'base/repo')
