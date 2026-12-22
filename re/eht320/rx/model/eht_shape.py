"""eht_shape.py: choose PSDU bytes so that the data subcarriers of an EHT PPDU come out near chosen COMPLEX points
(amplitude and phase), i.e. the symbol approximates an arbitrary waveform. Derived from eht_paint.paint."""
import time, zlib
import numpy as np
import eht_tx_fixed as E
from eht_paint import psdu_len_for, _bits_to_int


def shape(target, p: E.EHTParams, header=None, weights=None, steer=True, seed=0, verbose=False, prefix=b''):
    """target: (n_sym, N_SD) complex, in units of the axis level (|Re|, |Im| <= 2^h - 1). As eht_paint.paint, but the
    sign bits are targets too and the cost of a wrong bit is |L' - L|^2, so the parity lands in the least bits."""
    rng = np.random.default_rng(seed)
    b = E.band(p)
    amp = np.atleast_2d(np.asarray(target, complex))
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
    top = (1 << h) - 1; q_ = lambda v: np.clip(2 * np.round((v - 1) / 2) + 1, -top, top).astype(int)
    levI, levQ = q_(amp.real), q_(amp.imag)
    assert p.mapper_iq != 'QI'
    w = np.ones(amp.shape) if weights is None else np.asarray(weights, float)
    ctab = np.zeros((2 * top + 1, h))
    for L_ in range(-top, top + 1, 2):
        lab = E.level_bits(np.array([L_]), h, p.mapper_msb_first)[0]
        for i_ in range(h):
            fl = lab.copy(); fl[i_] ^= 1; ctab[L_ + top, i_] = (int(E.axis_levels(fl[None], p.mapper_msb_first)[0]) - L_) ** 2
    j = np.arange(pl['navbits'])
    sym, m = j // ncbps, j % ncbps
    tone, bp = slot[m], bitpos[m]
    ab = bp % h                                                   # bit inside the axis
    tl = np.where(bp < h, levI[sym, tone], levQ[sym, tone])
    tgt_tx = E.level_bits(tl, h, p.mapper_msb_first)[np.arange(len(j)), ab]
    cost_tx = ctab[tl + top, ab] * w[sym, tone]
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
    err = np.abs(pts - amp) ** 2
    return dict(psdu=psdu, body=body, points=pts, target=amp, enc=out, inconsistent=n_incons,
                nmse_db=float(10 * np.log10((err * w).sum() / (np.abs(amp) ** 2 * w).sum())))
