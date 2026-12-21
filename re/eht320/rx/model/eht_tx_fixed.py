"""eht_tx_fixed.py (CORRECTED against MT7996 captures, see ../findings.md): numpy model of the IEEE 802.11be (EHT) SU PPDU DATA field, 1 spatial stream, LDPC.

Covers BW 20/40/80/160/320 MHz (full-band RU: 242 / 484 / 996 / 2x996 / 4x996), EHT-MCS 0..13,
GI 0.8/1.6/3.2 us, SERVICE + scrambler, HE/EHT a-factor pre-FEC padding, the 802.11n LDPC
encoding procedure (shortening / puncturing / repetition, HE "LDPC extra symbol segment"),
post-FEC padding, frequency segment parser (80 MHz subblocks), Gray QAM up to 4096-QAM,
LDPC tone mapper, pilots, IFFT + GI.  No preamble.

Clauses relied on (from memory of IEEE 802.11-2020 / 802.11ax-2021 / 802.11be-2024; the texts
were NOT available while writing this, so every choice that is not forced by structure is a
named field of EHTParams, see ASSUMPTIONS below):
  19.3.11.7.5  LDPC PPDU encoding process (L_LDPC/N_CW table, shortening, puncturing, repetition)
  27.3.12.5.2 / 36.3.13.3  HE/EHT LDPC padding: a-factor, N_pld, N_avbits, extra symbol segment
  17.3.5.5 / 36.3.13.2  scrambler.  EHT: S(x) = x^11 + x^9 + 1, 11-bit init carried in SERVICE B0..B10
               (all earlier PHYs: x^7 + x^4 + 1, 7-bit init in B0..B6).  The 11-bit EHT scrambler is
               corroborated by MaxLinear WAVE700 register headers ("pmEhtScramblerEnable: select
               between 7bits to 11bits scrambler"); MediaTek's TXFD_7 SCSEED field is only 7 bits wide.
  27.3.12.7 / 36.3.13.7  segment parser;  27.3.12.10  LDPC tone mapper (D_TM)
  27.3.12.9   QAM mapping (Gray, b0..b(N/2-1) -> I, rest -> Q, 1024-QAM); 36.3.13.9 4096-QAM
  27.3.12.13 / 36.3.13.11  pilots; 17.3.5.10 pilot polarity sequence p_n
  Annex F (802.11n)  LDPC prototype matrices (ldpc_matrices.py, from open-source copies, cross-checked)

Bit conventions: an int "LFSR state" has bit (i-1) = x_i, x_i are the delay cells of the
Clause 17 figure; one step: out = x_n XOR x_t, shift x_n <- x_(n-1) ... x_2 <- x_1, x_1 <- out;
scrambled bit = data bit XOR out.  Because SERVICE B0..B(n-1) are zero before scrambling,
the first n scrambled SERVICE bits ARE the keystream: EHTParams.scrambler_keystream lets you set
the scrambler from those bits as decoded from a capture, which avoids any seed-bit-order question.
"""
from __future__ import annotations

import math
import zlib
from dataclasses import dataclass, replace, field
from fractions import Fraction as Fr
from typing import Optional, Sequence

import numpy as np

from ldpc_matrices import PROTO

# ----------------------------------------------------------------------------- parameters

