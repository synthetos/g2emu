# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
import gzip
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest

import publish
from store import LocalStore, digest, canonical
from preview import render


class PublishTests(unittest.TestCase):
    def test_local_server_order_hashes_and_links(self):
        received = []
        types = []
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200);self.end_headers();self.wfile.write(b'{"present":[]}')
            def do_PUT(self):
                body = self.rfile.read(int(self.headers['Content-Length']))
                received.append((self.path, body, self.headers.get('Authorization')))
                types.append(self.headers.get('Content-Type'))
                # The real service's front end refuses the HTTP library's default client name.
                agent = self.headers.get('User-Agent', '')
                self.send_response(403 if not agent or agent.startswith('Python-urllib') else 201); self.end_headers()
            def log_message(self, *args):
                pass
        with tempfile.TemporaryDirectory() as d, HTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = Thread(target=server.serve_forever); thread.start()
            try:
                store = LocalStore(d)
                leaf = store.put(b'[]\n')
                key = store.put(canonical(dict(kind='viewpack-index', schema=1,
                    overview=[dict(sha256=leaf)], detail=[], lanes=[])))
                image = store.put(render([dict(hz=100000,end=100,runs=['after'])], 'one', [0,100]))
                summary = dict(schema=1, repository='owner/repo', profile=dict(dda_hz=100000), programs=[
                    dict(program='feature/a | [x]', status='changed', pack=key, image=image, first_difference=dict(record=1,tick=1000))])
                result = publish.publish(summary, store, f'http://127.0.0.1:{server.server_port}', 'test-token', '42-2', workers=1)
                self.assertEqual([p for p,_,_ in received], ['/o/sha256/'+leaf, '/o/sha256/'+image, '/o/sha256/'+key, '/runs/owner/repo/42-2'])
                self.assertEqual(digest(gzip.decompress(received[0][1])), leaf)
                self.assertEqual(json.loads(received[3][1]), summary)
                self.assertIn(b'<svg',gzip.decompress(received[1][1]))
                self.assertEqual(types[1], 'image/svg+xml')
                self.assertTrue(all(t=='Bearer test-token' for _,_,t in received))
                self.assertIn('program=feature%2Fa%20%7C%20%5Bx%5D',result[1][1])
                self.assertIn('\\|', publish.markdown(result))
            finally:
                server.shutdown();thread.join()

    def test_redirect_does_not_forward_token(self):
        calls=[]
        class Handler(BaseHTTPRequestHandler):
            def do_PUT(self):
                calls.append(self.path);self.send_response(307)
                self.send_header('Location','http://127.0.0.1:1/token-leak');self.end_headers()
            def log_message(self,*args): pass
        with tempfile.TemporaryDirectory() as d, HTTPServer(('127.0.0.1',0),Handler) as server:
            thread=Thread(target=server.serve_forever);thread.start()
            try:
                with self.assertRaisesRegex(ValueError,'HTTP 307'):
                    publish.publish(dict(schema=1,repository='a/b',programs=[]),LocalStore(d),f'http://127.0.0.1:{server.server_port}','secret','1')
                self.assertEqual(calls,['/runs/a/b/1'])
            finally:server.shutdown();thread.join()

    def test_reject_bad_address_and_names(self):
        for address in ('http://example.com','https://u:p@example.com','https://example.com/path','https://example.com/#x'):
            with self.assertRaises(ValueError):publish.origin(address)
        with self.assertRaises(ValueError):publish.identifiers({'repository':'../x'},'1')


class RenewalTests(unittest.TestCase):
    def test_bounded_retry_and_renewal_success(self):
        from unittest.mock import patch
        from urllib.error import HTTPError
        from io import BytesIO
        class Reply(BytesIO):
            status = 200
        for statuses, summary_status, expected_calls, failure in [
            ([503, 200], 200, 2, None),
            ([200], 200, 1, None),
            ([503, 503], 200, 2, 503),
            ([403], 200, 1, 403),
            ([200], 503, 1, 503),
        ]:
            with self.subTest(statuses=statuses, summary_status=summary_status), tempfile.TemporaryDirectory() as d:
                store = LocalStore(d); key = store.put(b'[]')
                summary = dict(schema=1, repository='a/b', profile=dict(dda_hz=1000), programs=[dict(program='a', status='measured', trace=key)])
                objects=[]; summaries=[]
                class Opener:
                    def open(self, req, timeout):
                        if req.method == 'POST': return Reply(b'{"present":[]}')
                        if '/o/sha256/' in req.full_url:
                            objects.append(req.data); code=statuses[len(objects)-1]
                        else:
                            summaries.append(req.data); code=summary_status
                        if code != 200: raise HTTPError(req.full_url, code, 'test', {}, BytesIO())
                        return Reply(b'{"stored":true,"existing":true,"renewed":true}')
                with patch.object(publish, 'build_opener', return_value=Opener()):
                    if failure:
                        with self.assertRaisesRegex(ValueError, f'HTTP {failure}'):
                            publish.publish(summary,store,'https://example.test','token','1')
                    else:
                        self.assertTrue(publish.publish(summary,store,'https://example.test','token','1'))
                self.assertEqual(len(objects),expected_calls)
                self.assertTrue(all(body==objects[0] for body in objects))
                self.assertEqual(len(summaries),int(not failure or summary_status==503))
