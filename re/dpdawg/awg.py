"""TRANSMITS (band 0 chain 1, into the load): context for DPD-table waveform experiments."""
from lutawg1 import *
class Awg:
    def __init__(s, tone=0x82040100, gain=None, extra=()):
        s.tone, s.gain, s.extra = tone, gain, list(extra)
    def __enter__(s):
        s.pg = txclient.Page(); time.sleep(0.3); key(s.pg)
        s.feed()
        try:
            s.cmw = Wm(Unit(c.load().unit)); s.w = s.cmw.__enter__(); s.w.unlock_tx()
            s.seq = base + [('m', ch(0xaf00), M, 0), ('m', ch(0xaf04), M, 1 << 29), ('m', ch(0xaf08), M, 1 << 25)] + [('m', ch(0xa000 + 4*i), M, 0) for i in range(32)]
            if s.gain is not None: s.seq += [('m', bn(0xfd34), M, 0x80008000 | s.gain << 16)]
            s.seq += s.extra
            s.saved = cw.apply(s.w, s.seq); s.set_tone(s.tone)
        except BaseException: s.__exit__(); raise
        return s
    def feed(s):
        import threading
        s.run = True
        def f():
            t0 = time.monotonic(); n = 0
            while s.run and s.pg.alive:
                if n/16000 < time.monotonic()-t0+0.15: s.pg.send(b'\x01\x00' + bytes(640), op=2); n += 320
                else: time.sleep(0.005)
        threading.Thread(target=f, daemon=True).start()
    def set_tone(s, t): s.w.run([rf.w32(bn(0xfc00), t), rf.w32(bn(0xfc0c), 0x3421), rf.w32(bn(0xfc0c), 0x3420), rf.w32(bn(0xfc00), t | 1 << 30)])
    def lut(s, v): s.w.run([rf.w32(ch(0xa000 + 4*i), int(x) & 0x07ff01ff) for i, x in enumerate(v)])
    def reg(s, a, v=None): return s.w.run([rf.r32(a)] if v is None else [rf.w32(a, v)])[0]
    def cap(s, slices=64): time.sleep(0.12); return iq.grab(slices)[2]
    def __exit__(s, *a):
        try:
            if hasattr(s, 'saved'): cw.restore(s.w, s.seq, s.saved)
            if hasattr(s, 'w'): s.cmw.__exit__(None, None, None)
        finally:
            s.run = False; print('unkey', s.pg.call(op='tx', on=False).get('ok'))
def lines(x, tag, n=8, N=8192):
    k = len(x)//N; X = np.fft.fftshift(np.fft.fft(x[:k*N].reshape(k, N)*np.hanning(N), axis=1), axes=1); P = 10*np.log10((abs(X)**2).mean(0)+1e-12)
    f = (np.arange(N)-N/2)*320/N; q = P.copy(); o = []
    for _ in range(n): j = int(np.argmax(q)); o.append(f'{f[j]:.2f}:{P[j]:.0f}'); q[max(0, j-6):j+7] = -200
    print(f'{tag:26s} rms {np.sqrt((abs(x)**2).mean()):.4f} max {abs(x).max():.3f} floor {np.median(P):.0f} ', ' '.join(o), flush=True)
