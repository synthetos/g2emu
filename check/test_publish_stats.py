import contextlib,io,json,tempfile,unittest
from unittest.mock import patch
from urllib.error import HTTPError
from store import LocalStore,canonical
from publish import publish
from publish_stats import Stats

class Reply(io.BytesIO):
    def __init__(self,body=b'',status=200):super().__init__(body);self.status=status

class StatsTests(unittest.TestCase):
    def test_latency_quantiles(self):
        stats=Stats();out=io.StringIO()
        for n in range(1,21):stats.record('dependencies',10,200,n/10)
        with contextlib.redirect_stderr(out):stats.emit('complete')
        report=json.loads(out.getvalue().split(' ',1)[1]);row=report['phases']['dependencies']
        self.assertEqual(row['latency_seconds'],dict(median=1.05,p95=1.9,worst=2.0))
        self.assertEqual(report['totals']['bytes_sent'],200)
    def test_outcomes_retry_and_redaction(self):
        for fail in (False,True):
            with tempfile.TemporaryDirectory() as d:
                store=LocalStore(d);leaf=store.put(canonical([1]));root=store.put(canonical(dict(kind='viewpack-index',schema=1,lanes=[],overview=[dict(sha256=leaf)],detail=[])))
                s=dict(schema=1,repository='a/b',profile=dict(dda_hz=1000),programs=[dict(program='one',status='measured',trace=root)])
                out=io.StringIO();attempts=[]
                class Opener:
                    def open(self,req,timeout):
                        if req.method=='POST':return Reply(b'{"present":[]}')
                        attempts.append(req.full_url)
                        if len(attempts)==1:raise HTTPError(req.full_url,503,'retry',{},io.BytesIO())
                        if fail:raise HTTPError(req.full_url,403,'refused',{},io.BytesIO())
                        if req.full_url.endswith(leaf):return Reply(b'{"stored":true,"existing":true,"renewed":true}')
                        if req.full_url.endswith(root):return Reply(b'{"stored":true,"existing":true}')
                        return Reply(b'{"stored":true}',201)
                with contextlib.redirect_stderr(out),patch('publish.build_opener',return_value=Opener()):
                    if fail:
                        with self.assertRaises(ValueError):publish(s,store,'https://example.test','secret-token','1')
                    else:publish(s,store,'https://example.test','secret-token','1')
                text=out.getvalue();self.assertNotIn(leaf,text);self.assertNotIn(root,text);self.assertNotIn('secret-token',text);self.assertNotIn('https:',text)
                reports=[json.loads(line.split(' ',1)[1]) for line in text.splitlines() if line.startswith("publish-stats ")]
                final=reports[-1];self.assertEqual(final['event'],'failed' if fail else 'complete')
                self.assertEqual(final['totals']['retried'],1)
                self.assertEqual(final['totals']['refused'],2 if fail else 1)
                self.assertEqual(final['totals']['token_requests'],0)
                if not fail:
                    self.assertEqual([final['totals'][k] for k in ('renewed','existing','stored')],[1,1,1])
                    self.assertEqual(final['totals']['requests'],5)
                    self.assertIn('1 objects already held, 1 renewed, 0 newly stored;',text)
                else:self.assertNotIn('summary',final['phases'])
    def test_preflight_failure_still_reports(self):
        out=io.StringIO()
        with contextlib.redirect_stderr(out),self.assertRaises(ValueError):publish({},None,'invalid',None,'bad',workers=0)
        self.assertIn('"event":"failed"',out.getvalue())
        self.assertIn('"requests":0',out.getvalue())
