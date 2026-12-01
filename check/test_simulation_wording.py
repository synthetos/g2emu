import copy
import unittest
from simulation_comment import evidence_value, result
import test_simulation
from store import canonical
from request_snapshot import sha

class WordingTests(unittest.TestCase):
    setUp = test_simulation.SimulationTests.setUp
    make = test_simulation.SimulationTests.make
    def test_verdicts_and_raw_values_unchanged(self):
        m=self.make()
        p=dict(program='submitted/reproducer',status='measured',violations_added=[],trace=None)
        s=dict(profile=dict(dda_hz=400000),repository='synthetos/g2',programs=[p],simulation=dict(request_sha256=sha(canonical(m)),overlay=None))
        clean=result(m,s,'https://example.test','10-1')
        self.assertIn('0 with a limit violation, 0 could not be run',clean)
        self.assertIn('measured; no limit violations observed',clean)
        p.update(status='failed',failure=dict(stage='limits',reason='observed 1 limit violations'),violations_added=[dict(check='A',axis='X',tick=1785162,step=299.99997,bound=97.4278579257)])
        original=copy.deepcopy(s)
        text=result(m,s,'https://example.test','10-1')
        self.assertIn('1 with a limit violation, 0 could not be run',text)
        self.assertIn('limit violation observed',text)
        self.assertIn('300 mm/min',text);self.assertIn('97.43 mm/min',text)
        self.assertIn('1785162 | 4.463',text);self.assertEqual(s,original)
        p.update(failure=dict(stage='capture',reason='<bad>|reason'),violations_added=[])
        text=result(m,s,'https://example.test','10-1')
        self.assertIn('0 with a limit violation, 1 could not be run',text)
        self.assertIn('could not be run:',text);self.assertNotIn('<bad>',text)
    def test_units_follow_check_and_axis(self):
        self.assertEqual(evidence_value(dict(check='A',axis='B',step=12.34567),'step'),'12.35 deg/min')
        self.assertEqual(evidence_value(dict(check='B',delta=.0001234567),'delta'),'0.0001235 s')
        self.assertEqual(evidence_value(dict(check='unknown',value=12.34567),'value'),'12.35')
