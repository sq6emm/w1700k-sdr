"""eht_paint.py: choose PSDU bytes so that an EHT PPDU's data subcarriers have chosen magnitudes.

    python eht_paint.py [n_sym]      runs the demo scenarios (320 MHz, MCS13 unless changed in main)

Model: everything between the PSDU bits and the transmitted coded bits is affine over GF(2):
the scrambler XORs a known keystream, the LDPC code is linear (H c = 0, shortened bits = 0), and the
FCS (CRC-32) is affine in the MPDU bits.  For magnitude painting the sign bit of each QAM axis is
irrelevant (in 802.11 Gray mapping, flipping the axis MSB mirrors the level: L -> -L), so
per codeword there are ~2/12 "free" positions (sign bits + punctured parity) that can absorb the
324 parity constraints.  Per codeword we pick the dependent (pivot) bit positions by greedy GF(2)
elimination over columns ordered by the cost of getting that bit wrong (cheapest first: sign bits
and punctured parity cost 0), set every other position to its target, and solve for the pivots.
The cheapest-first greedy is optimal for the column choice (matroid greedy).  The FCS is handled
by 32 extra rows in the final codeword group: the hardware's CRC then comes out as whatever the
solution needs ("CRC forging").  Fixed bits: SERVICE (16), MAC header, pre-FEC pad octets, post-FEC
pad; they are constants that enter the right-hand side.

Cost of a wrong bit = |L'^2 - L^2| (L target axis level, L' level after flipping that bit alone),
times an optional per-tone weight.
"""
from __future__ import annotations

import time
import zlib

import numpy as np

import eht_tx_fixed as E


def psdu_len_for(n_sym, p):
    """Longest PSDU that fills exactly n_sym symbols (a = 4 if possible: no MAC pad octets)."""
    nd = E.plan(1, p)['ndbps']
    L = (n_sym * nd - 16) // 8
    while E.plan(L, p)['nsym'] > n_sym:
        L -= 1
    return L


def target_levels(amp, h):
    """amp in [0,1] (fraction of the largest axis level) -> odd axis level 1..2^h-1."""
    top = (1 << h) - 1
    lv = 2 * np.round((np.clip(amp, 0, 1) * top - 1) / 2) + 1
    return np.clip(lv, 1, top).astype(int)


def cost_table(h, msb_first):
    """cost[level, bit] = |L'^2 - L^2| for flipping one bit of the (positive) label of level L."""
    top = (1 << h) - 1
    tab = np.zeros((top + 1, h))
    for L in range(1, top + 1, 2):
        lab = E.level_bits(np.array([L]), h, msb_first)[0]
        for i in range(h):
            f = lab.copy()
            f[i] ^= 1
            L2 = abs(int(E.axis_levels(f[None], msb_first)[0]))
            tab[L, i] = abs(L2 * L2 - L * L)
    return tab


def _bits_to_int(bits):
    """bits[i] -> bit i of a Python int."""
    b = np.packbits(np.asarray(bits, np.uint8), bitorder='little').tobytes()
    return int.from_bytes(b, 'little')


