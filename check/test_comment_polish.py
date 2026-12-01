# SPDX-License-Identifier: GPL-2.0-only
import copy
import unittest
from comment import body, MARKER
from run_display import facts_table
from summary import local_markdown
from publish import links, markdown

class CommentPolishTests(unittest.TestCase):
    def sample(self):
        return dict(repository='synthetos/g2', profile=dict(dda_hz=1000),
                    totals=dict(programs=88,changed=0,failed=0,violations_added=0,violations_removed=0),
                    programs=[], limit_only=[dict(program='probe',status='passed',violations=[],violations_added=[],violations_removed=[]) for _ in range(8)])

    def test_nothing_changed_exact_and_shared(self):
        s=self.sample();url='https://example.test/#run=synthetos/g2/42'
        expected=f'No recording changed (88 programs). Limit checks on generated moves: 8, 0 failed. [Open the run]({url})\n'
        self.assertEqual(body(s,'https://example.test','42'),MARKER+'\n'+expected)
        self.assertEqual(markdown(links(s,'42','https://example.test'),s),expected)
        self.assertEqual(local_markdown(s),expected.replace(f' [Open the run]({url})',''))

    def test_failed_program_without_measurements(self):
        s=self.sample();s['programs']=[dict(program='one',status='failed',failure=dict(reason='<bad>|[link]\nnext'))];s['totals']['failed']=1
        text=body(s,'https://example.test','42')
        self.assertIn('0 of 88 programs changed, 1 failed',text)
        self.assertIn('| Program | Status | Failure | Viewer |',text)
        self.assertIn('&lt;bad&gt;&#124;&#91;link&#93; next',text)
        self.assertNotIn('Segments',text);self.assertNotIn('Before source',text)

    def test_limit_only_failed_and_changed_filter_counts(self):
        s=self.sample();s['limit_only'][0].update(status='failed',failure=dict(reason='unexpected'),violations=[{}],violations_added=[{}])
        s['limit_only'][1].update(program='removed-probe',violations_removed=[{},{}])
        text=facts_table(s)
        self.assertIn('8, 1 failed',text)
        self.assertIn('| probe | failed | 1 | 1 | 0 | unexpected |',text)
        self.assertIn('| removed-probe | passed | 0 | 0 | 2 |',text)
        self.assertNotIn('| probe | passed',text);self.assertNotIn('&#91;',text)
        self.assertNotIn('| Program |',text)

    def test_added_measured_and_dynamic_columns(self):
        s=self.sample();entry=dict(segments=1,end_tick=1000,final_steps=[1])
        s['programs']=[dict(program='added',status='added',before=entry,after=entry,base_probe=dict(status='measured'))]
        s['totals']['changed']=1
        text=facts_table(s)
        self.assertIn('Before source',text);self.assertIn('base build, new PR program',text)
        self.assertIn('1 → 1',text);self.assertNotIn('Failure',text)
        self.assertNotIn('First differing record',text);self.assertNotIn('Violations added / removed',text)
        s['programs'][0]['base_probe']=dict(status='unavailable',reason='<timeout>')
        self.assertIn('unavailable: &lt;timeout&gt;',facts_table(s))

    def test_determinism_no_pr_text_and_no_input_mutation(self):
        s=self.sample();s['pull_request']=dict(title='SECRET TITLE',body='SECRET BODY',author='SECRET AUTHOR')
        original=copy.deepcopy(s);text=body(s,'https://example.test','42')
        self.assertEqual(text,body(s,'https://example.test','42'));self.assertEqual(s,original)
        self.assertNotIn('SECRET',text)
        self.assertTrue(body(s,'https://example.test','42',True).startswith(MARKER+'\nNo recording changed'))
