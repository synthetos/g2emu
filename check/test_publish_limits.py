# SPDX-License-Identifier: GPL-2.0-only
# Copyright (c) 2026 Riley Porter
import base64
import gzip
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import publish
from preview import render
from store import LocalStore, canonical, digest


class PublishLimitTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=LocalStore(Path(self.temp.name));self.leaf=self.store.put(b'[]\n')
        self.image=self.store.put(render([dict(hz=100000,end=100,runs=['after'])],'one',[0,100]))
        self.value=dict(schema=1,repository='a/b',profile=dict(dda_hz=100000),programs=[dict(program='one',status='added',pack=self.leaf,image=self.image)])

    def refuse(self, text):
        with patch('publish.build_opener') as build:
            with self.assertRaisesRegex(ValueError,text):
                publish.publish(self.value,self.store,'https://example.test','local-test','1',workers=1)
            build.return_value.open.assert_not_called()

    def test_late_oversize_object_leaves_no_earlier_upload(self):
        # A real incompressible object beyond the deployed 8 MiB wire limit.
        raw=canonical(base64.b64encode(random.Random(0).randbytes(9*1024*1024)).decode())
        large=self.store.put(raw)
        index=self.store.put(canonical(dict(kind='viewpack-index',schema=1,overview=[dict(sha256=self.leaf),dict(sha256=large)],detail=[],lanes=[])))
        self.value['programs'][0]['pack']=index
        self.refuse('8 MiB compressed')

    def test_expanded_picture_limit_before_any_write(self):
        self.value['programs'][0]['image']=self.store.put(b'<svg>'+b' '*(512*1024)+b'</svg>')
        self.refuse('512 KiB expanded')

    def test_compressed_picture_limit_before_any_write(self):
        # The SVG allowlist's 60 kB cap is already stricter than the deployed
        # expanded cap; lower the wire budget to exercise its independent guard.
        size=len(gzip.compress(self.store.get(self.image),compresslevel=9,mtime=0))
        with patch('publish.MAX_IMAGE_BYTES',size-1):self.refuse('128 KiB compressed')

    def test_summary_limit_before_any_write(self):
        self.value['extra']='x'*(256*1024)
        self.refuse('256 KiB')

    def test_upload_uses_preflight_bytes_even_if_input_store_changes(self):
        requests=[];response=MagicMock();response.status=201;response.__enter__.return_value=response;response.read.return_value=b''
        def opened(request,**kwargs):
            if request.get_method() == 'POST':
                presence=MagicMock();presence.status=200;presence.__enter__.return_value=presence
                presence.__enter__.return_value.read.return_value=b'{"present":[]}'
                return presence
            requests.append(request)
            # Change the next object after publication has begun. It must use
            # the exact staged/validated bytes, not a fresh read of this file.
            self.store.path(self.image).write_bytes(gzip.compress(b'corrupt'))
            return response
        original=self.store.get(self.image)
        with patch('publish.build_opener') as build:
            build.return_value.open.side_effect=opened
            publish.publish(self.value,self.store,'https://example.test','local-test','1',workers=1)
        self.assertEqual(len(requests),3)
        image_request=next(r for r in requests if r.full_url.endswith('/'+self.image))
        self.assertEqual(gzip.decompress(image_request.data),original)
        self.assertEqual(digest(gzip.decompress(image_request.data)),self.image)