@dataclass
class EHTParams:
    bw: int = 320                  # 20/40/80/160/320 MHz, full-band RU
    mcs: int = 13                  # EHT-MCS 0..13 (14/15 = DUP/DCM not modelled)
    gi_us: float = 0.8             # 0.8 / 1.6 / 3.2
    nominal_pe_us: int = 0         # nominal packet padding 0/8/16/20 -> T_PE from a (duration only)
    # --- scrambler
    scrambler: str = 'eht11'       # 'eht11': x^11+x^9+1 (802.11be) | 'legacy7': x^7+x^4+1 (11a..ax)
    scrambler_state: int = 0x5df   # LFSR state, bit (i-1) = x_i.  MEASURED: SCSEED 0x5d -> 0x5df = seed7_to_state(0x5d)
    scrambler_keystream: Optional[Sequence[int]] = None  # first n keystream bits (= scrambled SERVICE B0..)
    # --- bit orders
    byte_bit_order: str = 'lsb'    # PSDU octets enter LSB first (802.11 convention)
    mapper_msb_first: bool = True  # first bit of an axis group is the Gray MSB (= sign, 0 -> negative)
    mapper_iq: str = 'IQ'          # 'IQ': b0..b(N/2-1) -> I, rest -> Q ; 'QI' swapped
    # --- padding / LDPC
    pilots_996: str = 'measured'   # 'measured' (+-18,86,152,220,266,334,400,468) | 'he' (+-24,92,158,226,...)
    nsd_short_4x996: int = 984     # N_SD,short of the 4x996 RU (HE 2x996 = 492; 4x996 assumed 2x)
    ldpc_extra: str = 'auto'       # 'auto' (19.3.11.7.5 rule) | 'force' | 'never'
    extra_bits_first: bool = True  # extra shortening/puncture/repetition bit goes to the FIRST codewords
    mac_pad_byte: int = 0x00       # value of MAC pre-FEC pad octets (non-A-MPDU: unspecified)
    post_fec_pad: str = 'null'     # 'null' (MEASURED: pad subcarriers carry no power) | 'zeros' | 'ones' | 'keystream' | 'random'
    phy_pad_bits: Optional[Sequence[int]] = None  # pre-FEC PHY pad bits (N_pld - 16 - 8*PSDU, < 8) before scrambling; None = 0
    # --- segment parser / tone mapper
    seg_mode: str = 'he'           # 'he': s-bit round robin to 80 MHz subblocks, map per subblock
                                   # 'deparse': parser+deparser (=identity), consecutive points per subblock
    seg_chunk_mult: int = 1        # chunk = s * mult, s = max(1, N_BPSCS/2)
    seg_order: str = 'ascending'   # subblock l=0 is the lowest-frequency 80 MHz
    tone_map: str = 'forward'      # 'forward': point k -> data tone t(k); 'inverse': k -> t^-1(k); 'none'
    dtm_override: Optional[int] = None
    # --- pilots / output
    pilot_mode: str = 'rotate8'    # value Psi[(n+m) mod 8] * p_(n+z), Psi = 1,1,1,-1,-1,1,1,1
    n_eht_sig: int = 2             # EHT-SIG symbols (non-OFDMA 1 user, EHT-SIG MCS0: 2)
    pilot_z: Optional[int] = None  # polarity offset z; default 4 + n_eht_sig (L-SIG,RL-SIG,2 U-SIG)
    gamma_on_data: bool = False    # MEASURED: EHT-LTF/data/pilots carry no per-20 MHz rotation (pre-EHT fields do)
    seed_rng: int = 1              # for post_fec_pad == 'random'


MCS = {0: (1, '1/2'), 1: (2, '1/2'), 2: (2, '3/4'), 3: (4, '1/2'), 4: (4, '3/4'),
       5: (6, '2/3'), 6: (6, '3/4'), 7: (6, '5/6'), 8: (8, '3/4'), 9: (8, '5/6'),
       10: (10, '3/4'), 11: (10, '5/6'), 12: (12, '3/4'), 13: (12, '5/6')}

ASSUMPTIONS = """
STATUS after the MT7996 captures (../findings.md): CONFIRMED = matches hardware, MEASURED = new value,
OPEN = not testable with the captures.
 CONFIRMED scrambler eht11, bit order lsb, nsd_short 984, extra_bits_first, ldpc_extra auto (a=1 case),
           seg_mode he / ascending / tone_map forward / D_TM 20 (BPSK), pilot rotate8 z=4+N_EHT-SIG=6
 MEASURED  pilots_996 +-18,86,152,220,266,334,400,468 ; gamma_on_data False ; scrambler_state 0x5df for SCSEED 0x5d ;
           post_fec_pad null
 OPEN      mapper_msb_first / mapper_iq / seg chunk for QAM (MCS13 not demodulable: TX in-band floor ~-10 dB),
           phy_pad_bits values, seed7_to_state for other seeds

named defaults that a capture must confirm (EHTParams field: default -> alternatives)
 scrambler            eht11 x^11+x^9+1 (11-bit)            -> legacy7
 scrambler_state      bit(i-1)=x_i                         -> use scrambler_keystream (order-free)
 byte_bit_order       lsb first                            -> msb
 mapper_msb_first     True (b0 = Gray MSB = sign)          -> False
 mapper_iq            IQ                                   -> QI
 nsd_short_4x996      984                                  -> other
 extra_bits_first     True                                 -> False
 post_fec_pad         zeros                                -> keystream/ones/random
 mac_pad_byte         0x00 (only if pre-FEC pad octets)    -> chip specific
 seg_mode             he (parse s bits round robin)        -> deparse
 seg_chunk_mult       1 (chunk 6 bits @4096-QAM)           -> 2, 4
 seg_order            ascending                            -> descending
 tone_map             forward t(k)=D(k mod N/D)+floor(kD/N) -> inverse/none
 D_TM                 242:9 484:12 996/2x996/4x996:20 per 80 MHz -> dtm_override
 pilot_mode / z       Psi[(n+m)%8]*p[n+4+N_EHT-SIG]        -> fixed
 gamma_on_data        True, 320: +---+---  -+++-+++ per 20 MHz -> False
"""

