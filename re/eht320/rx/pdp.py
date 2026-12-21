import numpy as np, sys
z = np.load(sys.argv[1])
H = z['H'] if z['H'].ndim == 1 else z['H'][0]
h = np.fft.ifft(np.fft.ifftshift(H))
p = np.abs(h) ** 2; p /= p.sum()
pk = int(np.argmax(p))
pr = np.roll(p, -pk + 200)
c = np.cumsum(pr)
print('peak at', pk, 'samples; energy in window [-200..+t] from peak:')
for t in (16, 32, 64, 128, 256, 512, 1024, 2048):
    print(f'  +{t:4d} samples ({t/320:.2f} us): {c[200+t]:.5f}, before peak -200..0: {c[200]:.5f}')
# coarse profile in 64-sample bins
print('profile dB (64-sample bins from -200):', ' '.join(f'{10*np.log10(v+1e-12):.0f}' for v in np.add.reduceat(pr, np.arange(0, 4096, 64))[:40]))
