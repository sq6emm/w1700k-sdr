"""
eht_paint.py -- inverse of eht_tx: choose PSDU bits so the EHT 320 MHz / 4096-QAM / R5/6 LDPC data field puts
prescribed lattice points on the data subcarriers ("spectrum painting").

Idea: per LDPC codeword the n-k=324 parity checks leave k-nshrt free information dimensions.  ANY set of
independent-column positions of H (324 of them) can be the "determined" (uncontrollable) bits; the rest are free.
We pick the determined set greedily (GF(2) Gauss-Jordan with column priority) to be the cheapest bits:
punctured parity first, then label-LSBs of points whose accuracy does not matter, never bits of protected tones.
Then c_det = H_det^-1 H_free c_free, the information part is un-scrambled -> PSDU.
"""
import sys, time
import numpy as np
from multiprocessing import Pool
import eht_tx as T

N = T.N_SD

def flip_cost():
    """expected squared level change (lattice units) when label bit a (0=MSB..5=LSB) of a Gray 6-bit PAM is flipped"""
    c = np.zeros(6)
    for a in range(6):
        c[a] = np.mean([(T.LV[g] - T.LV[g ^ (1 << (5 - a))]) ** 2 for g in range(64)])
    return c
FC = flip_cost()          # [LSB: 4 ... MSB: large]
BITCOST = np.tile(FC, 2)  # for j = 0..11 (I then Q)

_G = {}   # fork-shared globals for the pool

def _solve_cw(i):
    lay = _G["lay"]; tgt = _G["tgt"]; cost = _G["cost"]; npin = _G["npin"]; pinval = _G["pinval"]
    H, M, k = T.get_code(lay.L)
    L = lay.L; nd = int(lay.ndata[i]); npunc = int(lay.npunc[i]); npar = L - k - npunc
    assert lay.nrep[i] == 0
    a, b = lay.off[i], lay.off[i + 1]
    t = tgt[a:b].astype(np.uint8).copy(); c = cost[a:b].astype(float).copy()
    pin_here = np.zeros(nd, bool)
    if i == 0 and npin:
        t[:npin] = pinval; c[:npin] = 1e30; pin_here[:npin] = True
    cols = np.concatenate([np.arange(nd), np.arange(k, L)])
    ccost = np.concatenate([c, -np.ones(npunc)])
    order = np.argsort(ccost, kind="stable")
    A = H[:, cols[order]].copy()
    m = A.shape[0]
    done = np.zeros(m, bool); pivcol = -np.ones(m, int)
    for cc in range(A.shape[1]):
        col = A[:, cc]
        r = np.nonzero(col & ~done)[0]
        if len(r) == 0:
            continue
        r = r[0]
        rows = np.nonzero(col)[0]; rows = rows[rows != r]
        if len(rows):
            A[rows] ^= A[r]
        done[r] = True; pivcol[r] = cc
        if done.all():
            break
    assert done.all()
    isD = np.zeros(A.shape[1], bool); isD[pivcol] = True
    tt = np.concatenate([t, np.zeros(npunc, np.uint8)])[order]     # punctured: don't care (0)
    cF = np.where(isD, 0, tt).astype(np.int32)
    cD = (A.astype(np.int32) @ cF) & 1                               # row r -> value of its pivot column
    out = cF.copy()
    out[pivcol] = cD
    full = np.zeros(A.shape[1], np.uint8); full[order] = out
    tx = full[:nd + npar]
    determined_tx = np.zeros(b - a, bool)
    dd = np.zeros(A.shape[1], bool); dd[order] = isD
    determined_tx[:] = dd[:nd + npar]
    return tx, determined_tx

def dark_costs(lab):
    """cost of leaving a bit undetermined for 'dark'/off tones, where only the POWER of the point matters
    (not its exact value): cost = power increase when the bit is flipped.  For target +-1 the two sign bits are free."""
    w = 1 << np.arange(5, -1, -1)
    out = np.zeros(lab.shape, float)
    for half, sl in ((0, slice(0, 6)), (1, slice(6, 12))):
        g = (lab[..., sl] * w).sum(-1)
        for a in range(6):
            g2 = g ^ (1 << (5 - a))
            out[..., half * 6 + a] = np.maximum(T.LV[g2] ** 2 - T.LV[g] ** 2, 0) + 0.01
    return out

