import numpy as np, sys
x=np.load('txwatch_best.npy'); x=x-x.mean(); fs=320e6; a=np.abs(x)
env=np.convolve(a,np.ones(64)/64,'same'); on=env>0.3*np.percentile(env,99.5)
N=2048; f=(np.arange(N)-N/2)*fs/N/1e6
segs=[x[i:i+N] for i in range(0,len(x)-N,N//2) if on[i:i+N].all()]
S=lambda L: np.fft.fftshift(np.mean([np.abs(np.fft.fft(s*np.hanning(N)))**2 for s in L],0))
P=10*np.log10(S(segs)); np.save(f'psd_{sys.argv[1]}.npy', np.vstack([f,P]))
print(sys.argv[1], 'rms', round(float(np.sqrt(np.mean(a[on]**2))),4), ' '.join(f'{lo:+d}:{P[(f>=lo)&(f<lo+20)].mean():.0f}' for lo in range(-160,160,20)))
