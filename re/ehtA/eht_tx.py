"""
eht_tx.py -- numpy model of the IEEE 802.11be (EHT) MU PPDU DATA-field transmit chain
for ONE user, 320 MHz, 1 SS, one 4x996-tone RU, LDPC, no STBC / beamforming.

  PSDU bits -> +SERVICE(16, zero) -> pre-FEC pad -> scrambler (x^7+x^4+1, 7-bit seed)
  -> LDPC (802.11n QC matrices, shortening/puncturing/repetition per 802.11-2020 19.3.11.7 / 11ac/ax/be)
  -> stream parser (1 SS: identity) -> segment parser (4 x 80 MHz) -> 4096-QAM Gray mapper
  -> LDPC tone mapper (D_TM=20 per 980 data tones) -> pilots -> 4096-pt IFFT -> GI

Everything marked  # UNCERTAIN  is from memory / not verifiable here; see report.md.
LDPC base matrices: https://github.com/YairMZ/LDPC (ldpc/code_specs/ieee802.11/*.qc), files in ./qc
"""
import os
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
NFFT = 4096
FS = 320e6
SC_SPACING = 78125.0
NBPSCS = 12            # 4096-QAM
R_NUM, R_DEN = 5, 6    # MCS13
N_SEG = 4
SEG_CENTERS = (-1536, -512, 512, 1536)
PILOT_OFFS = (24, 92, 158, 226, 266, 334, 400, 468)
D_TM = 20              # UNCERTAIN: LDPC tone-mapping distance for 996-tone RU (11ax: 20)
N_SD_SEG = 980
N_SD = N_SEG * N_SD_SEG          # 3920
N_CBPS = N_SD * NBPSCS           # 47040
N_DBPS = N_CBPS * R_NUM // R_DEN  # 39200

# ----------------------------------------------------------------------------- scrambler
def _ks127(seed):
    """one period (127) of the scrambler output; x1..x7 = bits 0..6 of seed. out = x7 ^ x4."""
    s = [(seed >> i) & 1 for i in range(7)]
    out = []
    for _ in range(127):
        f = s[6] ^ s[3]
        out.append(f)
        s = [f] + s[:6]
    return np.array(out, np.uint8)

KS = {sd: _ks127(sd) for sd in range(1, 128)}