def paint_bits(target_pts, lay, seed, weight=None, dark=None, npin_service=True, pin_extra=None, pool=24):
    """target_pts: complex (nsym, 3920) lattice units (any complex; quantised to the 4096-QAM lattice).
    weight: (nsym,3920) >0 relative importance of exactness (large => determined bits are kept away). Returns dict."""
    nsym = lay.nsym
    lab = T.demap_points(target_pts)
    sym, d, j = lay.stream_pos()
    tgt = lab[sym, d, j]
    w = np.ones((nsym, N)) if weight is None else weight
    cost = BITCOST[j] * w[sym, d]
    if dark is not None:       # tones whose only requirement is "low power": cost = power increase
        dc = dark_costs(lab)
        cost = np.where(dark[sym, d], dc[sym, d, j], cost)
    pinbits = []
    if npin_service:   # SERVICE = 16 zero bits -> scrambled = keystream
        pinbits.append(T.scrambler_bits(seed, 16))
    if pin_extra is not None:           # known MAC header bits (raw, before scrambling) following SERVICE
        pinbits.append(np.asarray(pin_extra, np.uint8) ^ T.scrambler_bits(seed, 16 + len(pin_extra))[16:])
    pinval = np.concatenate(pinbits) if pinbits else np.zeros(0, np.uint8)
    _G.update(lay=lay, tgt=tgt, cost=cost, npin=len(pinval), pinval=pinval)
    t0 = time.time()
    if pool and lay.ncw > 4:
        with Pool(pool) as p:
            res = p.map(_solve_cw, range(lay.ncw), chunksize=2)
    else:
        res = [_solve_cw(i) for i in range(lay.ncw)]
    stream = np.concatenate([r[0] for r in res])
    det = np.concatenate([r[1] for r in res])
    # un-scramble info bits -> PSDU
    scr = np.concatenate([stream[lay.off[i]:lay.off[i] + lay.ndata[i]] for i in range(lay.ncw)])
    raw = scr ^ T.scrambler_bits(seed, len(scr))
    psdu = raw[16:]
    return dict(psdu=psdu, stream=stream, det=det, tgt=tgt, solve_s=time.time() - t0, w=w)

def naive_psdu(target_pts, lay, seed):
    """baseline: put the target's bits on the systematic (info) positions only; parity falls where it falls"""
    lab = T.demap_points(target_pts); sym, d, j = lay.stream_pos()
    tgt = lab[sym, d, j]
    scr = np.concatenate([tgt[lay.off[i]:lay.off[i] + lay.ndata[i]] for i in range(lay.ncw)])
    raw = scr ^ T.scrambler_bits(seed, len(scr))
    raw[:16] = 0
    return raw[16:]

def realized(psdu, lay, seed):
    return T.encode_ppdu_data(psdu, lay.nsym, seed, lay=lay)["points"]

# ----------------------------------------------------------------------------- scenarios
def evm_db(P, ref, mask=None):
    e = (P - ref);
    if mask is not None: e = e[mask]; ref = ref[mask]
    return 10 * np.log10((abs(e) ** 2).mean() / (abs(ref) ** 2).mean())

