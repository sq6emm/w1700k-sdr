"""iqenc.py IN.cs16 OUT.npz [NSYM] [RETRY]: a 320 MS/s complex int16 file -> A-MPDUs (MCS13) for tools/txiq.py.
NSYM symbols (13.6 us, 4352 samples each; at most 392) a transmission; every transmission's sequence numbers are 1, 2, .. Every symbol's first 256 samples are replaced by the copy of its last 256."""
import sys, numpy as np
sys.path.insert(0, 'model')
import eht_tx_fixed as E, eht_stream as S
a = np.fromfile(sys.argv[1], '<i2').astype(np.float32).reshape(-1, 2); x = a[:, 0]+1j*a[:, 1]; ns = int(sys.argv[3]) if len(sys.argv) > 3 else 380; retry = int(sys.argv[4]) if len(sys.argv) > 4 else 0
hdr = bytes(np.load('vec/vec_fbufev_uc996.npz')['psdu_wo_fcs'][:26]); p = E.EHTParams(mcs=13, gi_us=.8); n = ns*4352; x = np.concatenate([x, np.zeros(-len(x) % n)]); c = len(x)//n; X = [S.tones(x[i*n:(i+1)*n], ns, p) for i in range(c)]
m = np.quantile(np.concatenate([np.maximum(abs(z.real), abs(z.imag)).ravel() for z in X]), .995); out = []; sn = 1
for z in X:
    r = S.shape(z/m*63, p, hdr, retry=retry, sn0=sn); out.append(r['frames']); print(f'transmission {len(out)} of {c}: {len(r["frames"])} frames, error on the data tones {r["nmse_db"]:.1f} dB', flush=True)
assert len(out)*len(out[0]) <= 4096, 'more frames than the unit holds (4096 slots of 4 KiB)'
f = [y for z in out for y in z]; np.savez(sys.argv[2], lens=[len(y) for y in f], bytes=np.frombuffer(b''.join(f), np.uint8), per=len(out[0]), count=c, ns=ns)
