# SPDX-License-Identifier: GPL-2.0-only
"""Exercise producer slices with real g2view decoding functions, not a Python imitation."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from store import LocalStore
from test_viewpack import fixture
from viewpack import convert
from viewpack_lod import build_index

READER = Path(__file__).parent / 'fixtures/g2view-cb0f829.js'
SCRIPT = r'''
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
const data=JSON.parse(fs.readFileSync(0,'utf8'));
const source=fs.readFileSync(process.argv[1],'utf8');
const ctx={};vm.createContext(ctx);
function include(first,last){
 const a=source.indexOf(first),b=source.indexOf(last,a);
 assert.ok(a>=0&&b>a,'reader function boundaries changed; review the harness');
 vm.runInContext(source.slice(a,b),ctx);
}
include('  function lower(', '  function fmtT(');
include('  function num(', '  function niceStep(');
const output=[];
for(const part of data.slices){
 const chunk=ctx.makeChunk(data.hz,part.start,part.end,part.d,part.flips,part.predecessor);
 for(let i=0;i<chunk.t.length;i++)output.push([Math.round(chunk.t[i]*data.hz),+ctx.reverse(chunk,i)]);
 if(part.predecessor){
  const dt=(part.start+part.d[0]-part.predecessor[0])/data.hz;
  assert.ok(Math.abs(ctx.interval(chunk,0)-dt)<1e-12,'predecessor must still provide first interval');
 }
}
assert.deepEqual(output,data.expected,'indexed directions disagree with source pulses');
const lane=data.lane;
const single=ctx.makeChunk(data.hz,0,data.end,lane.d,lane.flips,null);
const whole=Array.from(single.t,(t,i)=>[Math.round(t*data.hz),+ctx.reverse(single,i)]);
assert.deepEqual(whole,data.expected,'single-file directions disagree with source pulses');
assert.deepEqual(output,whole,'single-file and indexed forms disagree');
'''

class ReaderDirectionTests(unittest.TestCase):
    def test_reverse_predecessor_continuation_and_reversal_in_actual_reader(self):
        reader=Path(os.environ.get('G2VIEW_READER',READER)).resolve()
        self.assertTrue(reader.is_file(),f'reader source missing: {reader}')
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);prefix=root/'run'
            expected=((199999,1),(200000,1),(200001,1),(400000,0),(400001,1))
            fixture(prefix,expected)
            pack=convert([('run',prefix)]);store=LocalStore(root/'objects')
            index=build_index(pack,store)
            slices=[json.loads(store.get(row['sha256'])) for row in index['detail']]
            self.assertEqual([p['predecessor'] for p in slices],[None,[199999,1],[200001,1]])
            data=dict(hz=pack[0]['hz'],end=pack[0]['end'],expected=expected,slices=slices,
                      lane=next(lane for lane in pack if lane['kind']=='pulses'))
            # Node is required: silently skipping this would lose the cross-reader guarantee.
            done=subprocess.run(['node','--input-type=module','-e',SCRIPT,str(reader)],input=json.dumps(data),text=True,capture_output=True,timeout=20)
            self.assertEqual(done.returncode,0,done.stdout+done.stderr)