def run_all(seg_block=6, nsym=4, seed=0x5A):
    rng = np.random.default_rng(1)
    lay = T.Layout(nsym, seg_block)
    print("\n=== seg_block=%d nsym=%d ncw=%d params=%s" % (seg_block, nsym, lay.ncw, lay.par))
    out = {}
    # ---- where do the parity-determined (systematic-code) bits fall with a naive systematic encoding?
    sym, d, j = lay.stream_pos()
    ispar = np.zeros(lay.navbits, bool)
    for i in range(lay.ncw):
        ispar[lay.off[i] + lay.ndata[i]:lay.off[i + 1]] = True
    par_per_tone = np.zeros((nsym, N)); np.add.at(par_per_tone, (sym, d), ispar)
    print("naive systematic: parity bits fraction %.4f; tones with >=1 parity bit: %.3f; with 12 parity bits: %.3f; "
          "tones with 0 parity bits: %.3f" % (ispar.mean(), (par_per_tone > 0).mean(), (par_per_tone == 12).mean(), (par_per_tone == 0).mean()))
    seg0 = par_per_tone[0, :980]
    print("  symbol0 segment0 mean parity bits/tone vs tone-index mod 20:", np.round([seg0[r::20].mean() for r in range(20)], 2))
    print("  symbol0 segment0 mean parity bits/tone over 49 blocks of 20:", np.round(seg0.reshape(49, 20).mean(1)[:12], 2), "...")
    # ---- S1: all tones painted with random full-range points
    tgt = (rng.integers(-31, 32, (nsym, N)) * 2 + 1) + 1j * (rng.integers(-31, 32, (nsym, N)) * 2 + 1)
    q = lambda v: T.map_bits(T.demap_points(v))
    pn = realized(naive_psdu(tgt, lay, seed), lay, seed)
    r = paint_bits(tgt, lay, seed); po = realized(r["psdu"], lay, seed)
    ref = q(tgt)
    print("S1 random full-range points on ALL tones (quantised targets as ref):")
    for nm, P in (("naive systematic", pn), ("optimised", po)):
        wrong = (P != ref)
        print("   %-17s points exact: %.4f  EVM vs target %.1f dB" % (nm, 1 - wrong.mean(), evm_db(P, ref)))
    print("   determined bits per cw ~%d (of which punctured %d), solve time %.1fs" % (lay.L - lay.k, lay.npunc[0], r["solve_s"]))
    out["S1_opt_exact"] = float(1 - (po != ref).mean())
    # bits wrong stats
    lab_o = T.demap_points(po); lab_t = T.demap_points(ref)
    bw = (lab_o != lab_t).mean((0, 1))
    print("   per label-bit position error rate (opt) j=0..11:", np.round(bw, 3))
    # ---- S2: narrowband painted band, rest 'off'
    def off_points():
        s = rng.choice([-1, 1], (nsym, N)) + 1j * rng.choice([-1, 1], (nsym, N))
        return s.astype(complex)
    for width, amp in ((13, 40), (128, 40), (400, 40)):
        c0 = N // 2 - width // 2
        tg = off_points()
        sig = (rng.integers(-1, 1, (nsym, width)) * 2 + 1) * amp / 1.5 + 1j * (rng.integers(-1, 1, (nsym, width)) * 2 + 1) * amp / 1.5
        tg[:, c0:c0 + width] = sig
        band = np.zeros((nsym, N), bool); band[:, c0:c0 + width] = True
        w = np.where(band, 1e6, 1.0)
        # naive
        pn = realized(naive_psdu(tg, lay, seed), lay, seed)
        r = paint_bits(tg, lay, seed, weight=w, dark=~band); po = realized(r["psdu"], lay, seed)
        ref = q(tg)
        def stats(P):
            inb = evm_db(P, ref, band)
            oob = (abs(P[~band]) ** 2).mean(); sigp = (abs(P[band]) ** 2).mean()
            return inb, 10 * np.log10(oob / sigp)
        sn, so = stats(pn), stats(po)
        # PAPR of the time signal
        X = T.points_to_freq(po, lay); x = T.freq_to_time(X); papr = 10 * np.log10((abs(x) ** 2).max() / (abs(x) ** 2).mean())
        print("S2 band %4d tones (%.1f MHz, %.0f%% of data tones), amp~%d: in-band EVM naive %.1f dB / opt %.1f dB;"
              " mean OOB power per tone rel. to in-band tone power: naive %.1f / opt %.1f dB; points exact in band (opt) %.4f; PAPR(opt) %.1f dB"
              % (width, width * 0.078125, 100 * width / N, amp, sn[0], so[0], sn[1], so[1], 1 - (po[band] != ref[band]).mean(), papr))
        out["S2_%d" % width] = (sn, so)
    # ---- S3: protected fraction sweep (band painted exactly), find where it fails
    print("S3 protected-band fraction sweep (all in-band tones weight 1e6; how many in-band points still wrong):")
    for frac in (0.5, 0.7, 0.8, 0.85, 0.9, 0.95):
        width = int(frac * N); c0 = (N - width) // 2
        tg = off_points()
        sig = (rng.integers(-1, 1, (nsym, width)) * 2 + 1) * 20.0 + 1j * (rng.integers(-1, 1, (nsym, width)) * 2 + 1) * 20.0
        tg[:, c0:c0 + width] = sig
        band = np.zeros((nsym, N), bool); band[:, c0:c0 + width] = True
        r = paint_bits(tg, lay, seed, weight=np.where(band, 1e6, 1.0), dark=~band); po = realized(r["psdu"], lay, seed)
        ref = q(tg)
        print("   protected %.0f%%: in-band points wrong %.4f, in-band EVM %.1f dB, wrong bits in band %d / %d" %
              (100 * frac, (po[band] != ref[band]).mean(), evm_db(po, ref, band), int(r["det"][(r["w"][sym, d] > 1)].sum()), int((r["w"][sym, d] > 1).sum())))
    return out

