"""wavegen.py [MCS]: bodies whose single EHT-320 data symbol approximates arbitrary 320 MS/s waveforms (12.8 us = 4096 samples)."""
import sys, zlib, numpy as np
sys.path.insert(0, 'model')
import eht_tx_fixed as E, eht_paint as Pn, eht_shape as S
from pbgen import delimiter
mcs = int(sys.argv[1]) if len(sys.argv) > 1 else 10
p = E.EHTParams(mcs=mcs, gi_us=.8); b = E.band(p); dt = b.data_tones+2048; h = E.plan(1, p)['nbpscs']//2; top = 2**h-1; N = 4096; t = np.arange(N)/N
F = lambda x: np.fft.fftshift(np.fft.fft(x))/64; I = lambda X: np.fft.ifft(np.fft.ifftshift(X))*64
def qpsk(sps_num=8, sps_den=5, seed=7):            # 200 Msym/s circular RRC-ish (roll-off .25) QPSK
    ns = N*sps_den//sps_num; a = np.exp(1j*(np.pi/4+np.pi/2*np.random.default_rng(seed).integers(0, 4, ns))); f = np.abs(np.arange(N)-N/2)/(ns/2); al = .25
    g = np.where(f < 1-al, 1, np.where(f > 1+al, 0, np.cos(np.pi/4*(np.clip(f, 1-al, 1+al)-1+al)/al))); return I(np.tile(np.fft.fftshift(np.fft.fft(a)), 3)[(np.arange(N)-N//2+ns//2) % ns]*g), ns
q, ns = qpsk(); f0 = 140e6*12.8e-6
T = {'chirp': np.exp(2j*np.pi*(-f0*t+f0*t*t)), 'qpsk200': q, 'noise': None}
r_ = np.random.default_rng(3); T['noise'] = r_.normal(size=N)+1j*r_.normal(size=N)
hdr = bytes(np.load('vec/vec_fbufev_uc996.npz')['psdu_wo_fcs'][:26]); air = bytearray(hdr); air[1] |= 8; L = Pn.psdu_len_for(1, p); pre = delimiter(L-4)
print('MCS', mcs, 'frame', L-8, 'B')
for n, x in T.items():
    X = F(x); best = None
    for clip in (1.0, .9, .8, .7, .6, .5):                 # scale: how much of the axis range the largest points use
        tg = X[dt]/np.quantile(np.maximum(abs(X[dt].real), abs(X[dt].imag)), min(1, .9+clip/10))*top*(1 if clip > .5 else .8)
        r = S.shape(tg, p, header=bytes(air), prefix=pre); c = np.vdot(tg, r['points'][0])/np.vdot(tg, tg); e = 10*np.log10((abs(r['points'][0]-c*tg)**2).sum()/(abs(c*tg)**2).sum())
        if best is None or e < best[0]: best = (e, clip, r, tg)
    e, clip, r, tg = best; mp = bytes(air)+bytes(r['body']); assert pre+mp+zlib.crc32(mp).to_bytes(4, 'little') == bytes(r['psdu']); assert L-8 == 26+len(r['body'])
    Xa = r['enc']['X'][0]; xa = I(Xa); c = np.vdot(x, xa)/np.vdot(x, x); et = 10*np.log10((abs(xa-c*x)**2).sum()/(abs(c*x)**2).sum())
    print(f'  {n:8s} data tones NMSE {e:6.1f} dB   whole time waveform NMSE {et:6.1f} dB (pilots, DC gap and band edge included)  PAPR target {10*np.log10((abs(x)**2).max()/(abs(x)**2).mean()):.1f} sent {10*np.log10((abs(xa)**2).max()/(abs(xa)**2).mean()):.1f} dB  inconsistent {r["inconsistent"]}', flush=True)
    open(f'out/wv{mcs}_{n}.bin', 'wb').write(bytes(r['body'])); np.savez(f'out/wv{mcs}_{n}.npz', x=x, X=Xa, xa=xa, ns=ns)
