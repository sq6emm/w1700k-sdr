import numpy as np
import rxlib as R, ppdu as P
US = R.US
for tag in ['evm_lna0', 'evm_lna2', 'evm_lna4']:
    d, snaps = R.load(f'vec/vec_{tag}.npz'); pos = []; n = 0; dsym_hits = 0; nppdu = 0
    for si, t0, snr in P.good_ppdus(snaps, 25):
        x = snaps[si][t0:t0 + int(119.2 * US)]
        if len(x) < int(119.2 * US): continue
        nppdu += 1
        h = np.flatnonzero((np.abs(x.real) >= 8190 / 8191) | (np.abs(x.imag) >= 8190 / 8191)); pos += list(h / US)
    pos = np.array(pos)
    hist, e = np.histogram(pos, bins=[0, 8, 16, 24, 32, 40, 44, 51.2, 64.8, 78.4, 92, 105.6, 119.2])
    print(f'{tag}: {nppdu} PPDUs, rail samples {len(pos)}; by field [L-STF L-LTF L-SIG/RL U-SIG EHT-SIG EHT-STF EHT-LTF d0 d1 d2 d3 d4]:', hist)
    # rms per field
    x = snaps[P.good_ppdus(snaps, 25)[0][0]]
