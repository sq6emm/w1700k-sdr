# SPDX-License-Identifier: MIT
"""What the unit's own web page takes from a browser (kernel/w1700k_sdr/webhttp.h, built for the
host as tests/web_check.c): a request's head, who is answered, the flat JSON of its commands and
WebSocket frames.
"""
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_web_dsp import CC, build

TOKEN = 'abcdefghijklmnopqrstuvwxyz012345'


@unittest.skipUnless(shutil.which(CC), 'no C compiler')
class WebHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.tool = build(cls.tmp.name)

    def run_tool(self, *args):
        return subprocess.run([str(self.tool), *map(str, args)], capture_output=True, text=True, check=True,
                              timeout=20).stdout

    def head(self, text, token=TOKEN):
        path = Path(self.tmp.name) / 'head'
        path.write_bytes(text.replace('\n', '\r\n').encode())
        out = self.run_tool('http', path, token)
        if out.strip() in ('bad', 'incomplete'):
            return out.strip()
        return dict(line.partition(' ')[::2] for line in out.splitlines())

    def test_a_request(self):
        got = self.head('POST /api/cmd?x=1 HTTP/1.1\nHost: 192.168.12.83\nContent-Length: 17\nconnection: close\n\n{"op":"status"}')
        self.assertEqual((got['method'], got['path'], got['query'], got['host']), ('POST', '/api/cmd', 'x=1', '192.168.12.83'))
        self.assertEqual((got['length'], got['keep']), ('17', '0'))
        self.assertEqual(self.head('GET / HTTP/1.1\nHost: unit\n'), 'incomplete', 'no blank line yet')

    def test_what_is_not_taken(self):
        self.assertEqual(self.head('GET http://elsewhere/ HTTP/1.1\nHost: unit\n\n'), 'bad')
        self.assertEqual(self.head('GET /\n\n'), 'bad')
        self.assertEqual(self.head('POST /api/cmd HTTP/1.1\nTransfer-Encoding: chunked\n\n'), 'bad')
        self.assertEqual(self.head('POST /api/cmd HTTP/1.1\nContent-Length: -1\n\n'), 'bad')
        self.assertEqual(self.head('GET / HTTP/1.1\nCookie: ' + 'x' * 600 + '\n\n'), 'bad', 'a field longer than its place')

    def test_only_the_token_is_answered(self):
        def authorized(extra):
            return self.head('GET /api/status HTTP/1.1\nHost: unit\n' + extra + '\n')['authorized']
        self.assertEqual(authorized(''), '0')
        self.assertEqual(authorized(f'Cookie: w1700k={TOKEN}\n'), '1')
        self.assertEqual(authorized(f'Cookie: theme=dark; w1700k={TOKEN}; other=1\n'), '1')
        self.assertEqual(authorized(f'Authorization: Bearer {TOKEN}\n'), '1')
        self.assertEqual(authorized(f'Cookie: w1700k={TOKEN[:-1]}\n'), '0', 'a prefix of it')
        self.assertEqual(authorized(f'Cookie: w1700k={TOKEN}x\n'), '0')
        self.assertEqual(authorized(f'Cookie: xw1700k={TOKEN}\n'), '0')
        self.assertEqual(authorized(f'Authorization: Basic {TOKEN}\n'), '0')
        got = self.head('GET /api/status HTTP/1.1\nHost: unit\nCookie: w1700k=\n\n', token='')
        self.assertEqual(got['authorized'], '0', 'a unit without a token answers nobody')

    def test_a_websocket_is_the_pages_own(self):
        def same(extra):
            return self.head('GET /ws HTTP/1.1\nHost: 192.168.12.83\nUpgrade: websocket\n' + extra + '\n')['same-origin']
        self.assertEqual(same('Origin: https://192.168.12.83\n'), '1')
        self.assertEqual(same('Origin: https://elsewhere.example\n'), '0', "another site's script in the same browser")
        self.assertEqual(same('Origin: http://192.168.12.83\n'), '0')
        self.assertEqual(same(''), '1', 'not a browser: it has the token or it has not')

    def test_flat_json(self):
        text = '{"op": "tune", "hz": 5250000000, "agc": true, "keep":false, "x": null, "in": {"hz": 1}, "name": "a\\"b\\\\c"}'
        self.assertEqual(self.run_tool('json', 'op', text), 's tune\n')
        self.assertEqual(self.run_tool('json', 'hz', text), 'n 5250000000\n', 'the top level, not what is nested')
        self.assertEqual(self.run_tool('json', 'agc', text), 't true\n')
        self.assertEqual(self.run_tool('json', 'keep', text), 'f false\n')
        self.assertEqual(self.run_tool('json', 'x', text), 'z null\n')
        self.assertEqual(self.run_tool('json', 'name', text), 's a"b\\c\n')
        self.assertEqual(self.run_tool('json', 'name', '{"name": "\\u0041"}'), 'bad\n', 'no command needs that escape')
        self.assertEqual(self.run_tool('json', 'missing', text), 'absent\n')
        self.assertEqual(self.run_tool('json', 'op', '["op", "tune"]'), 'bad\n')
        self.assertEqual(self.run_tool('json', 'op', '{"op": "tune"'), 's tune\n')

    def test_frames_out(self):
        self.assertEqual(self.run_tool('ws-head', 1, 5), '8105\n')
        self.assertEqual(self.run_tool('ws-head', 2, 300), '827e012c\n')
        self.assertEqual(self.run_tool('ws-head', 2, 70000), '827f0000000000011170\n')

    def frame(self, payload, opcode=1, fin=True, masked=True, tail=b''):
        mask = bytes([1, 2, 3, 4])
        first = (0x80 if fin else 0) | opcode
        if len(payload) < 126:
            head = bytes([first, (0x80 if masked else 0) | len(payload)])
        else:
            head = bytes([first, (0x80 if masked else 0) | 126]) + struct.pack('>H', len(payload))
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload)) if masked else payload
        return (head + (mask if masked else b'') + body + tail).hex()

    def test_frames_in(self):
        command = b'{"op":"status"}'
        self.assertEqual(self.run_tool('ws-frame', self.frame(command, tail=b'\x81')), f'21 1 {command.hex()}\n',
                         'its own bytes only: what follows is the next frame')
        long = bytes(range(200))
        self.assertEqual(self.run_tool('ws-frame', self.frame(long, opcode=2)), f'208 2 {long.hex()}\n')
        self.assertEqual(self.run_tool('ws-frame', self.frame(b'hello')[:-2]), 'more\n')
        self.assertEqual(self.run_tool('ws-frame', self.frame(b'hello', masked=False)), 'bad\n', 'a browser masks')
        self.assertEqual(self.run_tool('ws-frame', self.frame(b'hello', fin=False)), 'bad\n', 'no fragments')
        self.assertEqual(self.run_tool('ws-frame', self.frame(bytes(5000))), 'bad\n', 'larger than any command')
        self.assertEqual(self.run_tool('ws-frame', self.frame(b'', opcode=8)), '6 8 \n')


if __name__ == '__main__':
    unittest.main()
