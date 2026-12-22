"""streamcap.py SECONDS NPZ...: a one-PPDU test waveform (rx/mkstream.py MCS NSYM NAME 0 0) streamed for SECONDS, captured on band 1 near the end:
dumps/amp_<npz name>.npz for rx/steval.py. TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from timeline import *; import iq, gapcap
def go():
    gapcap.recv(320000000); secs = float(_A[0])
    while _A[1:]:
        d = np.load(_A[1]); o = np.r_[0, np.cumsum(d['lens'])]; fr = [d['bytes'][a:b].tobytes() for a, b in zip(o, o[1:])]; ns = int(d['ns'])
        with Stream() as t:
            t.memory(fr); t.start(len(fr), len(fr), len(fr[0]), len(fr[-1]), secs+20, ns*13.6+60+2.05*len(fr)); alive(t); t0 = time.time()
            while time.time()-t0 < secs: time.sleep(.2)
            K = [np.asarray(iq.grab(256)[2]).astype(np.complex64) for _ in range(12)]; s = t.status(); e = t.err(); t.stop()
        np.savez(f'../dumps/amp_{os.path.basename(_A[1])}', iq=np.array(K), lens=[len(f) for f in fr], bytes=np.frombuffer(b''.join(fr), np.uint8), mcs=13); print(_A[1].split('/')[-1], s, [hex(x) for x in e], 'TXV length', t.w is not None, flush=True); _A.pop(1)
persist(go)
