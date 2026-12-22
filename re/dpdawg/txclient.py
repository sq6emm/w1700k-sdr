"""TRANSMITS. A page-like client: key through the web server, stream audio or I/Q as the browser
would, capture the receiver's IQ meanwhile.  txclient.py MODE [secs] [key=value ...]
audio=tone:F | two:F1,F2 | silence | none ; any other key=value goes into the tx request."""
import base64, json, os, socket, ssl, struct, sys, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '../eht320/tools'))
import numpy as np, iq
TOKEN = open(os.environ['W1700K_TOKEN_FILE']).read().strip()     # made by `w1700k-web --token`
HOST = os.environ['W1700K_HOST']
class Page:
    def __init__(self):
        ctx = ssl._create_unverified_context()
        self.s = ctx.wrap_socket(socket.create_connection((HOST, 443), timeout=10), server_hostname=HOST)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f'GET /ws HTTP/1.1\r\nHost: {HOST}\r\nOrigin: https://{HOST}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                        f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nAuthorization: Bearer {TOKEN}\r\n\r\n').encode())
        r = b''
        while b'\r\n\r\n' not in r: r += self.s.recv(1)
        assert b' 101 ' in r.split(b'\r\n')[0], r
        self.lock = threading.Lock(); self.texts = []; self.alive = True
        threading.Thread(target=self.reader, daemon=True).start()
    def _x(self, n):
        b = b''
        while len(b) < n:
            c = self.s.recv(n - len(b))
            if not c: raise EOFError
            b += c
        return b
    def reader(self):
        try:
            while self.alive:
                h = self._x(2); op, ln = h[0] & 15, h[1] & 127
                if ln == 126: ln = struct.unpack('>H', self._x(2))[0]
                elif ln == 127: ln = struct.unpack('>Q', self._x(8))[0]
                d = self._x(ln)
                if op == 1: self.texts.append(json.loads(d))
        except Exception as e:
            self.alive = False
    def send(self, data, op=1):
        if isinstance(data, str): data = data.encode()
        mask = os.urandom(4); n = len(data)
        hdr = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack('>H', n))
        m = np.frombuffer(mask * (n // 4 + 1), np.uint8)[:n]
        with self.lock: self.s.sendall(hdr + mask + (np.frombuffer(data, np.uint8) ^ m).tobytes())
    def cmd(self, **kw): self.send(json.dumps(kw))
    def call(self, timeout=15, **kw):
        self.n = getattr(self, 'n', 100) + 1; kw['id'] = self.n; self.send(json.dumps(kw)); t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            for t in self.texts:
                if t.get('id') == self.n: return t
            time.sleep(0.02)
        return None
    def replies(self, op):
        return [t for t in self.texts if t.get('op') == op or t.get('request', {}).get('op') == op]
    def last_stats(self):
        st = [t for t in self.texts if 'tx' in t]
        return st[-1]['tx'] if st else None
def audio_gen(spec, rate=16000):
    t = 0
    def nxt(n):
        nonlocal t
        k = np.arange(t, t + n) / rate; t += n
        if spec.startswith('tone:'): x = 0.7 * np.sin(2 * np.pi * float(spec[5:]) * k)
        elif spec.startswith('two:'):
            a, b = (float(v) for v in spec[4:].split(',')); x = 0.35 * (np.sin(2 * np.pi * a * k) + np.sin(2 * np.pi * b * k))
        else: x = np.zeros(n)
        return (x * 32767).astype('<i2')
    return nxt
if __name__ == '__main__':
    mode = sys.argv[1]; secs = float(sys.argv[2]) if len(sys.argv) > 2 else 5
    kv = dict(a.split('=', 1) for a in sys.argv[3:])
    audio = kv.pop('audio', 'tone:1000'); grab_at = float(kv.pop('grab_at', secs - 1.5))
    req = {'op': 'tx', 'on': True, 'mode': mode}
    for k, v in kv.items():
        try: req[k] = float(v)
        except ValueError: req[k] = v
    pg = Page(); time.sleep(0.3)
    gen = audio_gen(audio)
    pg.cmd(**req)
    t0 = time.monotonic(); sent = 0; cap = None
    try:
        while time.monotonic() - t0 < secs:
            due = int((time.monotonic() - t0) * 16000) + 1600   # keep 100 ms ahead
            while sent < due and audio != 'none':
                x = gen(320); pg.send(b'\x01\x00' + x.tobytes(), op=2); sent += 320
            if cap is None and time.monotonic() - t0 > grab_at:
                cap = iq.grab(128)
            time.sleep(0.01)
        print('stats', json.dumps(pg.last_stats()))
    finally:
        pg.cmd(op='tx', on=False); time.sleep(0.5)
        errs = [t for t in pg.texts if t.get('ok') is False]
        if errs: print('errors', errs[:3])
        print('after', json.dumps(pg.last_stats()))
    if cap:
        c, r, x = cap; p = iq.psd(x, 65536); nb = len(p); f = (np.arange(nb) - nb / 2) * r / nb
        np.save(os.environ.get('OUT', 'last_tx.npy'), np.c_[f, p])
        sel = abs(f) < 30000; idx = np.argsort(p[sel])[::-1]; ff, pp = f[sel], p[sel]
        floor = np.median(p[(abs(f) > 50000) & (abs(f) < 500000)])
        shown = []
        for j in idx:
            if all(abs(ff[j] - s) > 400 for s, _ in shown): shown.append((ff[j], pp[j]))
            if len(shown) >= 8: break
        print(f'floor {floor:.1f}; strongest within 30 kHz:', ', '.join(f'{a:+.0f} Hz {b:.1f}' for a, b in sorted(shown)))
