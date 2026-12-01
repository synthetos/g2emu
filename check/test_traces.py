# SPDX-License-Identifier: GPL-2.0-only
import json
from pathlib import Path
import tempfile
import unittest
from test_viewpack import fixture
from store import LocalStore
import recording_lock
from traces import build_traces

class TraceTests(unittest.TestCase):
    def test_parallel_matches_serial_and_metadata_changes_identity(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);tasks=[]
            for name,scale in [('a',40),('b',80)]:
                fixture(r/'captures'/name,scale=scale)
                entry,_=recording_lock.entry(r/'captures'/(name+'.jsonl'),name)
                tasks.append((name,entry,r/'captures',r/'fallback',None,None,None,r/'objects'))
            serial=build_traces(tasks,1);parallel=build_traces(tasks,2)
            self.assertEqual(serial,parallel)
            store=LocalStore(r/'objects');self.assertTrue(all(error is None for _,_,error in serial))
            for name,key,error in serial:
                self.assertEqual(json.loads(store.get(key))['kind'],'viewpack-index')
            original=serial[0][1];fixture(r/'captures/a',scale=80)
            self.assertNotEqual(build_traces(tasks[:1],1)[0][1],original)
            (r/'captures/a.steps').write_text('10 0 0\n')
            self.assertIsNone(build_traces(tasks[:1],1)[0][1])
    def test_invalid_worker_count(self):
        for n in [0,-1,33,True]:
            with self.assertRaises(ValueError):build_traces([],n)
