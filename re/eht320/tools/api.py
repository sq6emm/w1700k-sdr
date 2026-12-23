#!/usr/bin/env python3
"""Tiny client for the unit's web API: api.py '{"op": ...}' ..."""
import json, ssl, sys, urllib.request
from where import HOST, token
CTX = ssl._create_unverified_context()
def cmd(body, timeout=60):
    req = urllib.request.Request(f'https://{HOST}/api/cmd', data=json.dumps(body).encode(),
                                 headers={'Authorization': f'Bearer {token()}', 'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(req, context=CTX, timeout=timeout))
if __name__ == '__main__':
    for a in sys.argv[1:]:
        r = cmd(json.loads(a))
        r.pop('status', None) if '-q' not in sys.argv else None
        print(json.dumps(r)[:3000])
