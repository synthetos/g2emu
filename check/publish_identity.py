# SPDX-License-Identifier: GPL-2.0-only
"""Short-lived publishing credentials, shared by bounded upload workers."""
import json
import os
from threading import Lock
from time import monotonic
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def valid_token(value):
    if not isinstance(value,str) or not value or len(value)>16384 or any(c.isspace() for c in value):
        raise ValueError('invalid identity token')
    return value

class Identity:
    def __init__(self, token=None, audience=None):
        self.observer=None;self.lock=Lock(); self.token=None; self.fetched=0
        self.audience=audience
        self.url=os.environ.get('ACTIONS_ID_TOKEN_REQUEST_URL') if audience else None
        self.request_token=os.environ.get('ACTIONS_ID_TOKEN_REQUEST_TOKEN') if audience else None
        if audience:
            if audience!='g2view': raise ValueError('identity audience must be g2view')
            if not self.url or not self.request_token: raise ValueError('identity request capability is absent')
            u=urlsplit(self.url)
            if u.username or u.password or u.fragment or (u.scheme!='https' and not (u.scheme=='http' and u.hostname in ('127.0.0.1','localhost','::1'))):
                raise ValueError('invalid identity request address')
            valid_token(self.request_token)
        else: self.token=valid_token(token)

    def get(self, rejected=None):
        with self.lock:
            if not self.audience: return self.token
            if self.token is not None and monotonic()-self.fetched<180 and (rejected is None or rejected!=self.token):
                return self.token
            request=Request(self.url+('&' if '?' in self.url else '?')+urlencode({'audience':self.audience}),headers={'Authorization':'Bearer '+self.request_token,'User-Agent':'g2emu-publish/1'})
            started=monotonic();status=None
            try:
                with build_opener(NoRedirect()).open(request,timeout=30) as response:
                    status=response.status
                    raw=response.read(65537)
                    if len(raw)>65536: raise ValueError('identity response too large')
                    value=valid_token(json.loads(raw)['value'])
            except HTTPError as error:
                status=error.code;error.close()
                raise ValueError('identity request failed') from None
            except (URLError,ValueError,KeyError,TypeError):
                raise ValueError('identity request failed') from None
            finally:
                if self.observer:self.observer('identity',0,status,monotonic()-started)
            self.token=value;self.fetched=monotonic()
            return value
