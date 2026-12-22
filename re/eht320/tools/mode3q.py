"""mode3q.py: normal-mode control of mode3p.py, and which PHY words change mode 3's content. TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
import mode3p as M; from mode3p import *
def cmpf(a, b):
    """as cmp, with a fractional delay fitted on the spectrum"""
    N = 32768; best = -1
    for l in range(-3, 4):
        u, v = np.fft.fft(a[400:400+N]), np.fft.fft(b[400+l:400+l+N]); c = u.conj()*v; f = np.fft.fftfreq(N); w = c/abs(c)**.5
        for fr in np.linspace(-.5, .5, 21): best = max(best, abs(np.sum(c*np.exp(2j*np.pi*f*fr)))/np.sqrt((abs(u)**2).sum()*(abs(v)**2).sum()))
    return round(float(best), 3)
def go():
    gapcap.recv(320000000); a, _ = run(1, 1, 0); b, _ = run(2, 1, 0); print('normal: A with B', cmpf(a[0], b[0]), flush=True)
    d = np.load('../dumps/mode3p.npz'); print('mode 3: A with B', cmpf(d['a'][0], d['b'][0]), 'A with A', cmpf(d['a'][0], d['a2'][0]))
def tail():
    with Stream() as t:
        rng = np.random.default_rng(1); L, F = lens_for(NS); per = len(F); t.memory([A.X.frame_bytes(n=26, seq=29+k)+rng.bytes(F[k]-26) for k in range(per)]); t.start(per, per, F[0], F[-1], 600, NS*13.6+60+2.05*per); alive(t); t.wr([(TR, t.rd(TR) ^ 1 << 28), (R12, 0x30)]); time.sleep(.1); ref = d_ = None
        def one():
            for _ in range(30):
                z = after_gap(np.asarray(iq.grab(256)[2]))
                if z is not None and len(z) > 320*150: return z
        ref = one(); print('same', cmpf(ref, one()), flush=True)
        for nm, a, v in (('scrambler seed 2a', 0x8328b010, 0x12a000), ('seed not forced', 0x8328b010, 0x5d000), ('TXFD_4 RAND_INIT', 0x8328b004, 1 << 31), ('TXFD_4 RANDSEED', 0x8328b004, 0x05500000), ('TXFD_11', 0x8328b020, 0xffffffff), ('TXFD_5 len', 0x8328b008, 0x1000), ('TXFD_7 b10', 0x8328b010, 0x15d400)):
            o = t.rd(a); t.wr([(a, v)]); time.sleep(.05); z = one(); print(nm, hex(o), hex(t.rd(a)), cmpf(ref, z) if z is not None else None, flush=True); t.wr([(a, o)])
        t.wr([(R12, 0x31)]); t.wr([(R12, 0)]); t.stop()
persist(go); persist(tail)
