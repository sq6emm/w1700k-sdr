"""ampcap.py TAG MCS NGRAB FRAMES.npz|N,LEN [DW3hex]: TRANSMITS an A-MPDU over and over (no ACK ever comes: unlimited retries), records band 1.
Saves ../dumps/amp_TAG.npz: the grabs that hold a burst (iq, one row each), the frames as written, TXV lengths."""
import sys; ARGS = sys.argv[1:]
from ampdu import *
import numpy as np, iq
tag, mcs, ng = ARGS[0], int(ARGS[1]), int(ARGS[2])
if ARGS[3].endswith('.npz'):
    d = np.load(ARGS[3]); o = np.concatenate([[0], np.cumsum(d['lens'])]); fr = [d['bytes'][a:b].tobytes() for a, b in zip(o, o[1:])]
else:
    n, l = map(int, ARGS[3].split(',')); fr = [A.X.frame_bytes(n=l, seq=k) for k in range(n)]
dw3 = int(ARGS[4], 16) if len(ARGS) > 4 else 0xc000f800
A.api.cmd({'op': 'configure', 'band': 1, 'sample_rate': 320000000, 'lo_hz': 5760000000}); A.api.cmd({'op': 'gain', 'agc': False, 'lna': int(os.environ.get('LNA', 3)), 'lpf': 5}); A.api.cmd({'op': 'start'}); time.sleep(1.5)
with Tx() as t:
    t.edca(); t.no_report(); t.stock(); [t.wr([(int(a, 16), int(v, 16))]) for a, v in (kv.split('=') for kv in filter(None, os.environ.get('POKE', '').split(',')))]; print('CTCR0', [hex(v) for v in t.no_fill()]); t.limits(); t.rate(0x3c0 | mcs); (t.put_host if os.environ.get('HOST') else t.put)(fr); t.queue(dw3); r = t.go(steps=30, us=300); SP = [30*300/max(1, r[-1][0])]; print('first ones (PPDUs, PSDU length)', brief(r), flush=True)
    keep = []; L = []
    try:
        for i in range(ng):
            x = iq.grab(256)[2]; L.append(t.w.run([rf.r32(0x8328c084), rf.r32(0x8328a858)])); y = x-x.mean(); p = (abs(y[:len(y)//320*320])**2).reshape(-1, 320).mean(1)
            if (p > 20*np.percentile(p, 5)).sum() > 40 or p.max() > 1e-3: keep.append(x.astype(np.complex64))
    finally: t.off()
    print('lengths while grabbing', sorted({v[1] & 0x3fffff for v in L}), 'burst spacing us', [round(float(q)) for q in SP], 'PPDUs', (L[-1][0]-L[0][0]) & 0xffff, 'over', ng, 'grabs; kept', len(keep), 'err', [hex(x) for x in t.err()])
    m = min(map(len, keep)) if keep else 0
    np.savez(f'../dumps/amp_{tag}.npz', iq=np.array([k[:m] for k in keep]), lens=[len(f) for f in fr], bytes=np.frombuffer(b''.join(fr), np.uint8), mcs=mcs)
