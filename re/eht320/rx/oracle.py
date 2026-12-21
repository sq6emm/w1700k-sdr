"""oracle.py: LDPC parity checks as a layout oracle.

score(labels, psdu_len, p): labels (nsym, nsd, nb) hard bits on the model's data tones (ascending).
Returns per-codeword fraction of satisfied parity rows (rows touching punctured bits are skipped)."""
import numpy as np, sys, itertools
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E


def coded_stream(labels, p):
    slot, bitpos = E.symbol_layout(p)
    return labels[:, slot, bitpos].reshape(-1)


def codewords_from_stream(coded, pl, p, soft=None):
    """-> C (ncw, n) with -1 for punctured bits (0 for shortened)."""
    mp = E.ldpc_maps(pl, p)
    code = E.LDPC.get(pl['L'], pl['rate'])
    C = -np.ones((pl['ncw'], code.n), int)
    k = mp['k']
    for i in range(pl['ncw']):
        C[i, k - mp['shr'][i]:k] = 0
    tx = coded[:pl['navbits']]
    # first copy wins (repetitions come after)
    order = np.arange(len(tx))[::-1]
    C[mp['tx_cw'][order], mp['tx_pos'][order]] = tx[order]
    return C, code, mp


def parity_score(C, code):
    out = []
    for i in range(C.shape[0]):
        ok = tot = 0
        for r in code.rows:
            v = C[i, r]
            if (v < 0).any():
                continue
            tot += 1
            ok += (v.sum() % 2) == 0
        out.append(ok / max(tot, 1))
    return np.array(out)


def score(labels, psdu_len, p):
    pl = E.plan(psdu_len, p)
    coded = coded_stream(labels, p)
    C, code, mp = codewords_from_stream(coded, pl, p)
    return parity_score(C, code), pl
