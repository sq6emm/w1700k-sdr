"""Gap length per A-MPDU in the captures already on disk (no hardware). Edge-accurate to ~0.1 us."""
import os, numpy as np
D=os.path.join(os.path.dirname(os.path.abspath(__file__)),'../../../eht320/dumps/')
R=[]
for t in ('d5','q_lim100','q_p60','q_p94','q_pb8','L10','L13','st_qpsk'):
    z=np.load(D+f'amp_{t}.npz'); g=[];on=[]
    for x in z['iq']:
        x=x-x.mean(); n=32; p=(abs(x[:len(x)//n*n])**2).reshape(-1,n).mean(1); p=np.convolve(p,np.ones(20)/20,'same'); hi=np.percentile(p,85); b=p>hi/20
        e=np.flatnonzero(np.diff(b.astype(int)));
        k=[(e[i],e[i+1]) for i in range(len(e)-1) if e[i+1]-e[i]>300]
        for a,c in k: (on if b[a+1] else g).append((c-a)*.1)
    g=[v for v in g if v>50]; N=len(z['lens']); print(t,'mcs',int(z['mcs']),'frames',N,'gaps us',np.round(np.median(g),1) if g else None,'n',len(g),'spread',np.round(np.ptp(g),1) if g else None,'on',np.round(np.median([v for v in on]),1) if on else None)
    if g and t!='st_qpsk': R.append((N,np.median(g)))
R=np.array(R); s,c=np.polyfit(R[:,0],R[:,1],1); print('REM=31 retries, SN from 0: gap = %.1f + %.3f us * frames'%(c,s),'residual',np.round(R[:,1]-c-s*R[:,0],1))
