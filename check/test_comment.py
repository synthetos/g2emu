# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread
import unittest
from comment import body, update, MARKER


class CommentTests(unittest.TestCase):
    def test_twelve_images_and_plain_links(self):
        entry=dict(segments=1,end_tick=200000,final_steps=[1])
        value=dict(repository='a/b',profile=dict(dda_hz=100000),programs=[dict(
            program=f'feature/p{i}',status='changed',before=entry,after=entry,image='a'*64,
            first_difference=dict(record=2,tick=100000)) for i in range(14)])
        text=body(value,'https://example.test','42')
        self.assertTrue(text.startswith(MARKER+'\n'))
        self.assertIn('were not re-run by the base repository',body(value,'https://example.test','42',True))
        self.assertEqual(text.count('[!['),12)
        self.assertIn('[feature/p13](https://example.test/',text)
        self.assertNotIn('[![',body(value,'','42'))

    def test_local_create_then_update_ignores_spoofed_marker(self):
        rows=[dict(id=1,user=dict(login='human'),body=MARKER+'\nspoof')];calls=[]
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200);self.end_headers();self.wfile.write(json.dumps(rows).encode())
            def write(self):
                value=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                calls.append((self.command,self.path,value,self.headers.get('Authorization')))
                if self.command=='POST':rows.append(dict(id=2,user=dict(login='github-actions[bot]'),**value))
                else:rows[-1].update(value)
                self.send_response(200);self.end_headers();self.wfile.write(b'{}')
            do_POST=write;do_PATCH=write
            def log_message(self,*args):pass
        with HTTPServer(('127.0.0.1',0),Handler) as server:
            thread=Thread(target=server.serve_forever);thread.start()
            try:
                api=f'http://127.0.0.1:{server.server_port}'
                update(MARKER+'\none','a/b',4,'local-token',api)
                update(MARKER+'\ntwo','a/b',4,'local-token',api)
                self.assertEqual([(r[0],r[1]) for r in calls],[('POST','/repos/a/b/issues/4/comments'),('PATCH','/repos/a/b/issues/comments/2')])
                self.assertTrue(all(r[3]=='Bearer local-token' for r in calls))
            finally:server.shutdown();thread.join()