# ----------------------------------------------------------------------------- tone plans

P242 = (22, 48, 90, 116)
P484 = (10, 36, 78, 104, 144, 170, 212, 238)
P996_HE = (24, 92, 158, 226, 266, 334, 400, 468)   # HE 80 MHz 996-RU pilots (original model)
P996 = (18, 86, 152, 220, 266, 334, 400, 468)      # MEASURED on MT7996 EHT-320 (each 80 MHz subblock)

GAMMA = {20: [1], 40: [1, 1j], 80: [1, -1, -1, -1], 160: [1, -1, -1, -1, 1, -1, -1, -1],
         320: [1, -1, -1, -1, 1, -1, -1, -1, -1, 1, 1, 1, -1, 1, 1, 1]}


def _ru(center, lo, hi, pil):
    tones = [center + k for k in list(range(-hi, -lo + 1)) + list(range(lo, hi + 1))]
    pilots = sorted(center + s * q for q in pil for s in (-1, 1))
    ps = set(pilots)
    return np.array([t for t in tones if t not in ps]), np.array(pilots)


@dataclass
class Band:
    bw: int
    nfft: int
    blocks: list          # [(data_tones, pilot_tones)] ascending frequency, one per 80 MHz subblock
    dtm: int
    nsd_short: int

    @property
    def data_tones(self):
        return np.concatenate([b[0] for b in self.blocks])

    @property
    def pilot_tones(self):
        return np.concatenate([b[1] for b in self.blocks])

    @property
    def nsd(self):
        return sum(len(b[0]) for b in self.blocks)

    @property
    def nsp(self):
        return sum(len(b[1]) for b in self.blocks)


def band(p: EHTParams) -> Band:
    bw = p.bw
    P996 = globals()['P996'] if p.pilots_996 == 'measured' else P996_HE
    if bw == 20:
        b = Band(20, 256, [_ru(0, 2, 122, P242)], 9, 60)
    elif bw == 40:
        b = Band(40, 512, [_ru(0, 3, 244, P484)], 12, 120)
    elif bw == 80:
        b = Band(80, 1024, [_ru(0, 3, 500, P996)], 20, 240)
    elif bw == 160:
        b = Band(160, 2048, [_ru(c, 3, 500, P996) for c in (-512, 512)], 20, 492)
    elif bw == 320:
        b = Band(320, 4096, [_ru(c, 3, 500, P996) for c in (-1536, -512, 512, 1536)], 20,
                 p.nsd_short_4x996)
    else:
        raise ValueError(bw)
    if p.dtm_override:
        b.dtm = p.dtm_override
    return b

# ----------------------------------------------------------------------------- bits

def bytes_to_bits(data, order='lsb'):
    a = np.frombuffer(bytes(data), np.uint8)
    return np.unpackbits(a, bitorder='little' if order == 'lsb' else 'big')


def bits_to_bytes(bits, order='lsb'):
    return np.packbits(np.asarray(bits, np.uint8), bitorder='little' if order == 'lsb' else 'big').tobytes()

# ----------------------------------------------------------------------------- scrambler

SCRAMBLERS = {'eht11': (11, 9), 'legacy7': (7, 4)}
_period_cache = {}
_ks_index = {}


def lfsr(state, kind, length):
    """Keystream of `length` bits from LFSR state (bit i-1 = x_i)."""
    n, t = SCRAMBLERS[kind]
    key = (state, kind)
    if key not in _period_cache:
        x = [(state >> i) & 1 for i in range(n)]
        per = np.empty((1 << n) - 1, np.uint8)
        for i in range(len(per)):
            fb = x[n - 1] ^ x[t - 1]
            per[i] = fb
            x = [fb] + x[:-1]
        _period_cache[key] = per
    per = _period_cache[key]
    if state == 0:
        return np.zeros(length, np.uint8)
    return np.resize(per, length)


