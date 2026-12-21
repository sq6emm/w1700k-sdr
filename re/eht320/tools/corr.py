import numpy as np, sys
x=np.load('txwatch_best.npy'); x=x-x.mean(); fs=320e6
env=np.sqrt(np.convolve(np.abs(x)**2,np.ones(32)/32,'same')); on=env>0.25*np.percentile(env,75)
ed=np.flatnonzero(np.diff(on.astype(int)))+1
rise=[e for e in ed if not on[e-1] and on[e] and on[e:e+3000].mean()>0.95]
L=int(95e-6*fs); SL=eval(sys.argv[2]) if len(sys.argv)>2 else ((0,20),(20,40),(40,56),(56,64),(64,72),(72,84))

def rho(u,v): return abs(np.vdot(u,v))/np.linalg.norm(u)/np.linalg.norm(v)
rise=[r for r in rise if r+L+100<len(x)]; print(sys.argv[1] if len(sys.argv)>1 else '', 'ppdus', len(rise))
ref=x[rise[0]:rise[0]+L]
for k in range(1,min(6,len(rise))):
    c=[rho(ref[100:3000], x[rise[k]+d+100:rise[k]+d+3000]) for d in range(-40,41)]; d=int(np.argmax(c))-40
    v=x[rise[k]+d:rise[k]+d+L]
    print(' ', k, ' '.join(f'{lo}-{hi}us:{rho(ref[int(lo*320):int(hi*320)], v[int(lo*320):int(hi*320)]):.2f}' for lo,hi in SL))
