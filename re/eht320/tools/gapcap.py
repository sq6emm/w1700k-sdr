"""gapcap.py NSYM[:PACE[:KEEP]]...: the endless stream seen by band 1's receiver at 40 MS/s: how long the transmitter is on and off. TRANSMITS (dummy loads).
Env POKE=addr=val,...: registers written before the transmitter opens."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from timeline import *; MYA = _A
import iq
def recv(rate=40000000):
    A.api.cmd({'op': 'configure', 'band': 1, 'sample_rate': rate, 'lo_hz': 5760000000}); A.api.cmd({'op': 'gain', 'agc': False, 'lna': 3, 'lpf': 5}); A.api.cmd({'op': 'start'}); time.sleep(1)
def onoff(x, fs, us=4):
    n = int(fs*us/1e6); y = x-x.mean(); p = 10*np.log10((abs(y[:len(y)//n*n])**2).reshape(-1, n).mean(1)+1e-20); hi, lo = np.percentile(p, 90), np.percentile(p, 1); th = (hi+lo)/2; b = p > th
    e = np.flatnonzero(np.diff(b.astype(int)))+1; seg = np.diff(np.concatenate([[0], e, [len(b)]]))*us; return hi-lo, [(('on' if b[int(k)] else 'off'), int(s)) for k, s in zip(np.concatenate([[0], e]), seg)]
if __name__ == '__main__':
    recv()
    for a in MYA:
        ns, pace, keep = (list(map(int, a.split(':')))+[0, 200])[:3] if a.count(':') < 2 else map(int, a.split(':'))
        with Stream() as t:
            setup(t, ns, keep=keep, pace=pace); time.sleep(.3)
            for _ in range(2):
                r = iq.grab(256); x = np.asarray(r[2]); d, s = onoff(x, 40e6); print(f'{ns} symbols {ns*13.6:.0f} us: {len(x)/40:.0f} us captured, contrast {d:.0f} dB:', [q for q in s if q[1] > 8 or q[0] == 'off'][:24], flush=True)
            print(t.status(), [hex(v) for v in t.err()]); t.stop()
