"""iqtest.py: is the -10 dB floor an RX IQ image (tone k <- conj tone -k)?"""
import sys, zlib, numpy as np
sys.path.insert(0, 'model')
import rxlib as R, ppdu as P, eht_sel as E
from pbgen import delimiter
US = R.US
hdr0 = bytes(np.load('vec/vec_fbufev_uc996.npz')['psdu_wo_fcs'])
def air_psdu(frame, L):
    m = bytearray(frame); m[1] |= 8; m = bytes(m)
    ps = delimiter(len(m) + 4) + m + zlib.crc32(m).to_bytes(4, 'little')
    while len(ps) < L: ps += bytes.fromhex('0000144e')
    return ps[:L]
def raw_syms(fn, nsym, min_snr=25):
    d, snaps = R.load(fn); out = []
    for si, t0, snr in P.good_ppdus(snaps, min_snr):
        x = snaps[si]; t_d = t0 + 44 * US + 256 + 2048
        if t_d + nsym * (256 + 4096) + 64 > len(x): continue
        out.append([R.eht_sym(x, t_d + n * (256 + 4096), 256, 4096) for n in range(nsym)])
    return np.array(out)                          # (P, nsym, 4096), index = tone + 2048

def mirror(k):   # FFT index of tone -k
    return (4096 - k) % 4096
def fit_eval(Y, X, tones, blk=16, image=True):
    """per PPDU, per block of tones: Y[k] = A X[k] (+ B conj X[-k]); A,B constant over the block and all symbols.
    Returns residual / signal power (dB) i.e. EVM after the best fit, and B/A magnitudes."""
    res = sig = 0; ratios = []
    for p in range(Y.shape[0]):
        for s in range(0, len(tones), blk):
            k = tones[s:s + blk]; km = mirror(k)
            y = Y[p][:, k].ravel()
            cols = [X[:, k].ravel()] + ([np.conj(X[:, km]).ravel()] if image else [])
            M = np.array(cols).T
            c, *_ = np.linalg.lstsq(M, y, rcond=None)
            r = y - M @ c; res += np.sum(np.abs(r) ** 2); sig += np.sum(np.abs(M[:, 0] * c[0]) ** 2)
            if image: ratios.append(abs(c[1] / c[0]))
    return 10 * np.log10(res / sig), (np.median(ratios) if ratios else None)

def run(name, fn, nsym, mcs, psdu):
    p = E.EHTParams(mcs=mcs, gi_us=0.8); b = E.band(p)
    e = E.encode(psdu, p); X = e['X']                       # (nsym, 4096) centred: index tone+2048
    Xf = np.fft.ifftshift(X, axes=-1)                        # FFT order to match R.eht_sym? check below
    Y = raw_syms(fn, nsym)
    Yc = np.fft.fftshift(Y, axes=-1) if False else Y
    tones = np.concatenate([b.data_tones, b.pilot_tones]) + 2048
    # check index convention: correlate Y with X in centred indexing
    agree = np.mean(np.sign(np.real(Y[0][0, tones] * np.conj(X[0, tones]) / np.abs(X[0, tones] + 1e-9))) > 0)
    mir = lambda k: 4096 - k                                  # centred: tone t at t+2048 -> -t at 2048-t = 4096-(t+2048)
    global mirror
    mirror = mir
    e0, _ = fit_eval(Y, X, np.sort(tones), image=False)
    e1, r = fit_eval(Y, X, np.sort(tones), image=True)
    print(f'{name}: {Y.shape[0]} PPDUs x {nsym} sym; fit EVM without image {e0:.1f} dB, with image term {e1:.1f} dB, median |B/A| {r:.3f} ({20*np.log10(r):.1f} dB)')
    return Y, X, tones

body = hdr0
run('fbufev_uc996 (MCS0)', 'vec/vec_fbufev_uc996.npz', 5, 0, air_psdu(hdr0, 1039))
pb = open('out/pb_mcs10_1.bin', 'rb').read()
run('pb_mcs10_1', 'vec/vec_pb_mcs10_1.npz', 1, 10, air_psdu(hdr0[:26] + pb, 3673))
# step 1: off-tone power vs mirrored mask (bar code capture; not mirror-symmetric)
def per_tone(fn):
    d, snaps = R.load(fn); Q = []
    pp = E.EHTParams(mcs=0); bb = E.band(pp); dt = bb.data_tones + 2048
    for si, t0, snr in P.good_ppdus(snaps, 25):
        x = snaps[si]; t_ltf = t0 + 44 * US; t_d = t_ltf + 256 + 2048
        if t_d + 4352 + 64 > len(x): continue
        Y2 = R.eht_sym(x, t_ltf, 256, 2048)
        G = np.zeros(4096); G[0::2] = np.abs(Y2) ** 2 * 2; G[1:-1:2] = 0.5 * (G[0:-2:2] + G[2::2])
        Q.append(np.abs(R.eht_sym(x, t_d, 256, 4096)[dt]) ** 2 / np.where(G[dt] > 0, G[dt], np.inf))
    return 10 * np.log10(np.maximum(np.median(Q, 0), 1e-6))
b = E.band(E.EHTParams(mcs=9)); k = b.data_tones; mi = {t: i for i, t in enumerate(k)}
for tag in ['pb_mcs9_1_sq'] + [f'col_{c:02d}' for c in (0, 4, 6, 9, 13, 25, 26)]:
    fn = f'vec/vec_{tag}.npz'
    mk = np.load('out/pb_mcs9_1_sq_mask.npy' if tag.startswith('pb') else f'out/{dict((l.split()[0], l.split()[1][:-4]) for l in open("out/col_seq_b.txt") if not l.startswith("#"))[str(int(tag[4:]))]}_mask.npy')
    db = per_tone(fn)
    mm = np.array([mk[mi[-t]] if -t in mi else False for t in k])
    off = ~mk
    a, c = db[off & mm], db[off & ~mm]
    print(f'{tag:13s}: off tones whose mirror is ON {np.median(a):6.1f} dB (n={len(a)}), mirror OFF {np.median(c) if len(c) else float("nan"):6.1f} dB (n={len(c)}), on {np.median(db[mk]):5.1f} dB')