def state_from_keystream(bits, kind='eht11'):
    """LFSR state whose first n outputs equal `bits` (n = register length)."""
    n, _ = SCRAMBLERS[kind]
    if kind not in _ks_index:
        _ks_index[kind] = {tuple(lfsr(s, kind, n)): s for s in range(1 << n)}
    return _ks_index[kind][tuple(int(b) for b in bits[:n])]


def seed7_to_state(seed7):
    """MT7996 TXFD_7 SCSEED (7 bits) -> 11-bit LFSR state (bit i-1 = x_i).  ONE data point (0x5d -> 0x5df):
    x1..x4 = 1, x5..x11 = SCSEED b0..b6.  Unverified for other seeds."""
    return ((seed7 & 0x7f) << 4) | 0xf


def keystream(p: EHTParams, length):
    st = p.scrambler_state
    if p.scrambler_keystream is not None:
        st = state_from_keystream(p.scrambler_keystream, p.scrambler)
    return lfsr(st, p.scrambler, length)


def pilot_polarity():
    """p_0..p_126 of 17.3.5.10: legacy scrambler, all-ones state, 0 -> +1, 1 -> -1."""
    return 1 - 2 * lfsr(0x7f, 'legacy7', 127).astype(int)

# ----------------------------------------------------------------------------- LDPC

def gf2_inv(A):
    n = A.shape[0]
    M = np.concatenate([A.astype(bool), np.eye(n, dtype=bool)], axis=1)
    for c in range(n):
        r = c + np.flatnonzero(M[c:, c])[0]
        if r != c:
            M[[c, r]] = M[[r, c]]
        rows = np.flatnonzero(M[:, c])
        rows = rows[rows != c]
        M[rows] ^= M[c]
    return M[:, n:].astype(np.uint8)


class LDPC:
    _cache = {}

    @classmethod
    def get(cls, n, rate):
        if (n, rate) not in cls._cache:
            cls._cache[(n, rate)] = cls(n, rate)
        return cls._cache[(n, rate)]

    def __init__(self, n, rate):
        proto = np.array(PROTO[(n, rate)])
        Z = n // 24
        mb = proto.shape[0]
        H = np.zeros((mb * Z, n), np.uint8)
        r = np.arange(Z)
        for i in range(mb):
            for j in range(24):
                s = proto[i, j]
                if s >= 0:
                    H[i * Z + r, j * Z + (r + s) % Z] = 1
        self.n, self.Z, self.H = n, Z, H
        self.m = mb * Z
        self.k = n - self.m
        H1, H2 = H[:, :self.k], H[:, self.k:]
        self.P = ((gf2_inv(H2).astype(np.int64) @ H1) % 2).T.astype(np.uint8)  # k x m
        self.rows = [np.flatnonzero(H[i]) for i in range(self.m)]

    def encode(self, U):
        U = np.atleast_2d(U).astype(np.uint8)
        par = (U.astype(np.int32) @ self.P) % 2
        return np.concatenate([U, par.astype(np.uint8)], axis=1)

    def syndrome(self, C):
        return (np.atleast_2d(C).astype(np.int32) @ self.H.T.astype(np.int32)) % 2