def paint(amp, p: E.EHTParams, header=None, weights=None, steer=True, seed=0, verbose=False,
          cost_mode='relative', prefix=b''):
    """amp: (n_sym, N_SD) target magnitudes in [0,1] over the data tones (ascending frequency,
    E.band(p).data_tones), or (n_sym, NFFT) over centred FFT bins.
    cost_mode 'relative' (|L'^2-L^2|/L^2: protects dark tones, best contrast) or 'absolute'
    (|L'^2-L^2|: minimum total power error).
    Returns dict(psdu, body, plan, achieved levels, stats...).  The PSDU is header + body + FCS;
    feed `body` to the MAC (the hardware adds the FCS).
    prefix: PSDU bytes before the MPDU that the FCS does not cover (the A-MPDU delimiter the MAC
    prepends, EHT is always A-MPDU).  `header` is then the MAC header only."""
    rng = np.random.default_rng(seed)
    b = E.band(p)
    amp = np.atleast_2d(np.asarray(amp, float))
    if amp.shape[1] == b.nfft:
        amp = amp[:, b.data_tones + b.nfft // 2]
    n_sym = amp.shape[0]
    header = E.default_header() if header is None else bytes(header)
    prefix = bytes(prefix)
    header = prefix + header          # constant bits; the FCS starts after the prefix
    L = psdu_len_for(n_sym, p)
    pl = E.plan(L, p)
    assert pl['nsym'] == n_sym
    nb = pl['nbpscs']
    if nb < 4:
        raise ValueError('BPSK/QPSK have constant magnitude: nothing to paint')
    h = nb // 2
    ncbps, npld = pl['ncbps'], pl['npld']
    mp = E.ldpc_maps(pl, p)
    code = E.LDPC.get(pl['L'], pl['rate'])
    k, n = mp['k'], code.n
    ks = E.keystream(p, npld)
    # ---- per transmitted bit: tone, axis bit, target, cost
    slot, bitpos = E.symbol_layout(p)
    lev = target_levels(amp, h)                                   # (n_sym, nsd), I and Q alike
    w = np.ones_like(amp) if weights is None else np.asarray(weights, float)
    ctab = cost_table(h, p.mapper_msb_first)
    j = np.arange(pl['navbits'])
    sym, m = j // ncbps, j % ncbps
    tone, bp = slot[m], bitpos[m]
    ab = bp % h                                                   # bit inside the axis
    tl = lev[sym, tone]
    tgt_tx = E.level_bits(tl, h, p.mapper_msb_first)[np.arange(len(j)), ab]
    cost_tx = ctab[tl, ab] * w[sym, tone]
    if cost_mode == 'relative':
        cost_tx = cost_tx / tl.astype(float) ** 2
    # ---- per codeword column: target value and cost (sum over transmitted copies)
    ncw = pl['ncw']
    col_cost = np.zeros((ncw, n))
    col_tgt = rng.integers(0, 2, (ncw, n)).astype(np.uint8)      # untargeted -> random (phases)
    order = np.argsort(cost_tx, kind='stable')                    # larger cost written last wins
    col_tgt[mp['tx_cw'][order], mp['tx_pos'][order]] = tgt_tx[order]
    np.add.at(col_cost, (mp['tx_cw'], mp['tx_pos']), cost_tx)
    # ---- info-bit classes (index g in the N_pld info stream)
    g_hdr0, g_body0 = 16, 16 + 8 * len(header)
    g_crc0 = 16 + 8 * len(prefix)     # first bit covered by the FCS
    g_fcs0 = 16 + 8 * (L - 4)
    g_end = 16 + 8 * L
    const_info = np.zeros(npld, bool)
    const_info[:g_body0] = True
    const_info[g_end:] = True
    raw = np.zeros(npld, np.uint8)
    raw[g_hdr0:g_body0] = E.bytes_to_bits(header, p.byte_bit_order)
    nmac = pl['npad_pre'] // 8
    if nmac:
        raw[g_end:g_end + 8 * nmac] = E.bytes_to_bits(bytes([p.mac_pad_byte]) * nmac, p.byte_bit_order)
    scr_const = raw ^ ks
    info_of = -np.ones((ncw, n), int)
    info_of[mp['info_cw'], mp['info_pos']] = np.arange(npld)
    fcs_cw0 = mp['info_cw'][g_fcs0]
    groups = [[i] for i in range(fcs_cw0)] + [list(range(fcs_cw0, ncw))]
    C = np.zeros((ncw, n), np.uint8)
    body_scr = np.zeros(npld, np.uint8)                           # solved scrambled info bits
    t0 = time.time()
    n_incons = 0
    n_costly = 0
    for G in groups:
        final = G[-1] == ncw - 1
        # variable columns
        vcols = []
        for i in G:
            for pos in range(n):
                g = info_of[i, pos]
                if pos < k and g < 0:
                    continue                                       # shortened: constant 0
                if g >= 0 and const_info[g]:
                    continue                                       # SERVICE/header/pad: constant
                vcols.append((i, pos))
        vcols = np.array(vcols)
        vc = col_cost[vcols[:, 0], vcols[:, 1]] + 1e-6 * rng.random(len(vcols))
        if not steer:                                              # plain systematic encoding
            par = vcols[:, 1] >= k
            gg = info_of[vcols[:, 0], vcols[:, 1]]
            vc = np.where(par, -2.0, np.where(gg >= g_fcs0, -1.0, vc))
        rank = np.empty(len(vcols), int)
        rank[np.argsort(vc, kind='stable')] = np.arange(len(vcols))
        NV = len(vcols)
        rk = {(int(a), int(c)): int(r) for (a, c), r in zip(vcols, rank)}
        rows = []
        for i in G:
            for r in range(code.m):
                row, rhs = 0, 0
                for pos in code.rows[r]:
                    q = rk.get((i, int(pos)))
                    if q is not None:
                        row |= 1 << q
                    else:
                        g = info_of[i, pos]
                        rhs ^= int(scr_const[g]) if g >= 0 else 0
                rows.append(row | (rhs << NV))
        if final:                                                  # FCS rows
            gb = [(info_of[a, c], rk[(a, c)]) for a, c in map(tuple, vcols)
                  if g_crc0 <= info_of[a, c] < g_fcs0]
            msg0 = np.zeros(g_fcs0 - g_crc0, np.uint8)
            msg0[:g_body0 - g_crc0] = raw[g_crc0:g_body0]
            msg0[g_body0 - g_crc0:] = body_scr[g_body0:g_fcs0] ^ ks[g_body0:g_fcs0]
            for g, _ in gb:
                msg0[g - g_crc0] = 0
            m0 = bytearray(E.bits_to_bytes(msg0, p.byte_bit_order))
            crc0 = zlib.crc32(m0)
            frow = [0] * 32
            cb = (lambda t: t) if p.byte_bit_order == 'lsb' else (lambda t: 8 * (t // 8) + 7 - t % 8)
            frhs = [(crc0 >> cb(t)) & 1 for t in range(32)]
            for g, q in gb:
                bi = g - g_crc0
                byte, bit = bi // 8, bi % 8
                mask = (1 << bit) if p.byte_bit_order == 'lsb' else (0x80 >> bit)
                m0[byte] ^= mask
                d = zlib.crc32(m0) ^ crc0
                m0[byte] ^= mask
                for t in range(32):
                    if (d >> cb(t)) & 1:
                        frow[t] |= 1 << q
                        frhs[t] ^= int(ks[g])
            for t in range(32):
                g = g_fcs0 + t
                q = rk[(int(mp['info_cw'][g]), int(mp['info_pos'][g]))]
                rows.append(frow[t] | (1 << q) | ((frhs[t] ^ int(ks[g])) << NV))
        # greedy elimination: pivot = cheapest column (lowest bit)
        basis = {}
        low_mask = (1 << NV) - 1
        for row in rows:
            while row & low_mask:
                q = (row & -row).bit_length() - 1
                if q in basis:
                    row ^= basis[q]
                else:
                    basis[q] = row
                    break
            else:
                if row:
                    n_incons += 1
        # assign: non-pivots to target, pivots solved (descending)
        tv = col_tgt[vcols[:, 0], vcols[:, 1]]
        bits = np.zeros(NV, np.uint8)
        bits[rank] = tv
        piv = np.array(sorted(basis), int)
        srt = np.sort(vc)
        n_costly += int((srt[piv] > 1e-3).sum())
        bits[piv] = 0
        A = _bits_to_int(bits)
        for q in sorted(basis, reverse=True):
            r = basis[q]
            v = ((r >> NV) & 1) ^ (bin(r & low_mask & ~(1 << q) & A).count('1') & 1)
            A |= v << q
        sol = np.array([(A >> int(q)) & 1 for q in rank], np.uint8)
        for i in G:
            for pos in range(k):
                g = info_of[i, pos]
                if g >= 0 and const_info[g]:
                    C[i, pos] = scr_const[g]
        C[vcols[:, 0], vcols[:, 1]] = sol
        gs = info_of[vcols[:, 0], vcols[:, 1]]
        body_scr[gs[gs >= 0]] = sol[gs >= 0]
        if verbose:
            print(f'  group {G[0]}..{G[-1]}: vars {NV} pivots {len(basis)} ({time.time() - t0:.1f}s)')
    assert not code.syndrome(C).any(), 'solution is not a codeword'
    d = body_scr ^ ks
    body = E.bits_to_bytes(d[g_body0:g_fcs0], p.byte_bit_order)
    psdu = prefix + E.mpdu(header[len(prefix):], body)
    assert E.bits_to_bytes(d[g_fcs0:g_end], p.byte_bit_order) == psdu[-4:], 'FCS forging failed'
    # ---- verify with the forward model and measure
    out = E.encode(psdu, p)
    assert np.array_equal(out['codewords'], C)
    pts = out['points'] / E.kmod(nb)
    aI, aQ = np.rint(np.abs(pts.real)), np.rint(np.abs(pts.imag))
    exact = (aI == lev) & (aQ == lev)
    # tones whose 12 bits are all free systematic payload bits (naive controllability)
    free_tx = (mp['tx_pos'] < k)
    gtx = info_of[mp['tx_cw'], mp['tx_pos']]
    free_tx &= (gtx >= g_body0) & (gtx < g_fcs0)
    tone_free = np.ones((n_sym, b.nsd), bool)
    np.logical_and.at(tone_free, (sym, tone), free_tx)
    mag_free = np.ones((n_sym, b.nsd), bool)                      # ignoring sign bits
    signpos = 0 if p.mapper_msb_first else h - 1
    np.logical_and.at(mag_free, (sym, tone), free_tx | (ab == signpos))
    P = aI ** 2 + aQ ** 2
    hi, lo = amp >= 0.5, amp < 0.05
    st = dict(n_sym=n_sym, psdu_len=L, body_len=len(body), ncw=ncw, nshrt=pl['nshrt'],
              npunc=pl['npunc'], inconsistent_rows=n_incons,
              costly_pivots_per_cw=n_costly / ncw,
              frac_tones_all_bits_free=float(tone_free.mean()),
              frac_tones_magnitude_bits_free=float(mag_free.mean()),
              frac_exact=float(exact.mean()),
              frac_exact_hi=float(exact[hi].mean()) if hi.any() else None,
              frac_exact_lo=float(exact[lo].mean()) if lo.any() else None,
              contrast_db=float(10 * np.log10(P[hi].mean() / P[lo].mean())) if hi.any() and lo.any() else None,
              ideal_contrast_db=float(10 * np.log10((2 * lev[hi] ** 2).mean() / (2 * lev[lo] ** 2).mean()))
              if hi.any() and lo.any() else None,
              evm_db=float(10 * np.log10(((aI - lev) ** 2 + (aQ - lev) ** 2).sum() / (2 * lev ** 2).sum())),
              seconds=time.time() - t0)
    return dict(psdu=psdu, body=body, header=header[len(prefix):], prefix=prefix, plan=pl, levels=lev, achieved=(aI, aQ),
                exact=exact, stats=st, enc=out)


# ----------------------------------------------------------------------------- demos / test

def mask_bars(p, n_sym, period_tones=256):
    b = E.band(p)
    on = ((b.data_tones + b.nfft // 2) // (period_tones // 2)) % 2 == 0
    return np.tile(np.where(on, 1.0, 0.0), (n_sym, 1))


def mask_notch(p, n_sym, lo_mhz=-30, hi_mhz=-10):
    b = E.band(p)
    f = b.data_tones * 0.078125
    return np.tile(np.where((f >= lo_mhz) & (f < hi_mhz), 0.0, 1.0), (n_sym, 1))


def mask_ramp(p, n_sym):
    b = E.band(p)
    return np.tile(np.linspace(0, 1, b.nsd), (n_sym, 1))


def mask_checker(p, n_sym):
    b = E.band(p)
    col = (np.arange(b.nsd) // 245) % 2
    return np.array([(col ^ (s % 2)).astype(float) for s in range(n_sym)])


def selftest(check):
    p = E.EHTParams(bw=80, mcs=13, scrambler_state=0x3a1)
    amp = np.random.default_rng(3).random((2, E.band(p).nsd))
    r = paint(amp, p)
    d = E.decode(r['enc']['X'], len(r['psdu']), p)
    check('paint: PSDU decodes, header/FCS intact, H c = 0 (bw80 mcs13 2 sym)',
          d['psdu'] == r['psdu'] and d['service_ok'] and d['syndrome_zero']
          and r['psdu'][:26] == E.default_header() and r['stats']['inconsistent_rows'] == 0)
    r0 = paint(amp, p, steer=False)
    check('paint: steering beats systematic-only', r['stats']['frac_exact'] > r0['stats']['frac_exact'],
          (round(r['stats']['frac_exact'], 3), round(r0['stats']['frac_exact'], 3)))
    p2 = E.EHTParams(bw=320, mcs=11, seg_mode='deparse', tone_map='inverse', scrambler='legacy7',
                     scrambler_state=0x5d)
    r2 = paint(mask_bars(p2, 1), p2)
    check('paint: other layout hypothesis (320 MHz MCS11 deparse/inverse/legacy7) consistent',
          r2['stats']['inconsistent_rows'] == 0, r2['stats']['frac_exact'])


if __name__ == '__main__':
    import sys
    n_sym = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    p = E.EHTParams(bw=320, mcs=13, gi_us=0.8, scrambler_state=0x2a7)
    for name, mk in (('bars 10 MHz', mask_bars), ('notch -30..-10 MHz', mask_notch),
                     ('ramp', mask_ramp), ('checker', mask_checker)):
        for steer in (True, False):
            r = paint(mk(p, n_sym), p, steer=steer)
            s = r['stats']
            print(f'{name:20s} steer={int(steer)} ' + ' '.join(
                f'{k}={v:.4g}' if isinstance(v, float) else f'{k}={v}' for k, v in s.items()))
    np.save('painted_bars_psdu.npy', np.frombuffer(paint(mask_bars(p, n_sym), p)['psdu'], np.uint8))
