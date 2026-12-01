# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
import unittest
from preview import render, validate_image, program_name, time_ticks


class PreviewTests(unittest.TestCase):
    def test_bounded_deterministic_numeric_svg(self):
        pack=[dict(hz=400000,end=200000,runs=['before','after']),
              dict(kind='pulses',run=0,unit='mm',steps_per_unit=40,d=[100]*2000),
              dict(kind='pulses',run=1,unit='mm',steps_per_unit=40,d=[50]*4000),
              dict(kind='spans',items=[[2000,6000,'ignored <script>']])]
        image=render(pack,'feature/one',[0,80000])
        self.assertEqual(image,render(pack,'feature/one',[0,80000]))
        self.assertLess(len(image),60000);validate_image(image)
        self.assertNotIn(b'script',image)
        self.assertIn(b'mm/min',image);self.assertIn(b'before',image)
        self.assertIn(b'width="960"',image)
        self.assertIn(b'#c2410c',image);self.assertIn(b'#0f766e',image)
        ticks=time_ticks(161434,241434,400000)
        self.assertTrue(3<=len(ticks)<=4)
        self.assertTrue(all(t%1==0 for t in ticks))
        for bad in (b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>',
                    b'<svg xmlns="http://www.w3.org/2000/svg" onload="x"/>',
                    b'<!DOCTYPE svg><svg/>'):
            with self.assertRaises(ValueError):validate_image(bad)
        for bad in ('../a','a/<img>','a b','a\\b'):
            with self.assertRaises(ValueError):program_name(bad)