def _ceil(x):
    return -((-x.numerator) // x.denominator) if isinstance(x, Fr) else math.ceil(x)


def ldpc_codeword_params(npld, navbits, R):
    """19.3.11.7.5 steps b-d (Table 19-16)."""
    if navbits <= 648:
        ncw, L = 1, (1296 if navbits >= npld + 912 * (1 - R) else 648)
    elif navbits <= 1296:
        ncw, L = 1, (1944 if navbits >= npld + 1464 * (1 - R) else 1296)
    elif navbits <= 1944:
        ncw, L = 1, 1944
    elif navbits <= 2592:
        ncw, L = 2, (1944 if navbits >= npld + 2916 * (1 - R) else 1296)
    else:
        ncw, L = _ceil(Fr(npld) / (1944 * R)), 1944
    nshrt = max(0, int(ncw * L * R) - npld)
    npunc = max(0, ncw * L - navbits - nshrt)
    extra = (npunc > Fr(1, 10) * ncw * L * (1 - R) and nshrt < Fr(12, 10) * npunc * R / (1 - R)) \
        or npunc > Fr(3, 10) * ncw * L * (1 - R)
    return dict(ncw=ncw, L=L, nshrt=nshrt, npunc=npunc, extra_needed=bool(extra))


def pe_duration(nominal, a):
    """T_PE (us) from nominal packet padding and a (HE Table 27-46, EHT 20 us row assumed)."""
    tab = {0: [0, 0, 0, 0], 8: [0, 0, 4, 8], 16: [4, 8, 12, 16], 20: [8, 12, 16, 20]}
    return tab[nominal][a - 1]


def plan(psdu_len, p: EHTParams):
    """All DATA-field numbers for a PSDU of psdu_len octets (APEP_LENGTH = PSDU length, SU, m_STBC=1)."""
    nbpscs, rs = MCS[p.mcs]
    R = Fr(rs)
    b = band(p)
    nsd = b.nsd
    ncbps = nsd * nbpscs
    ndbps = ncbps * R
    ncbps_s = b.nsd_short * nbpscs
    ndbps_s = ncbps_s * R
    # N_DBPS = floor(N_CBPS * R): non-integer only for 996-RU-based BWs at MCS 9/11 (HE tables give
    # e.g. 6533 / 8166 at 80 MHz).  ASSUMPTION: same floor for N_DBPS,short (integer in all cases here).
    ndbps, ndbps_s = int(ndbps), int(ndbps_s)
    nbits = 8 * psdu_len + 16                      # N_service = 16, N_tail = 0 (LDPC)
    nsym_init = _ceil(Fr(nbits, ndbps))
    nexcess = nbits % ndbps
    a_init = 4 if nexcess == 0 else min(_ceil(Fr(nexcess, ndbps_s)), 4)
    ndbps_last_init = a_init * ndbps_s if a_init < 4 else ndbps
    ncbps_last_init = a_init * ncbps_s if a_init < 4 else ncbps
    npld = (nsym_init - 1) * ndbps + ndbps_last_init
    navbits = (nsym_init - 1) * ncbps + ncbps_last_init
    lp = ldpc_codeword_params(npld, navbits, R)
    extra = lp['extra_needed'] if p.ldpc_extra == 'auto' else (p.ldpc_extra == 'force')
    if extra:
        if a_init == 4:
            nsym, a = nsym_init + 1, 1
        else:
            nsym, a = nsym_init, a_init + 1
        navbits += (ncbps - 3 * ncbps_s) if a_init == 3 else ncbps_s
        lp['npunc'] = max(0, lp['ncw'] * lp['L'] - navbits - lp['nshrt'])
    else:
        nsym, a = nsym_init, a_init
    nrep = max(0, int(navbits - lp['ncw'] * lp['L'] * (1 - R) - npld))
    ncbps_last = a * ncbps_s if a < 4 else ncbps
    npad_post = ncbps - ncbps_last
    assert nsym * ncbps - navbits == npad_post
    t_sym = 12.8 + p.gi_us
    return dict(psdu_len=psdu_len, nbpscs=nbpscs, R=R, rate=rs, nsd=nsd, nsp=b.nsp, ncbps=ncbps,
                ndbps=ndbps, ncbps_short=ncbps_s, ndbps_short=ndbps_s, nexcess=nexcess,
                nsym_init=nsym_init, a_init=a_init, npld=npld, navbits=navbits, extra=extra,
                nsym=nsym, a=a, nrep=nrep, npad_pre=npld - nbits, npad_post=npad_post,
                t_data_us=nsym * t_sym, t_pe_us=pe_duration(p.nominal_pe_us, a), **lp)


def _dist(total, ncw, first):
    q, r = divmod(total, ncw)
    v = np.full(ncw, q, int)
    if r:
        if first:
            v[:r] += 1
        else:
            v[ncw - r:] += 1
    return v


def ldpc_maps(pl, p: EHTParams):
    """Codeword layout.  Returns
       info_cw, info_pos : for each of the N_pld info bits, its codeword and position
       tx_cw, tx_pos     : for each of the N_avbits transmitted coded bits, its codeword and position
       shr, pun, rep     : per-codeword shortening / puncturing / repetition counts"""
    ncw, L = pl['ncw'], pl['L']
    k = int(L * pl['R'])
    shr = _dist(pl['nshrt'], ncw, p.extra_bits_first)
    pun = _dist(pl['npunc'], ncw, p.extra_bits_first)
    rep = _dist(pl['nrep'], ncw, p.extra_bits_first)
    icw, ipos, tcw, tpos = [], [], [], []
    for i in range(ncw):
        ki = k - shr[i]
        icw.append(np.full(ki, i))
        ipos.append(np.arange(ki))
        base = np.concatenate([np.arange(ki), np.arange(k, L - pun[i])])
        seq = np.concatenate([base, np.resize(base, rep[i])]) if rep[i] else base
        tcw.append(np.full(len(seq), i))
        tpos.append(seq)
    icw, ipos = np.concatenate(icw), np.concatenate(ipos)
    tcw, tpos = np.concatenate(tcw), np.concatenate(tpos)
    assert len(icw) == pl['npld'] and len(tcw) == pl['navbits'], (len(icw), len(tcw), pl)
    return dict(info_cw=icw, info_pos=ipos, tx_cw=tcw, tx_pos=tpos, shr=shr, pun=pun, rep=rep, k=k)

# ----------------------------------------------------------------------------- symbol layout

def tone_map_perm(N, D, mode):
    k = np.arange(N)
    t = D * (k % (N // D)) + (k * D) // N
    assert len(set(t.tolist())) == N
    if mode == 'forward':
        return t
    if mode == 'inverse':
        inv = np.empty(N, int)
        inv[t] = k
        return inv
    return k


def symbol_layout(p: EHTParams):
    """For the N_CBPS coded bits of one symbol (after the stream parser, 1 SS): the data-tone slot
    (index into band(p).data_tones, ascending frequency) and the bit position inside the point."""
    b = band(p)
    nb = MCS[p.mcs][0]
    sizes = [len(x[0]) for x in b.blocks]
    offs = np.cumsum([0] + sizes[:-1])
    L = len(sizes)
    order = list(range(L)) if p.seg_order == 'ascending' else list(range(L))[::-1]
    ncbps = sum(sizes) * nb
    m = np.arange(ncbps)
    blk = np.zeros(ncbps, int)
    loc = np.zeros(ncbps, int)
    if L == 1:
        loc[:] = m
    elif p.seg_mode == 'he':
        assert len(set(sizes)) == 1
        c = max(1, nb // 2) * p.seg_chunk_mult
        per = sizes[0] * nb
        assert per % c == 0
        for li, bi in enumerate(order):
            kk = np.arange(per)
            gm = L * c * (kk // c) + li * c + (kk % c)
            blk[gm] = bi
            loc[gm] = kk
    elif p.seg_mode == 'deparse':
        q, bit = m // nb, m % nb
        li = q // sizes[0]
        blk[:] = np.array(order)[li]
        loc[:] = (q % sizes[0]) * nb + bit
    else:
        raise ValueError(p.seg_mode)
    slot = np.zeros(ncbps, int)
    for bi in range(L):
        sel = blk == bi
        q = loc[sel] // nb
        perm = tone_map_perm(sizes[bi], b.dtm, p.tone_map)
        slot[sel] = offs[bi] + perm[q]
    bitpos = loc % nb
    # sanity: every (slot, bitpos) exactly once
    assert len(set((slot * nb + bitpos).tolist())) == ncbps
    return slot, bitpos

# ----------------------------------------------------------------------------- constellation

def kmod(nb):
    return 1.0 if nb == 1 else 1 / math.sqrt(2 * ((1 << nb) - 1) / 3)


def _gray_decode(g):
    g = g.copy()
    s = 1
    while s < 32:
        g ^= g >> s
        s <<= 1
    return g


def axis_levels(bits, msb_first=True):
    """bits (..., m) -> odd integer level in [-(2^m-1), 2^m-1] (Gray, 802.11 style)."""
    m = bits.shape[-1]
    w = (1 << np.arange(m - 1, -1, -1)) if msb_first else (1 << np.arange(m))
    g = (bits.astype(np.int64) * w).sum(-1)
    return 2 * _gray_decode(g) - ((1 << m) - 1)


def level_bits(level, m, msb_first=True):
    idx = (np.asarray(level, np.int64) + (1 << m) - 1) // 2
    g = idx ^ (idx >> 1)
    sh = np.arange(m - 1, -1, -1) if msb_first else np.arange(m)
    return ((g[..., None] >> sh) & 1).astype(np.uint8)


def map_points(labels, p: EHTParams):
    """labels (..., N_BPSCS) -> complex constellation points (normalised, average power 1)."""
    nb = labels.shape[-1]
    if nb == 1:
        return (2.0 * labels[..., 0] - 1).astype(complex)
    h = nb // 2
    a, b2 = labels[..., :h], labels[..., h:]
    if p.mapper_iq == 'QI':
        a, b2 = b2, a
    return kmod(nb) * (axis_levels(a, p.mapper_msb_first) + 1j * axis_levels(b2, p.mapper_msb_first))


def demap_points(pts, nb, p: EHTParams):
    if nb == 1:
        return (pts.real > 0).astype(np.uint8)[..., None]
    h = nb // 2
    top = (1 << h) - 1

    def lv(x):
        v = 2 * np.floor((x / kmod(nb) + top) / 2 + 0.5) - top
        return np.clip(v, -top, top).astype(np.int64)
    a = level_bits(lv(pts.real), h, p.mapper_msb_first)
    b2 = level_bits(lv(pts.imag), h, p.mapper_msb_first)
    if p.mapper_iq == 'QI':
        a, b2 = b2, a
    return np.concatenate([a, b2], axis=-1)

# ----------------------------------------------------------------------------- pilots, OFDM

PSI8 = np.array([1, 1, 1, -1, -1, 1, 1, 1])


def pilot_values(p: EHTParams, nsym):
    b = band(p)
    pp = pilot_polarity()
    z = p.pilot_z if p.pilot_z is not None else 4 + p.n_eht_sig
    out = np.zeros((nsym, b.nsp))
    for n in range(nsym):
        vals = []
        for _, pil in b.blocks:
            mm = np.arange(len(pil))
            vals.append(PSI8[(n + mm) % 8] if p.pilot_mode == 'rotate8' else PSI8[mm % 8])
        out[n] = np.concatenate(vals) * pp[(n + z) % 127]
    return out


def gamma_vec(p: EHTParams):
    b = band(p)
    k = np.arange(-b.nfft // 2, b.nfft // 2)
    g = np.array(GAMMA[p.bw])
    return g[(k + b.nfft // 2) // 256] if p.gamma_on_data else np.ones(b.nfft)


def ofdm(X, p: EHTParams):
    """X (nsym, nfft) centred (index k + nfft/2) -> complex baseband at bw MS/s with GI."""
    b = band(p)
    ntone = b.nsd + b.nsp
    x = np.fft.ifft(np.fft.ifftshift(X * gamma_vec(p), axes=1), axis=1) * b.nfft / math.sqrt(ntone)
    ngi = int(round(p.gi_us * p.bw))
    return np.concatenate([x[:, -ngi:], x], axis=1).reshape(-1)

# ----------------------------------------------------------------------------- MPDU helpers

def default_header():
    """26-byte QoS Data header placeholder (FC 0x88 0x00, dur 0, A1=bcast, A2=A3=02:00:00:00:00:01,
    SeqCtl 0, QoS 0).  Replace it with the bytes the chip actually puts on air."""
    return bytes([0x88, 0x00, 0, 0]) + b'\xff' * 6 + bytes([2, 0, 0, 0, 0, 1]) * 2 + bytes(4)


def mpdu(header, body):
    """MPDU = header + body + FCS (CRC-32, little-endian octets: what the hardware appends)."""
    m = bytes(header) + bytes(body)
    return m + zlib.crc32(m).to_bytes(4, 'little')

# ----------------------------------------------------------------------------- encoder

def info_stream(psdu, pl, p: EHTParams):
    """SERVICE + PSDU + pre-FEC pad, unscrambled and scrambled (N_pld bits each)."""
    bits = np.zeros(pl['npld'], np.uint8)
    pb = bytes_to_bits(psdu, p.byte_bit_order)
    bits[16:16 + len(pb)] = pb
    npad = pl['npad_pre']
    nmac = npad // 8
    if nmac:
        bits[16 + len(pb):16 + len(pb) + 8 * nmac] = bytes_to_bits(bytes([p.mac_pad_byte]) * nmac,
                                                                    p.byte_bit_order)
    if p.phy_pad_bits is not None:
        nphy = npad - 8 * nmac
        bits[pl['npld'] - nphy:] = np.asarray(p.phy_pad_bits, np.uint8)[:nphy]
    ks = keystream(p, pl['npld'] + pl['npad_post'] + 1)
    return bits, bits ^ ks[:pl['npld']], ks


def encode(psdu, p: EHTParams = EHTParams()):
    psdu = bytes(psdu)
    pl = plan(len(psdu), p)
    b = band(p)
    nb = pl['nbpscs']
    raw, scr, ks = info_stream(psdu, pl, p)
    mp = ldpc_maps(pl, p)
    code = LDPC.get(pl['L'], pl['rate'])
    U = np.zeros((pl['ncw'], mp['k']), np.uint8)
    U[mp['info_cw'], mp['info_pos']] = scr
    C = code.encode(U)
    tx = C[mp['tx_cw'], mp['tx_pos']]
    npost = pl['npad_post']
    if p.post_fec_pad in ('zeros', 'null'):
        post = np.zeros(npost, np.uint8)
    elif p.post_fec_pad == 'ones':
        post = np.ones(npost, np.uint8)
    elif p.post_fec_pad == 'keystream':
        post = keystream(p, pl['npld'] + npost)[pl['npld']:]
    else:
        post = np.random.default_rng(p.seed_rng).integers(0, 2, npost).astype(np.uint8)
    coded = np.concatenate([tx, post]).reshape(pl['nsym'], pl['ncbps'])
    slot, bitpos = symbol_layout(p)
    labels = np.zeros((pl['nsym'], b.nsd, nb), np.uint8)
    labels[:, slot, bitpos] = coded
    pts = map_points(labels, p)
    if p.post_fec_pad == 'null' and npost:
        # MEASURED on MT7996: subcarriers that carry only post-FEC padding bits are not driven
        isreal = np.ones(pl['nsym'] * pl['ncbps'], bool); isreal[pl['navbits']:] = False
        lv = np.zeros((pl['nsym'], b.nsd, nb), bool)
        lv[:, slot, bitpos] = isreal.reshape(pl['nsym'], -1)
        live = lv.any(-1)                       # a tone is driven if any of its bits is a real coded bit
        pts = np.where(live, pts, 0)
    X = np.zeros((pl['nsym'], b.nfft), complex)
    X[:, b.data_tones + b.nfft // 2] = pts
    X[:, b.pilot_tones + b.nfft // 2] = pilot_values(p, pl['nsym'])
    x = ofdm(X, p)
    return dict(plan=pl, info_raw=raw, info_scr=scr, keystream=ks, codewords=C, ldpc_maps=mp,
                coded=coded, labels=labels, points=pts, X=X, x=x, slot=slot, bitpos=bitpos)


def decode(X, psdu_len, p: EHTParams = EHTParams()):
    """Hard-decision inverse (noise free): grid -> PSDU.  Checks every codeword's transmitted parity
    against a re-encode of its systematic part, the repetitions, and the SERVICE zeros."""
    pl = plan(psdu_len, p)
    b = band(p)
    nb = pl['nbpscs']
    labels = demap_points(X[:, b.data_tones + b.nfft // 2], nb, p)
    slot, bitpos = symbol_layout(p)
    coded = labels[:, slot, bitpos].reshape(-1)
    mp = ldpc_maps(pl, p)
    tx = coded[:pl['navbits']]
    code = LDPC.get(pl['L'], pl['rate'])
    U = np.zeros((pl['ncw'], mp['k']), np.uint8)
    # systematic bits: first occurrence of each info position
    is_info = mp['tx_pos'] < mp['k']
    U[mp['tx_cw'][is_info], mp['tx_pos'][is_info]] = tx[is_info]
    C = code.encode(U)
    ok_cw = np.ones(pl['ncw'], bool)
    bad = C[mp['tx_cw'], mp['tx_pos']] != tx
    np.logical_and.at(ok_cw, mp['tx_cw'][bad], False)
    scr = U[mp['info_cw'], mp['info_pos']]
    ks = keystream(p, pl['npld'])
    raw = scr ^ ks
    psdu = bits_to_bytes(raw[16:16 + 8 * psdu_len], p.byte_bit_order)
    return dict(psdu=psdu, service_ok=not raw[:16].any(), codewords_ok=ok_cw,
                syndrome_zero=not code.syndrome(C).any(), labels=labels)


if __name__ == '__main__':
    import sys
    p = EHTParams()
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 4900 * 2 - 2
    pl = plan(n, p)
    print({k: (str(v) if isinstance(v, Fr) else v) for k, v in pl.items()})
    out = encode(np.random.default_rng(0).integers(0, 256, n, dtype=np.uint8).tobytes(), p)
    print('samples', out['x'].shape, 'power', np.mean(abs(out['x']) ** 2))
    print(ASSUMPTIONS)
