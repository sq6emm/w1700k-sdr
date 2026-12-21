import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
scr = np.load(sys.argv[1])
ks = E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
raw = scr ^ ks
pats = {'SQ6EM': bytes.fromhex('02535136454d'), 'peer': bytes.fromhex('00112201 02f3'.replace(' ', '')), 'bcast': b'\xff' * 6,
        'count': bytes(range(16, 28)), 'snap': bytes.fromhex('aaaa03000000')}
for name, pt in pats.items():
    for order in ('lsb', 'msb'):
        e = E.bytes_to_bits(pt, order)
        best = (0, None)
        for off in range(0, len(raw) - len(e)):
            a = np.mean(raw[off:off + len(e)] == e)
            if a > best[0]: best = (a, off)
        print(name, order, 'best agreement %.3f at bit %d (byte %.2f of PSDU)' % (best[0], best[1], (best[1] - 16) / 8))
