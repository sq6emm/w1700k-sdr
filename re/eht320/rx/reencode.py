"""reencode.py EQ.npz SCR.npy GI: re-encode the decoded PSDU with the fixed model and compare the
model's BPSK subcarrier values with the captured (averaged, equalised) data symbols."""
import numpy as np, sys
import eht_sel as E
z = np.load(sys.argv[1]); scr = np.load(sys.argv[2]); gi = float(sys.argv[3])
p = E.EHTParams(mcs=0, gi_us=gi, scrambler_state=E.state_from_keystream(scr[:11], 'eht11'))
ks = E.lfsr(p.scrambler_state, 'eht11', len(scr))
raw = scr ^ ks
psdu = E.bits_to_bytes(raw[16:16 + 8 * 1039])
out = E.encode(psdu, p)
pl = out['plan']
print('plan: nsym', pl['nsym'], 'a', pl['a'], 'ncw', pl['ncw'], 'npld', pl['npld'], 'state 0x%03x' % p.scrambler_state)
# info bits identical except the PHY pad bits?
diff = np.flatnonzero(out['info_scr'] != scr)
print('scrambled info bits differing from capture:', diff, '(PHY pre-FEC pad bits are model-zero)')
b = E.band(p)
X = out['X']; D = z['Dm']
dt = b.data_tones + 2048; pt = b.pilot_tones + 2048
for n in range(pl['nsym']):
    agree_d = np.mean(np.sign(D[n, dt].real) == np.sign(X[n, dt].real))
    agree_p = np.mean(np.sign(D[n, pt].real) == np.sign(X[n, pt].real))
    print(f' symbol {n}: data-tone sign agreement {agree_d:.4f}, pilot agreement {agree_p:.4f}')
# last symbol: only the first N_CBPS,short coded bits are real
slot, _ = E.symbol_layout(p)
real = slot[:pl['ncbps'] - pl['npad_post']]
n = pl['nsym'] - 1
print(' last symbol, tones carrying the a=1 coded bits: agreement %.4f' % np.mean(np.sign(D[n, dt[real]].real) == np.sign(X[n, dt[real]].real)))
