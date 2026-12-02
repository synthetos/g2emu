# SPDX-License-Identifier: GPL-2.0-only
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from pathlib import Path
import tempfile,json,unittest
from store import LocalStore,canonical
from publish import publish

class PresenceTests(unittest.TestCase):
    def run_case(self, mode):
        calls=[];batches=[];puts=[]
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.assertion=None
                value=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                batches.append(value['sha256']);calls.append('POST')
                response={'present': value['sha256'] if mode=='warm' else []}
                if len(batches)==2:
                    if mode=='alien':response={'present':['f'*64]}
                    if mode=='duplicate':response={'present':[value['sha256'][0]]*2}
                    if mode=='extra':response['extra']=1
                    if mode=='wrongtype':response={'present':False}
                self.send_response(200);self.end_headers();self.wfile.write(json.dumps(response).encode())
            def do_PUT(self):
                self.rfile.read(int(self.headers['Content-Length']));puts.append(self.path);calls.append('PUT')
                self.send_response(201);self.end_headers()
            def log_message(self,*args):pass
        with tempfile.TemporaryDirectory() as d,HTTPServer(('127.0.0.1',0),Handler) as server:
            store=LocalStore(d);keys=[store.put(canonical({'number':i})) for i in range(129)]
            root=store.put(canonical(dict(kind='viewpack-index',schema=1,lanes=[],overview=[dict(sha256=k) for k in keys],detail=[])))
            summary=dict(schema=1,repository='a/b',profile=dict(dda_hz=1000),programs=[dict(program='one',status='unchanged',trace=root,pack=None)])
            thread=Thread(target=server.serve_forever);thread.start()
            try:
                fn=lambda:publish(summary,store,'http://127.0.0.1:'+str(server.server_port),'local-test','1')
                if mode in ('cold','warm'):fn()
                else:
                    with self.assertRaises(ValueError):fn()
                    self.assertEqual(puts,[])
                self.assertEqual(sorted(len(b) for b in batches),[2,128])
                self.assertEqual(calls[:2],['POST','POST'])
                if mode=='warm':self.assertEqual(puts,['/runs/a/b/1'])
                if mode=='cold':
                    self.assertEqual(len(puts),131)
                    root_at=puts.index('/o/sha256/'+root)
                    self.assertTrue(all(puts.index('/o/sha256/'+k)<root_at for k in keys))
                    self.assertEqual(puts[-1],'/runs/a/b/1')
            finally:server.shutdown();thread.join()
    def test_cold_and_warm_trace_closure(self):
        for mode in ('cold','warm'):self.run_case(mode)
    def test_invalid_second_response_prevents_all_puts(self):
        for mode in ('alien','duplicate','extra','wrongtype'):self.run_case(mode)
