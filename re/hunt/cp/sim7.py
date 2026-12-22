# what a hypothetical GI would buy (ideal points, noise target, LS), and boundary jumps
from cplib import *
rng = np.random.default_rng(9)
for nf, g, name in ((4096, 256, 'EHT/HE 0.8 us of 13.6'), (4096, 128, 'EHT hypothetical 0.4 us'), (4096, 512, 'EHT/HE 1.6'), (4096, 1024, 'EHT/HE 3.2'), (1024, 128, 'HT/VHT 0.4 of 3.6'), (1024, 256, 'HT/VHT/legacy 0.8 of 4.0'), (4096, 0, 'no CP')):
    s = nf+g; n = 60*s; x = bl(rng, n, 306e6).reshape(-1, s); y = x.copy()
    if g: a = (x[:, :g]+x[:, -g:])/2; y[:, :g] = a; y[:, -g:] = a; w = x.copy(); w[:, :g] = x[:, -g:]
    else: w = x
    print(f'{name:28s} CP share {100*g/s:5.1f} %: body-copy {nm(w.ravel(), x.ravel()):6.1f}  LS {nm(y.ravel(), x.ravel()):6.1f} dB')
# boundary jumps for a narrow (oversampled) signal: rms step at the joins, relative to the rms sample-to-sample step of the signal
n = 200*S; x = bl(rng, n, 5e6); X = x.reshape(-1, S); d0 = np.sqrt((abs(np.diff(x))**2).mean()); f = np.fft.fftfreq(n, 1/FS)
r = np.arange(G)/G
for name, w in (('copy of the body (w=0)', np.zeros(G)), ('CP right, tail sacrificed (w=1)', np.ones(G)), ('least squares (w=1/2)', np.full(G, .5)), ('linear crossfade 0->1', r), ('linear crossfade 1->0', 1-r), ('raised-cosine 0->1->0 (hann)', np.hanning(G))):
    v = w*X[:, :G]+(1-w)*X[:, -G:]; Y = X.copy(); Y[:, :G] = v; Y[:, -G:] = v; y = Y.ravel(); j = lambda o: np.sqrt((abs(y[o::S][1:]-np.roll(y, 1)[o::S][1:])**2).mean())/d0
    e = np.fft.fft(y-x); P = abs(e)**2/n/n; print(f'{name:34s} total {nm(y, x):6.1f} dB | error inside +-2.5 MHz {db(P[abs(f) < 2.5e6].sum()):6.1f}, +-2.5..10 MHz {db(P[(abs(f) >= 2.5e6) & (abs(f) < 1e7)].sum()):6.1f}, beyond 10 MHz {db(P[abs(f) >= 1e7].sum()):6.1f} | step at joins (x normal): symbol start {j(0):4.0f}, CP end {j(G):4.0f}, tail start {j(S-G):4.0f}')