def scrambler_bits(seed, n):
    ks = KS[seed]
    return np.tile(ks, n // 127 + 1)[:n]

def seed_from_keystream(first7):
    """first 7 output bits of the scrambler (= first 7 scrambled SERVICE bits, since they are 0) -> seed"""
    for sd, ks in KS.items():
        if np.array_equal(ks[:7], np.asarray(first7, np.uint8)):
            return sd
    raise ValueError

def pilot_polarity():
    """p_0..p_126 = scrambler all-ones output mapped 0->+1, 1->-1 (11a 17.3.5.10)"""
    return 1 - 2 * KS[127].astype(int)

# ----------------------------------------------------------------------------- LDPC
def load_qc(n, rate):
    fn = os.path.join(HERE, "qc", "N%d_R%s.qc" % (n, rate))
    rows = [list(map(int, l.split())) for l in open(fn) if l.strip()]
    nb, mb, z = rows[0]
    return np.array(rows[1:]), z

def expand_H(n, rate):
    B, z = load_qc(n, rate)
    m = B.shape[0] * z
    H = np.zeros((m, n), np.uint8)
    r = np.arange(z)
    for i in range(B.shape[0]):
        for j in range(B.shape[1]):
            s = B[i, j]
            if s >= 0:
                H[i * z + r, j * z + (r + s) % z] = 1
    return H

def gf2_solve_inv(A, Bm):
    """solve A X = Bm over GF(2), A square invertible"""
    A = A.copy(); Bm = Bm.copy(); n = A.shape[0]
    for c in range(n):
        p = c + np.nonzero(A[c:, c])[0][0]
        if p != c:
            A[[c, p]] = A[[p, c]]; Bm[[c, p]] = Bm[[p, c]]
        rows = np.nonzero(A[:, c])[0]; rows = rows[rows != c]
        A[rows] ^= A[c]; Bm[rows] ^= Bm[c]
    return Bm

_CODES = {}
def get_code(n, rate="56"):
    k = {"12": n // 2, "23": n * 2 // 3, "34": n * 3 // 4, "56": n * 5 // 6}[rate]
    key = (n, rate)
    if key not in _CODES:
        H = expand_H(n, rate)
        m = n - k
        M = gf2_solve_inv(H[:, k:], H[:, :k])          # parity = M @ info
        _CODES[key] = (H, M, k)
    return _CODES[key]

def ldpc_encode_cw(info, n, rate="56"):
    """info: k bits (already zero-extended for shortening) -> n bit codeword"""
    H, M, k = get_code(n, rate)
    p = (M.astype(np.int32) @ info.astype(np.int32)) & 1
    return np.concatenate([info, p.astype(np.uint8)])

def ldpc_params(npld, navbits, R=(5, 6)):
    """11ac 22.3.10.5.4 / 11ax 27.3.12.5 / 11be 36.3.13 (LDPC) codeword-length selection.  Returns dict"""
    Rf = R[0] / R[1]
    c = lambda x: int(np.ceil(x - 1e-9))
    if navbits <= 648:
        ncw = 1; L = 1296 if navbits >= npld + 912 * (1 - Rf) else 648
    elif navbits <= 1296:
        ncw = 1; L = 1944 if navbits >= npld + 1464 * (1 - Rf) else 1296   # UNCERTAIN (not exercised at 320 MHz)
        L = 1296 if navbits < npld + 1464 * (1 - Rf) else 1944
    elif navbits <= 1944:
        ncw = 1; L = 1944
    elif navbits <= 2592:
        ncw = 2; L = 1944 if navbits >= npld + 2916 * (1 - Rf) else 1296
    else:
        ncw = c(npld / (1944 * Rf)); L = 1944
    nshrt = max(0, int(round(ncw * L * Rf)) - npld)
    npunc = max(0, ncw * L - navbits - nshrt)
    nrep = max(0, navbits - ncw * L * (1 - Rf) - npld)
    nrep = int(round(nrep))
    extra = (npunc > 0.1 * ncw * L * (1 - Rf) and nshrt < 1.2 * npunc * Rf / (1 - Rf)) or npunc > 0.3 * ncw * L * (1 - Rf)
    return dict(ncw=ncw, L=L, nshrt=nshrt, npunc=npunc, nrep=nrep, extra_symbol=bool(extra))

class Layout:
    """per-PPDU LDPC / bit-position bookkeeping, for nsym OFDM data symbols filled completely (a_init=4, no PE)."""
    def __init__(self, nsym, seg_block=6, tone_map=True):
        self.nsym = nsym
        self.npld = nsym * N_DBPS
        self.navbits = nsym * N_CBPS
        pr = ldpc_params(self.npld, self.navbits)
        if pr["extra_symbol"]:
            raise ValueError("LDPC extra symbol would be triggered for nsym=%d: %s" % (nsym, pr))
        self.par = pr
        ncw, L = pr["ncw"], pr["L"]
        self.L = L; self.k = L * R_NUM // R_DEN; self.ncw = ncw
        ar = np.arange(ncw)
        # UNCERTAIN: which codewords get the +1 of the remainder (assumed: the first ones)
        self.nshrt = pr["nshrt"] // ncw + (ar < pr["nshrt"] % ncw)
        self.npunc = pr["npunc"] // ncw + (ar < pr["npunc"] % ncw)
        self.nrep = pr["nrep"] // ncw + (ar < pr["nrep"] % ncw)
        self.ndata = self.k - self.nshrt
        self.ntx = L - self.nshrt - self.npunc + self.nrep
        assert self.ntx.sum() == self.navbits, (self.ntx.sum(), self.navbits)
        assert self.ndata.sum() == self.npld
        self.off = np.concatenate([[0], np.cumsum(self.ntx)])
        # symbol-level bit permutation: stream bit b (0..N_CBPS-1 within a symbol) -> (data tone d, label bit j)
        self.seg_block = seg_block
        self.tone_map = tone_map
        self.D, self.J = self._bitmap()
        self.tones, self.pilots = tone_plan()

    def _bitmap(self):
        idx = np.arange(N_CBPS)
        sb = self.seg_block
        # segment parser: round-robin blocks of sb bits over the 4 segments   # UNCERTAIN (sb, and existence for LDPC)
        blk = idx.reshape(-1, sb)                      # blocks in stream order
        segs = [blk[i::N_SEG].reshape(-1) for i in range(N_SEG)]   # stream bit index per seg bit
        D = np.zeros(N_CBPS, np.int32); J = np.zeros(N_CBPS, np.int8)
        t = np.arange(N_SD_SEG)
        tmap = D_TM * (t % (N_SD_SEG // D_TM)) + (t * D_TM) // N_SD_SEG if self.tone_map else t
        for s in range(N_SEG):
            pts = np.arange(N_SD_SEG * NBPSCS) // NBPSCS     # point m of bit
            jj = np.arange(N_SD_SEG * NBPSCS) % NBPSCS
            D[segs[s]] = s * N_SD_SEG + tmap[pts]
            J[segs[s]] = jj
        return D, J

    def stream_pos(self):
        """for the whole PPDU: arrays (sym, data_tone, bit j) per stream bit"""
        g = np.arange(self.navbits)
        sym = g // N_CBPS; b = g % N_CBPS
        return sym, self.D[b], self.J[b]

# ----------------------------------------------------------------------------- constellation
def gray_levels():
    """label (6-bit int, b0 = MSB) -> PAM level in {-63..63 odd}"""
    lv = np.zeros(64, int)
    for g in range(64):
        b = g
        sh = g >> 1
        while sh:
            b ^= sh; sh >>= 1
        lv[g] = 2 * b - 63
    return lv
LV = gray_levels()
LABEL_OF_LEVEL = np.zeros(128, int)
for _g in range(64):
    LABEL_OF_LEVEL[LV[_g] + 63] = _g
KMOD = 1 / np.sqrt(2730.0)

def map_bits(bits):
    """bits (...,12) -> complex lattice points (units of lattice, i.e. +-63 max, NOT normalised)"""
    w = 1 << np.arange(5, -1, -1)
    gi = (bits[..., :6] * w).sum(-1); gq = (bits[..., 6:] * w).sum(-1)
    return LV[gi] + 1j * LV[gq]

def demap_points(x):
    """nearest lattice point -> bits (...,12)"""
    def q(v):
        l = np.clip(2 * np.floor(v / 2) + 1, -63, 63).astype(int)
        return LABEL_OF_LEVEL[l + 63]
    gi, gq = q(x.real), q(x.imag)
    sh = np.arange(5, -1, -1)
    return np.concatenate([(gi[..., None] >> sh) & 1, (gq[..., None] >> sh) & 1], -1).astype(np.uint8)

# ----------------------------------------------------------------------------- tone plan
def tone_plan():
    data, pil = [], []
    for c in SEG_CENTERS:
        allt = set(c + np.r_[-500:-2, 3:501])
        p = sorted([c + s * o for o in PILOT_OFFS for s in (-1, 1)])
        pil += p
        data += sorted(allt - set(p))
    data = np.array(data); pil = np.array(pil)
    assert len(data) == N_SD and len(pil) == 64
    return data, pil     # subcarrier indices -2048..2047 (ascending within segment; data ordering = d)

def pilot_values():
    # UNCERTAIN: per-80 MHz pilot pattern (11ax RU996 uses a fixed +-1 pattern; exact order not verified)
    base = np.array([1, 1, 1, -1, -1, 1, 1, 1])
    per_seg = np.concatenate([base[::-1], base])   # ordering from lowest to highest tone
    return np.tile(per_seg, N_SEG)

# ----------------------------------------------------------------------------- encoder
def build_info_stream(psdu_bits, lay, seed):
    """SERVICE(16 zeros)+PSDU+pre-FEC pad(zeros) -> scrambled (no tail for LDPC). length npld"""
    raw = np.zeros(lay.npld, np.uint8)
    raw[16:16 + len(psdu_bits)] = psdu_bits
    return raw ^ scrambler_bits(seed, lay.npld)

def ldpc_stream(scr, lay):
    """scrambled bits -> transmitted bit stream (length navbits), ordering codeword by codeword"""
    out = []
    pos = 0
    for i in range(lay.ncw):
        nd = lay.ndata[i]
        info = np.zeros(lay.k, np.uint8)
        info[:nd] = scr[pos:pos + nd]; pos += nd
        cw = ldpc_encode_cw(info, lay.L)
        tx = np.concatenate([cw[:nd], cw[lay.k:lay.L - lay.npunc[i]]])
        if lay.nrep[i]:
            tx = np.concatenate([tx, tx[:lay.nrep[i]]])         # UNCERTAIN: repetition source/placement
        out.append(tx)
    return np.concatenate(out)

def stream_to_points(stream, lay):
    """stream bits -> lattice points X[nsym, 3920] indexed by data-tone order d"""
    sym, d, j = lay.stream_pos()
    lab = np.zeros((lay.nsym, N_SD, NBPSCS), np.uint8)
    lab[sym, d, j] = stream
    return map_bits(lab)

def points_to_freq(P, lay, sym0=0, pol_z=4):
    """lattice points -> full 4096-bin frequency domain (FFT-shifted index = k mod 4096), normalised by KMOD"""
    nsym = P.shape[0]
    X = np.zeros((nsym, NFFT), complex)
    X[:, lay.tones % NFFT] = P * KMOD
    pv = pilot_values(); pol = pilot_polarity()
    for s in range(nsym):
        X[s, lay.pilots % NFFT] = pv * pol[(s + pol_z) % 127]      # UNCERTAIN: z (pilot polarity start)
    return X

def freq_to_time(X, gi=512):
    """IFFT 4096 + cyclic GI (gi samples @320 Msps: 256=0.8us, 512=1.6us, 1024=3.2us); no windowing"""
    x = np.fft.ifft(X, axis=1) * NFFT
    x = np.concatenate([x[:, -gi:], x], axis=1)
    return x.reshape(-1)

def encode_ppdu_data(psdu_bits, nsym, seed, seg_block=6, lay=None):
    lay = lay or Layout(nsym, seg_block)
    assert len(psdu_bits) <= lay.npld - 16
    scr = build_info_stream(psdu_bits, lay, seed)
    st = ldpc_stream(scr, lay)
    P = stream_to_points(st, lay)
    X = points_to_freq(P, lay)
    return dict(lay=lay, scr=scr, stream=st, points=P, X=X)

# ----------------------------------------------------------------------------- decoder (noiseless / hard decision)
def decode_points(P, lay, seed):
    """lattice-point matrix (nsym, 3920) (hard decisions) -> (psdu+pad bits, number of codewords failing parity check)"""
    lab = demap_points(P)
    sym, d, j = lay.stream_pos()
    st = lab[sym, d, j]
    H, M, k = get_code(lay.L)
    data = []; bad = 0
    for i in range(lay.ncw):
        tx = st[lay.off[i]:lay.off[i + 1]]
        nd = lay.ndata[i]
        info = np.zeros(k, np.uint8); info[:nd] = tx[:nd]
        npar = lay.L - k - lay.npunc[i]
        par = tx[nd:nd + npar]
        full = (M.astype(np.int32) @ info.astype(np.int32)) & 1
        if not np.array_equal(full[:npar], par):
            bad += 1
        data.append(info[:nd])
    scr = np.concatenate(data)
    raw = scr ^ scrambler_bits(seed, len(scr))
    return raw[16:], bad

def estimate_seed(Prx, lay, nsym_use=1):
    """seed recovery from a received (noisy) copy of our own all-zero PSDU transmission:
    correlate with the 127 candidate noiseless re-encodings (max # of identical hard-decided LDPC bits)."""
    lab = demap_points(Prx[:nsym_use]); sym, d, j = lay.stream_pos()
    m = sym < nsym_use
    rx = lab[sym[m], d[m], j[m]]
    best = None
    zero = np.zeros(lay.npld - 16, np.uint8)
    for sd in range(1, 128):
        st = ldpc_stream(build_info_stream(zero, lay, sd), lay)[:len(rx)]
        score = (st == rx).mean()
        if best is None or score > best[1]:
            best = (sd, score)
    return best

def bytes_to_bits(b):
    return np.unpackbits(np.frombuffer(bytes(b), np.uint8), bitorder="little")   # 802.11: LSB first

if __name__ == "__main__":
    # --- self-test
    assert "".join(map(str, KS[127][:16])) == "0000111011110010", KS[127][:16]
    assert list(pilot_polarity()[:8]) == [1, 1, 1, 1, -1, -1, -1, 1]
    # LDPC check vs YairMZ 802.11n test vectors (R=3/4, N=1944)
    info = np.array(open(os.path.join(HERE, "qc/info_bits_N1944_R34.csv")).read().strip().split(","), np.uint8)
    enc = np.array(open(os.path.join(HERE, "qc/encoded_N1944_R34.csv")).read().strip().split(","), np.uint8)
    ncw = len(info) // 1458; assert len(enc) == ncw * 1944
    Hh, Mm, kk = get_code(1944, "34")
    ok = all(np.array_equal(ldpc_encode_cw(info[i * 1458:(i + 1) * 1458], 1944, "34"), enc[i * 1944:(i + 1) * 1944]) for i in range(ncw))
    print("LDPC 1944 R3/4 encoder matches %d reference codewords:" % ncw, ok); assert ok
    H56, M56, _ = get_code(1944)
    c = ldpc_encode_cw(np.random.default_rng(1).integers(0, 2, 1620).astype(np.uint8), 1944)
    assert not ((H56.astype(int) @ c) & 1).any()
    print("tone plan:", [len(x) for x in tone_plan()], "lay params nsym=1..3:")
    for ns in (1, 2, 3, 8):
        print(ns, Layout(ns).par)
    rng = np.random.default_rng(0)
    for seg_block in (1, 6, 12):
        nsym = 3
        lay = Layout(nsym, seg_block)
        psdu = rng.integers(0, 2, lay.npld - 16).astype(np.uint8)
        seed = int(rng.integers(1, 128))
        r = encode_ppdu_data(psdu, nsym, seed, lay=lay)
        dec, bad = decode_points(r["points"], lay, seed)
        print("seg_block", seg_block, "roundtrip ok:", np.array_equal(dec, psdu), "bad cw:", bad)
        assert np.array_equal(dec, psdu) and bad == 0
        # seed recovery from an all-zero PSDU transmission with additive noise
        r0 = encode_ppdu_data(np.zeros(lay.npld - 16, np.uint8), nsym, seed, lay=lay)
        noisy = r0["points"] + (rng.normal(size=r0["points"].shape) + 1j * rng.normal(size=r0["points"].shape)) * 0.4
        print("   seed true/est:", seed, estimate_seed(noisy, lay))
    x = freq_to_time(r["X"])
    print("time signal", x.shape, "rms", np.sqrt((abs(x) ** 2).mean()))
    print("eht_tx self-test OK")