# 5x7 font for the picture test
FONT = {"S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
        "Q": ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
        "6": ["00110", "01000", "10000", "11110", "10001", "10001", "01110"],
        "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
        "M": ["10001", "11011", "10101", "10101", "10001", "10001", "10001"]}

def picture(seg_block=6, seed=0x33, nsym=14, amp=40.0):
    lay = T.Layout(nsym, seg_block)
    rng = np.random.default_rng(5)
    text = "SQ6EMM"
    img = np.zeros((7, 6 * len(text)), bool)
    for ci, ch in enumerate(text):
        for r in range(7):
            for cc in range(5):
                img[r, ci * 6 + cc] = FONT[ch][r][cc] == "1"
    rows = np.repeat(img, nsym // 7, 0)
    cols = np.repeat(rows, N // img.shape[1], 1)
    pad = N - cols.shape[1]
    lit = np.pad(cols, ((0, 0), (pad // 2, pad - pad // 2)))
    ph = np.exp(2j * np.pi * rng.random((nsym, N)))
    tg = np.where(lit, amp * ph, (rng.choice([-1, 1], (nsym, N)) + 1j * rng.choice([-1, 1], (nsym, N))))
    # weight: dark tones are almost 'free', lit exactness matters
    w = np.where(lit, 1e6, 1.0)
    r = paint_bits(tg, lay, seed, weight=w, dark=~lit); po = realized(r["psdu"], lay, seed)
    pn = realized(naive_psdu(tg, lay, seed), lay, seed)
    ref = T.map_bits(T.demap_points(tg))
    res = {}
    for nm, P in (("naive", pn), ("opt", po)):
        pl = (abs(P[lit]) ** 2).mean(); pd = (abs(P[~lit]) ** 2).mean()
        res[nm] = 10 * np.log10(pl / pd)
        print("picture 'SQ6EMM' (%d symbols x %d tones, lit fraction %.2f): %s lit/dark power contrast %.1f dB, lit EVM %.1f dB, "
              "dark tones with power > 4x ideal (%.0f): %.3f" % (nsym, N, lit.mean(), nm, res[nm], evm_db(P, ref, lit), 2.0, (abs(P[~lit]) ** 2 > 8).mean()))
    return lit, po, pn

def selftest():
    """encode -> decode: painting must reproduce the targets on protected points and decode back to the PSDU"""
    lay = T.Layout(2, 6)
    rng = np.random.default_rng(3)
    tg = (rng.integers(-31, 32, (2, N)) * 2 + 1) + 1j * (rng.integers(-31, 32, (2, N)) * 2 + 1)
    band = np.zeros((2, N), bool); band[:, 1000:2500] = True
    r = paint_bits(tg, lay, 0x2B, weight=np.where(band, 1e6, 1.0), pool=0)
    ref = T.map_bits(T.demap_points(tg))
    P = realized(r["psdu"], lay, 0x2B)
    assert (P[band] == ref[band]).all(), "protected points not exact"
    dec, bad = T.decode_points(P, lay, 0x2B)
    assert bad == 0 and np.array_equal(dec, r["psdu"])
    # SERVICE bits must stay zero => first scrambled bits equal keystream
    st = T.ldpc_stream(T.build_info_stream(r["psdu"], lay, 0x2B), lay)
    assert np.array_equal(st, r["stream"])
    print("eht_paint self-test OK (1500/3920 tones exact, decode ok)")

if __name__ == "__main__":
    selftest()
    if len(sys.argv) > 1 and sys.argv[1] == "quick":
        sys.exit()
    for sb in (6, 12, 1):
        run_all(sb)
    picture()
