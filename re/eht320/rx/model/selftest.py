"""selftest.py: checks for eht_tx.py / eht_paint.py.   python selftest.py [--quick]

VERIFIED here (independent reference or exact algebra):
  * LDPC base matrices: identical in 3 independent open-source copies (simgunz/802.11n-ldpc,
    tavildar/LDPC LDPCCode.m, YairMZ/LDPC .qc), all 12 codes.
  * every H has full rank m; encoder output satisfies H c = 0 for every codeword of every packet.
  * 300 reference codewords (YairMZ/LDPC tests, N=1944 R=3/4) reproduced bit for bit.
  * legacy scrambler (x^7+x^4+1, all-ones state) = the 127-bit sequence printed in 17.3.5.5;
    pilot polarity p_0..p_15 as in 17.3.5.10; 11-bit LFSR is maximal length (period 2047).
  * 16-QAM and 64-QAM Gray tables of 17.3.5.8; unit average power for all QAM orders.
  * encode -> hard demap -> decode round trip, every BW x MCS, several lengths (a = 1..4, LDPC extra
    symbol, repetition, puncturing, shortening), parameter variants.
NOT verified (no published EHT test vector was available): everything listed in eht_tx.ASSUMPTIONS.
"""
import re
import sys
import numpy as np

import eht_tx_fixed as E
from ldpc_matrices import PROTO

import os
REF = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'ehtmodel', 'ref')
QUICK = '--quick' in sys.argv
FAIL = []


def check(name, cond, info=''):
    print(('PASS ' if cond else 'FAIL ') + name + (('  ' + str(info)) if info else ''))
    if not cond:
        FAIL.append(name)


def gf2_rank(A):
    A = A.astype(bool).copy()
    r = 0
    for c in range(A.shape[1]):
        piv = np.flatnonzero(A[r:, c])
        if len(piv) == 0:
            continue
        i = r + piv[0]
        A[[r, i]] = A[[i, r]]
        rows = np.flatnonzero(A[:, c])
        rows = rows[rows != r]
        A[rows] ^= A[r]
        r += 1
        if r == A.shape[0]:
            break
    return r


def matrices():
    txt = open(REF + '/tavildar_LDPCCode.m').read()
    for (n, rate), M in PROTO.items():
        tag = rate.replace('/', '_')
        m = re.search(r'H_%d_%s\s*=\s*\.*\s*\[(.*?)\]' % (n, tag), txt, re.S)
        rows = [[int(v) for v in r.split()] for r in m.group(1).replace('...', '').split(';') if r.strip()]
        qc = [l.split() for l in open(REF + '/yairmz/N%d_R%s.qc' % (n, rate.replace('/', ''))) if l.strip()][1:]
        qc = [[int(v) for v in r] for r in qc]
        check(f'proto {n} {rate} == tavildar == YairMZ', rows == M and qc == M)
        c = E.LDPC.get(n, rate)
        check(f'rank H {n} {rate} = {c.m}', gf2_rank(c.H) == c.m)
        U = np.random.default_rng(n).integers(0, 2, (20, c.k))
        check(f'H c = 0 random {n} {rate}', not c.syndrome(c.encode(U)).any())
    info = np.array(open(REF + '/yairmz/info_bits_N1944_R34.csv').read().strip().split(','), int)
    enc = np.array(open(REF + '/yairmz/encoded_N1944_R34.csv').read().strip().split(','), int)
    c = E.LDPC.get(1944, '3/4')
    U = info.reshape(-1, c.k)
    check(f'KAT YairMZ N1944 R3/4 ({len(U)} codewords)', np.array_equal(c.encode(U).reshape(-1), enc))


def scrambler():
    ref = ('00001110 11110010 11001001 00000010 00100110 00101110 10110110 00001100 11010100 '
           '11100111 10110100 00101010 11111010 01010001 10111000 1111111').replace(' ', '')
    got = ''.join(map(str, E.lfsr(0x7f, 'legacy7', 127)))
    check('legacy scrambler all-ones = 17.3.5.5 sequence', got == ref, got[:24])
    pp = E.pilot_polarity()
    check('pilot polarity p0..15', list(pp[:16]) == [1, 1, 1, 1, -1, -1, -1, 1, -1, -1, -1, -1, 1, 1, -1, 1])
    s = E.lfsr(1, 'eht11', 4094)
    per = next(t for t in range(1, 4095) if np.array_equal(s[:4094 - t], s[t:]))
    check('eht11 LFSR period 2047', per == 2047, per)
    for st in (1, 0x5a5, 0x7ff):
        ks = E.lfsr(st, 'eht11', 11)
        check(f'state_from_keystream eht11 {st:#x}', E.state_from_keystream(ks, 'eht11') == st)


