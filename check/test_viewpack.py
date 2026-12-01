# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
import json
from pathlib import Path
import tempfile
import unittest
from store import canonical, LocalStore
from viewpack import convert
from viewpack_lod import build_index


def fixture(prefix, pulses=((10,0),(20,1)), hz=100000, scale=40):
    h=0xcbf29ce484222325
    for k,d in pulses:
        for b in ((k<<1)|d).to_bytes(8,'little'):h=((h^b)*0x100000001b3)&((1<<64)-1)
    main=[dict(t='header',harness=1,board='due' if hz==100000 else 'gquintic-g',dda_hz=hz),
          dict(t='seg',k=1),dict(t='end',k=max([k for k,_ in pulses]+[1]),steps=[len(pulses)],
                                  pos=[sum(1 if d==0 else -1 for _,d in pulses)],hash=[f'{h:016x}'])]
    meta=[dict(t='meta_header',version=1,dda_hz=hz),dict(t='settings',k=0,motors=[dict(axis=0,steps_per_unit=scale)]),
          dict(t='lifecycle',record=1,block=1,load_k=1,end_k=main[-1]['k'],state='completed')]
    prefix.parent.mkdir(parents=True,exist_ok=True)
    Path(str(prefix)+'.jsonl').write_bytes(b''.join(canonical(r) for r in main))
    Path(str(prefix)+'.meta.jsonl').write_bytes(b''.join(canonical(r) for r in meta))
    Path(str(prefix)+'.steps').write_text(''.join(f'{k} 0 {d}\n' for k,d in pulses))


class ViewPackTests(unittest.TestCase):
    def test_rates_scales_directions_and_determinism(self):
        with tempfile.TemporaryDirectory() as d:
            prefix=Path(d)/'run';fixture(prefix)
            pack=convert([('after',prefix)],title='<script>text</script>')
            self.assertEqual(pack[0]['hz'],100000)
            pulse=next(r for r in pack if r['kind']=='pulses')
            self.assertEqual((pulse['steps_per_unit'],pulse['unit'],pulse['d'],pulse['flips']),(40,'mm',[10,10],[1]))
            self.assertEqual(canonical(pack),canonical(convert([('after',prefix)],title='<script>text</script>')))
            self.assertEqual(next(r for r in pack if r['kind']=='spans')['items'][0][2],'block 1')
            Path(str(prefix)+'.steps').write_text('10 0 0\n21 0 1\n')
            with self.assertRaises(ValueError):convert([('after',prefix)])

    def test_empty_pulses_and_scale_epochs(self):
        with tempfile.TemporaryDirectory() as d:
            prefix=Path(d)/'run';fixture(prefix,pulses=())
            self.assertFalse(any(r['kind']=='pulses' for r in convert([('after',prefix)])))
            fixture(prefix)
            with Path(str(prefix)+'.meta.jsonl').open('ab') as f:
                f.write(canonical(dict(t='settings',k=15,motors=[dict(axis=3,steps_per_unit=4)])))
            lanes=[r for r in convert([('after',prefix)]) if r['kind']=='pulses']
            self.assertEqual([r['unit'] for r in lanes],['mm','deg'])
            self.assertEqual([r['d'] for r in lanes],[[10],[20]])

    def test_lod_boundaries_predecessors_and_counts(self):
        with tempfile.TemporaryDirectory() as d:
            prefix=Path(d)/'run';ps=((199999,0),(200000,1),(200001,1),(400000,0))
            fixture(prefix,ps);store=LocalStore(Path(d)/'store')
            index=build_index(convert([('after',prefix)]),store)
            pieces=[json.loads(store.get(r['sha256'],r['bytes'])) for r in index['detail']]
            self.assertEqual([r['first_ordinal'] for r in pieces],[0,1,3])
            self.assertEqual(pieces[1]['predecessor'],[199999,0])
            self.assertEqual(pieces[1]['d'],[0,1])
            reconstructed=[]
            for r in pieces:
                k=r['start'];direction=0
                for i,dt in enumerate(r['d']):
                    k+=dt
                    if i in r['flips']:direction^=1
                    reconstructed.append((k,direction))
            self.assertEqual(tuple(reconstructed),ps)
            overview=json.loads(store.get(index['overview'][0]['sha256']))
            self.assertEqual(sum(r[3] for r in overview['buckets']),4)
            self.assertIsNone(overview['buckets'][0][1])

    def test_unknown_scale_and_rate_mismatch_fail(self):
        with tempfile.TemporaryDirectory() as d:
            prefix=Path(d)/'run';fixture(prefix,scale=0)
            with self.assertRaisesRegex(ValueError,'steps per unit'):
                convert([('after',prefix)])
            fixture(prefix)
            other=Path(d)/'other';fixture(other,hz=400000)
            with self.assertRaisesRegex(ValueError,'tick rate'):
                convert([('before',prefix),('after',other)])
