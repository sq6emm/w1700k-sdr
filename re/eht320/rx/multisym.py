"""multisym.py: model only. For each MCS the most symbols a frame of <= 4095 B holds, and how close they come to random and chirp targets."""
import sys, numpy as np
sys.path.insert(0, 'model')
import eht_tx_fixed as E, eht_paint as Pn, eht_shape as S
from pbgen import delimiter
hdr = bytearray(bytes(np.load('vec/vec_fbufev_uc996.npz')['psdu_wo_fcs'][:26])); hdr[1] |= 8
for mcs in (3, 4, 5, 6, 7, 8, 9, 10, 11):
    p = E.EHTParams(mcs=mcs, gi_us=.8); b = E.band(p); ns = 0
    while Pn.psdu_len_for(ns+1, p)-8 <= 4095: ns += 1
    if not ns: continue
    top = 2**(E.plan(1, p)['nbpscs']//2)-1; dt = b.data_tones+2048; L = Pn.psdu_len_for(ns, p); r = np.random.default_rng(1); t = np.arange(4096)/4096; f0 = 1792; out = []
    X = {'noise': (r.normal(size=(ns, 4096))+1j*r.normal(size=(ns, 4096)))[:, dt], 'chirp': np.tile(np.fft.fftshift(np.fft.fft(np.exp(2j*np.pi*(-f0*t+f0*t*t))))[dt], (ns, 1))}
    for n, x in X.items():
        best = 9
        for q in (.6, .75, .9, .97, 1.0):
            tg = x/np.quantile(np.maximum(abs(x.real), abs(x.imag)), q)*top; z = S.shape(tg, p, header=bytes(hdr), prefix=delimiter(L-4)); y = z['points']; c = np.vdot(tg, y)/np.vdot(tg, tg); best = min(best, 10*np.log10((abs(y-c*tg)**2).sum()/(abs(c*tg)**2).sum()))
        out.append(f'{n} {best:.1f} dB')
    print(f'MCS{mcs}: {ns} symbols ({ns*12.8:.1f} us of waveform), frame {L-8} B, data tones NMSE: ', ', '.join(out), flush=True)