def qam():
    p = E.EHTParams()
    l16 = E.axis_levels(np.array([[0, 0], [0, 1], [1, 1], [1, 0]]))
    check('16-QAM axis 00,01,11,10 = -3,-1,1,3', list(l16) == [-3, -1, 1, 3])
    b64 = np.array([[int(c) for c in s] for s in '000 001 011 010 110 111 101 100'.split()])
    check('64-QAM axis table', list(E.axis_levels(b64)) == [-7, -5, -3, -1, 1, 3, 5, 7])
    for nb in (1, 2, 4, 6, 8, 10, 12):
        lab = np.array(np.unravel_index(np.arange(1 << nb), [2] * nb)).T.astype(np.uint8)
        pts = E.map_points(lab, p)
        ok_p = abs(np.mean(abs(pts) ** 2) - 1) < 1e-12
        ok_i = np.array_equal(E.demap_points(pts, nb, p), lab)
        check(f'QAM {1 << nb}: unit power, demap inverse', ok_p and ok_i)


def roundtrips():
    rng = np.random.default_rng(7)
    seen = {'a': set(), 'extra': 0, 'rep': 0, 'punc': 0, 'L': set()}
    bws = (20, 40, 80, 160, 320)
    mcss = (0, 5, 13) if QUICK else range(14)
    variants = [{}, dict(seg_mode='deparse'), dict(tone_map='inverse', seg_chunk_mult=2),
                dict(scrambler='legacy7', scrambler_state=0x5d, extra_bits_first=False,
                     mapper_msb_first=False, post_fec_pad='keystream', gi_us=3.2)]
    for bw in bws:
        for mcs in mcss:
            p0 = E.EHTParams(bw=bw, mcs=mcs, scrambler_state=0x2a7)
            nd = E.plan(1, p0)['ndbps']
            lens = sorted({1, 40, max(1, nd // 8 - 2), nd // 8 + 300, (3 * nd) // 16, 2 * nd // 8 - 2})
            if bw == 320 and mcs == 13:
                lens = lens[:4]
            for L in lens:
                for vi, v in enumerate(variants if (L == lens[1]) else variants[:1]):
                    p = E.EHTParams(**{**dict(bw=bw, mcs=mcs, scrambler_state=0x2a7), **v})
                    psdu = rng.integers(0, 256, L, dtype=np.uint8).tobytes()
                    out = E.encode(psdu, p)
                    pl = out['plan']
                    seen['a'].add(pl['a']); seen['L'].add(pl['L'])
                    seen['extra'] += pl['extra']; seen['rep'] += pl['nrep'] > 0; seen['punc'] += pl['npunc'] > 0
                    syn = E.LDPC.get(pl['L'], pl['rate']).syndrome(out['codewords']).any()
                    d = E.decode(out['X'], L, p)
                    ok = (not syn) and d['psdu'] == psdu and d['service_ok'] and d['codewords_ok'].all()
                    if not ok or (L == lens[1] and vi == 0):
                        check(f'roundtrip bw{bw} mcs{mcs} len{L} var{vi} (ncw {pl["ncw"]} L{pl["L"]} '
                              f'a{pl["a"]} shrt{pl["nshrt"]} punc{pl["npunc"]} rep{pl["nrep"]} '
                              f'extra{int(pl["extra"])})', ok)
                    elif not ok:
                        FAIL.append('rt')
    check('coverage: a in {1..4}, LDPC lengths, extra symbol, repetition, puncturing',
          seen['a'] == {1, 2, 3, 4} and seen['L'] == {648, 1296, 1944} and seen['extra'] and seen['rep']
          and seen['punc'], seen)


def tables():
    p = E.EHTParams()
    b = E.band(p)
    check('320 MHz 4x996: N_SD 3920, N_SP 64, NFFT 4096', (b.nsd, b.nsp, b.nfft) == (3920, 64, 4096))
    dt = b.data_tones
    check('320 data tones span [-2036,-12]u[12,2036], none in DC/gaps',
          dt.min() == -2036 and dt.max() == 2036 and not np.isin(np.r_[-11:12, -1535:-1534, 1034:1036], dt).any())
    pl = E.plan(9798, p)
    check('MCS13 320: N_CBPS 47040, N_DBPS 39200', (pl['ncbps'], pl['ndbps']) == (47040, 39200))
    x = E.encode(bytes(100), E.EHTParams(gi_us=1.6))['x']
    check('symbol length 4096+512 samples at GI 1.6', len(x) % 4608 == 0)


if __name__ == '__main__':
    matrices()
    scrambler()
    qam()
    tables()
    roundtrips()
    try:
        import eht_paint
        eht_paint.selftest(check)
    except ImportError:
        print('eht_paint not present')
    print('\n%d FAIL' % len(FAIL), FAIL[:10])
