"""fresh.py TAG MCS FRAMES.npz NAGG COPIES RUNS [host]: TRANSMITS A-MPDUs of fresh frames back to back (no retries), records band 1 meanwhile."""
import sys; ARGS = sys.argv[1:]
from ampdu import *
import numpy as np, iq, threading
tag, mcs, fn, na, cop, runs = ARGS[0], int(ARGS[1]), ARGS[2], *map(int, ARGS[3:6]); host = 'host' in ARGS
d = np.load(fn); o = np.concatenate([[0], np.cumsum(d['lens'])]); fr = [d['bytes'][a:b].tobytes() for a, b in zip(o, o[1:])]
for c_ in ({'op': 'stop'}, {'op': 'configure', 'band': 1, 'sample_rate': 320000000, 'lo_hz': 5760000000}, {'op': 'gain', 'agc': False, 'lna': 3, 'lpf': 5}, {'op': 'start'}): A.api.cmd(c_)
time.sleep(1.5)
keep = []; Ls = []; got_err = []
with Tx() as t:
    t.edca(); t.no_report(); t.no_fill(); t.limits(na); t.rate(0x3c0 | mcs); (t.put_host if host else t.put)(fr)
    for r in range(runs):
        t.queue(copies=cop, sn0=0, lead=29); got = []
        def rec():
            for _ in range(3):
                try: got.append(iq.grab(256)[2])
                except Exception as e: got_err.append(repr(e)[:60])
        c0 = t.rd(0x8328c084) & 0xffff; th = threading.Thread(target=rec); th.start(); time.sleep(0.004*r); t.w.run([rf.rmw32(ARB, 256, 0)]); th.join(); t.off(); v = [(t.rd(0x8328c084)-c0 & 0xffff, t.rd(0x8328a858) & 0x3fffff)]; Ls += [v[0][1]]
        for x in got:
            y = x-x.mean(); p = (abs(y[:len(y)//320*320])**2).reshape(-1, 320).mean(1)
            if (p > 20*np.percentile(p, 2)).sum() > 40 or p.mean() > 1e-3: keep.append(x.astype(np.complex64))
    print(tag, 'host' if host else 'CRAM', 'PSDU lengths', {l: Ls.count(l) for l in sorted(set(Ls))}, 'PPDUs in the last run', brief(v)[-1], 'kept', len(keep), 'grab errors', len(got_err), 'err', [hex(x) for x in t.err()], flush=True)
m = min(map(len, keep)) if keep else 0
np.savez(f'../dumps/amp_{tag}.npz', iq=np.array([k[:m] for k in keep]), lens=[len(f) for f in fr], bytes=d['bytes'], mcs=mcs)
