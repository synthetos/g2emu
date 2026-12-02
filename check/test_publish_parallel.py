import json,tempfile,time,unittest
from io import BytesIO
from pathlib import Path
from threading import Lock
from unittest.mock import patch
from urllib.error import HTTPError
import publish
from publish_identity import Identity
from store import LocalStore,canonical

class Reply(BytesIO):
    status=200

class ParallelTests(unittest.TestCase):
    def test_bound_summary_last_and_failure(self):
        for fail in (False,True):
            with self.subTest(fail=fail),tempfile.TemporaryDirectory() as d:
                store=LocalStore(d)
                leaves=[store.put(canonical([i])) for i in range(18)]
                root=store.put(canonical(dict(kind='viewpack-index',schema=1,overview=[dict(sha256=k) for k in leaves],detail=[],lanes=[])))
                s=dict(schema=1,repository='a/b',profile=dict(dda_hz=1000),programs=[dict(program='a',status='measured',trace=root)])
                lock=Lock();state=dict(active=0,peak=0,stored=0,summary=0)
                class Opener:
                    def open(self,req,timeout):
                        if req.method=='POST':return Reply(b'{"present":[]}')
                        if '/runs/' in req.full_url:
                            assert state['active']==0 and state['stored']==19
                            state['summary']+=1;return Reply()
                        with lock:
                            state['active']+=1;state['peak']=max(state['peak'],state['active'])
                        time.sleep(.01)
                        with lock:state['active']-=1
                        if fail and req.full_url.endswith(leaves[0]):raise HTTPError(req.full_url,403,'test',{},BytesIO())
                        with lock:state['stored']+=1
                        return Reply()
                with patch.object(publish,'build_opener',return_value=Opener()):
                    if fail:
                        with self.assertRaisesRegex(ValueError,'HTTP 403'):publish.publish(s,store,'https://example.test','token','1',workers=4)
                    else:publish.publish(s,store,'https://example.test','token','1',workers=4)
                self.assertGreater(state['peak'],1);self.assertLessEqual(state['peak'],4)
                self.assertEqual(state['summary'],int(not fail));self.assertEqual(state['active'],0)

    def test_identity_age_and_rejected_token_coalescing(self):
        env=dict(ACTIONS_ID_TOKEN_REQUEST_URL='https://example.test/token?x=1',ACTIONS_ID_TOKEN_REQUEST_TOKEN='request-secret')
        class Opener:
            calls=0
            def open(self,req,timeout):
                self.calls+=1
                self.assert_url=req.full_url
                return Reply(json.dumps(dict(value='token-'+str(self.calls))).encode())
        opener=Opener()
        with patch.dict('os.environ',env),patch('publish_identity.build_opener',return_value=opener),patch('publish_identity.monotonic',return_value=0) as clock:
            identity=Identity(audience='g2view');self.assertEqual(opener.calls,0)
            first=identity.get();self.assertEqual(identity.get(),first)
            clock.return_value=179;self.assertEqual(identity.get(),first)
            clock.return_value=180;second=identity.get();self.assertNotEqual(second,first)
            self.assertEqual(identity.get(rejected=first),second)
            third=identity.get(rejected=second);self.assertNotEqual(third,second)
            self.assertEqual(opener.calls,3);self.assertTrue(opener.assert_url.endswith('&audience=g2view'))

    def test_401_refresh_once_including_summary(self):
        for success in (True,False):
            with tempfile.TemporaryDirectory() as d:
                calls=[]
                class Credentials:
                    def __init__(self,*a):pass
                    def get(self,rejected=None):return 'new' if rejected else 'old'
                class Opener:
                    def open(self,req,timeout):
                        calls.append(req.get_header('Authorization'))
                        if len(calls)==1 or not success:raise HTTPError(req.full_url,401,'expired',{},BytesIO())
                        return Reply()
                with patch.object(publish,'Identity',Credentials),patch.object(publish,'build_opener',return_value=Opener()):
                    s=dict(schema=1,repository='a/b',programs=[],profile=dict(dda_hz=1000))
                    if success:publish.publish(s,LocalStore(d),'https://example.test',None,'1',audience='g2view')
                    else:
                        with self.assertRaisesRegex(ValueError,'HTTP 401'):publish.publish(s,LocalStore(d),'https://example.test',None,'1',audience='g2view')
                self.assertEqual(calls,['Bearer old','Bearer new'])

    def test_dependencies_finish_before_any_root_and_summary(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from preview import render
        with tempfile.TemporaryDirectory() as d:
            store=LocalStore(d)
            pieces=[store.put(canonical([i])) for i in range(4)]
            image=store.put(render([dict(hz=1000,end=1,runs=['run'])],'one',[0,1]))
            roots=[store.put(canonical(dict(kind='viewpack-index',schema=1,title=str(i),overview=[dict(sha256=k) for k in pieces],detail=[],lanes=[]))) for i in range(2)]
            s=dict(schema=1,repository='a/b',profile=dict(dda_hz=1000),programs=[dict(program=str(i),status='measured',trace=root,image=image) for i,root in enumerate(roots)])
            dependencies=set(pieces+[image]);finished=set();requested=[];lock=Lock()
            blocked=Event();release=Event()
            class Opener:
                def open(self,req,timeout):
                    if req.method=='POST':return Reply(b'{"present":[]}')
                    key=req.full_url.rsplit('/',1)[1]
                    with lock:requested.append(key)
                    if key==image:
                        blocked.set()
                        if not release.wait(5):raise RuntimeError('test dependency not released')
                    with lock:
                        if key in roots:assert dependencies<=finished,'root arrived before dependencies finished'
                        if '/runs/' in req.full_url:assert dependencies|set(roots)<=finished,'summary arrived before roots finished'
                        finished.add(key)
                    return Reply()
            with patch.object(publish,'build_opener',return_value=Opener()),ThreadPoolExecutor(max_workers=1) as runner:
                future=runner.submit(publish.publish,s,store,'https://example.test','token','run',workers=8)
                try:
                    self.assertTrue(blocked.wait(5))
                    with lock:self.assertTrue(set(roots).isdisjoint(requested));self.assertNotIn('run',requested)
                finally:release.set()
                future.result(timeout=5)
            self.assertTrue(dependencies|set(roots)<=finished)
            self.assertEqual(requested[-1],'run')

    def test_pool_replaces_finished_work_while_first_request_waits(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        blocked=Event();release=Event();replacement=Event()
        def operation(n):
            if n==0:
                blocked.set()
                if not release.wait(5):raise RuntimeError('not released')
            if n==2:replacement.set()
            return n
        with ThreadPoolExecutor(max_workers=1) as runner:
            future=runner.submit(publish.parallel,list(range(5)),operation,2,lambda:None)
            try:
                self.assertTrue(blocked.wait(5))
                self.assertTrue(replacement.wait(5),'pool waited for its slowest request')
            finally:release.set()
            self.assertEqual(future.result(timeout=5),list(range(5)))

    def test_parallel_presence_validates_every_response_before_put(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        for invalid in (False,True):
            with self.subTest(invalid=invalid),tempfile.TemporaryDirectory() as d:
                store=LocalStore(d)
                leaves=[store.put(canonical([i])) for i in range(129)]
                root=store.put(canonical(dict(kind='viewpack-index',schema=1,overview=[dict(sha256=k) for k in leaves],detail=[],lanes=[])))
                s=dict(schema=1,repository='a/b',profile=dict(dda_hz=1000),programs=[dict(program='a',status='measured',trace=root)])
                entered=Event();release=Event();lock=Lock();calls=[];puts=[]
                class Opener:
                    def open(self,req,timeout):
                        if req.method=='POST':
                            with lock:
                                calls.append(req)
                                if len(calls)==2:entered.set()
                            if not release.wait(5):raise RuntimeError('presence not released')
                            batch=json.loads(req.data)['sha256']
                            return Reply(json.dumps(dict(present=['bad'] if invalid else batch)).encode())
                        puts.append(req.full_url);return Reply()
                with patch.object(publish,'build_opener',return_value=Opener()),ThreadPoolExecutor(max_workers=1) as runner:
                    future=runner.submit(publish.publish,s,store,'https://example.test','token','1',workers=2)
                    try:
                        self.assertTrue(entered.wait(5),'presence checks did not overlap')
                        self.assertEqual(puts,[])
                    finally:release.set()
                    if invalid:
                        with self.assertRaisesRegex(ValueError,'unique subset'):future.result(timeout=5)
                        self.assertEqual(puts,[])
                    else:
                        future.result(timeout=5)
                        self.assertEqual(len(puts),1);self.assertIn('/runs/',puts[0])

    def test_failure_stops_scheduling_and_drains_inflight(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        started=Event();observed=Event();release=Event();calls=[]
        def operation(n):
            calls.append(n)
            if n==0:
                self.assertTrue(started.wait(5))
                raise ValueError('first request refused')
            started.set()
            if not release.wait(5):raise RuntimeError('not released')
        with ThreadPoolExecutor(max_workers=1) as runner:
            future=runner.submit(publish.parallel,list(range(10)),operation,2,observed.set)
            try:
                self.assertTrue(observed.wait(5))
                self.assertEqual(sorted(calls),[0,1])
                self.assertFalse(future.done(),'returned before the in-flight request finished')
            finally:release.set()
            with self.assertRaisesRegex(ValueError,'first request refused'):future.result(timeout=5)
        self.assertEqual(sorted(calls),[0,1])
