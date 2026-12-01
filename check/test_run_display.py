# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
import unittest
from run_display import difference_window, facts_table
from publish import links, markdown


class RunDisplayTests(unittest.TestCase):
    def program(self, tick):
        return dict(program='one', status='changed', first_difference=dict(record=3,tick=tick),
                    before=dict(segments=12,end_tick=200000,final_steps=[1,2]),
                    after=dict(segments=10,end_tick=250000,final_steps=[1,2]),
                    violations_added=[],violations_removed=[{}])

    def test_windows_and_links_match_at_start_middle_and_end(self):
        for tick, expected in [(5000,[0,15000]),(100000,[90000,110000]),(249000,[239000,250000])]:
            p=self.program(tick)
            self.assertEqual(difference_window(p,100000),expected)
            value=dict(repository='a/b',profile=dict(dda_hz=100000),programs=[p])
            url=links(value,'42','https://example.test')[1][1]
            self.assertTrue(url.endswith(f'&t={expected[0]/100000:.9f}-{expected[1]/100000:.9f}'))
        p['first_difference']=None
        self.assertIsNone(difference_window(p,100000))

    def test_facts_and_added_removed_rows(self):
        p=self.program(100000)
        value=dict(repository='a/b',profile=dict(dda_hz=100000),programs=[p])
        table=markdown(links(value,'42','https://example.test'),value)
        self.assertIn('12 → 10',table)
        self.assertIn('2.000 → 2.500',table)
        self.assertIn('| yes | 0 / 1 |',table)
        p['after']['final_steps']=[2,2]
        self.assertIn('| no |',facts_table(value))
        p['before']=None
        self.assertIn('— → 10',facts_table(value))
        self.assertNotIn('Final steps equal',facts_table(value))
        p['before'],p['after']=p['after'],None
        self.assertIn('10 → —',facts_table(value))
