"""rxlib.py: EHT-320 receiver pieces for the vec_*.npz captures (320 MS/s, centre = TX centre).

Timing convention: t0 = first sample of L-STF.  Pre-EHT symbols use a 1024-point FFT (312.5 kHz),
EHT-STF/LTF/data a 4096-point FFT (78.125 kHz).  Index conventions: tone k (centred), FFT bin k % N.
"""
import numpy as np

FS = 320e6
SNAP = 524288
US = 320                    # samples per microsecond

LLTF52 = np.array([1, 1, -1, -1, 1, 1, -1, 1, -1, 1, 1, 1, 1, 1, 1, -1, -1, 1, 1, -1, 1, -1, 1, 1, 1, 1, 0,
                   1, -1, -1, 1, 1, -1, 1, -1, 1, -1, -1, -1, -1, -1, 1, 1, -1, -1, 1, -1, 1, -1, 1, 1, 1, 1])
GAMMA320 = np.array([1, -1, -1, -1, 1, -1, -1, -1, -1, 1, 1, 1, -1, 1, 1, 1])


def load(fn):
    d = np.load(fn)
    iq = d['iq']
    return d, [iq[i * SNAP:(i + 1) * SNAP] for i in range(len(iq) // SNAP)]


def lltf_grid(gamma=True):
    """L-LTF values on the 1024-tone grid (index k+512), with the 320 MHz per-20 gamma."""
    X = np.zeros(1024, complex)
    for i in range(16):
        c = -480 + 64 * i
        X[c - 26 + 512:c + 27 + 512] = LLTF52 * (GAMMA320[i] if gamma else 1)
    return X


def lsub_tones():
    """1024-grid tone indices (centred) that carry L-LTF, and their subchannel."""
    t, s = [], []
    for i in range(16):
        c = -480 + 64 * i
        for k in range(-26, 27):
            if k:
                t.append(c + k); s.append(i)
    return np.array(t), np.array(s)


def fft_c(x, n):
    """FFT of n samples, centred (index k + n/2)."""
    return np.fft.fftshift(np.fft.fft(x[:n]))


def bursts(x, thr=0.006, minlen_us=30):
    w = US
    pm = (np.abs(x[:len(x) // w * w]) ** 2).reshape(-1, w).mean(1)
    on = pm > thr
    out, st = [], None
    for i, v in enumerate(on):
        if v and st is None:
            st = i
        if not v and st is not None:
            if i - st >= minlen_us:
                out.append((st, i))
            st = None
    if st is not None and len(on) - st >= minlen_us:
        out.append((st, len(on)))
    return out


_LREF = None


def lltf_ref():
    global _LREF
    if _LREF is None:
        _LREF = np.fft.ifft(np.fft.ifftshift(lltf_grid()))
    return _LREF


def refine_start(x, coarse, search=6 * US):
    """t0 from the L-LTF: matched filter one 3.2 us L-LTF period around coarse + 8 us + 1.6 us."""
    ref = lltf_ref()
    a = max(0, coarse - search + 8 * US + 512 - 1024)
    seg = x[a:a + 2 * search + 3 * 1024]
    if len(seg) < 3 * 1024:
        return None, 0
    c = np.abs(np.correlate(seg, ref, 'valid'))
    # two peaks 1024 apart; take the pair with the largest sum
    s = c[:-1024] + c[1024:]
    i = int(np.argmax(s))
    t0 = a + i - 8 * US - 512
    return t0, float(s[i] / (np.linalg.norm(ref) * np.sqrt(np.mean(np.abs(seg) ** 2) * 1024) + 1e-30))


def find_ppdus(snaps, thr=0.006, min_us=50, max_us=1700, snap_ids=None):
    """[(snap, t0, burst_len_us, score)]"""
    out = []
    for si, x in enumerate(snaps):
        if snap_ids is not None and si not in snap_ids:
            continue
        for a, b in bursts(x, thr):
            if a == 0 or b * US >= len(x) - 1:
                continue                     # cut by the snapshot boundary
            if not (min_us <= b - a <= max_us):
                continue
            t0, sc = refine_start(x, a * US)
            if t0 is None or t0 < 0:
                continue
            out.append((si, t0, b - a, sc))
    return out


def lchan(x, t0, back=8):
    """Channel on the 312.5 kHz grid from the two L-LTF periods (gamma removed). Returns H(1024),
    mask of measured tones, and the noise estimate from the difference of the two periods."""
    s = t0 + 8 * US + 512 - back
    Y1, Y2 = fft_c(x[s:], 1024), fft_c(x[s + 1024:], 1024)
    L = lltf_grid()
    m = L != 0
    H = np.zeros(1024, complex)
    H[m] = (Y1[m] + Y2[m]) / 2 / L[m]
    nv = np.mean(np.abs(Y1[m] - Y2[m]) ** 2) / 2
    return H, m, nv


def pre_sym(x, t0, idx, back=8):
    """Pre-EHT 4 us symbol number idx (0 = L-SIG, 1 = RL-SIG, 2,3 = U-SIG, 4.. = EHT-SIG), 1024 FFT."""
    s = t0 + 16 * US + idx * 4 * US + 256 - back
    return fft_c(x[s:], 1024)


def eht_sym(x, start, gi, n=4096, back=8):
    """EHT symbol with FFT size n (4096 = 12.8 us; 2048 = 2x LTF 6.4 us) starting at `start`."""
    s = start + gi - back
    return fft_c(x[s:], n)


def interp_h(H, m, nfft_out=4096):
    """Interpolate a 1024-grid channel (measured where m) onto a finer grid (centred).  Tones of the
    fine grid: k_fine = 4 * k_coarse."""
    kc = np.arange(-512, 512)[m]
    kf = np.arange(-nfft_out // 2, nfft_out // 2) / (nfft_out / 1024)
    re = np.interp(kf, kc, H[m].real)
    im = np.interp(kf, kc, H[m].imag)
    return re + 1j * im
