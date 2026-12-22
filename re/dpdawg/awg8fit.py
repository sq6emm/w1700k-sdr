import numpy as np
z=np.load('awg8.npz'); G,Y=z['G'],z['Y'].astype(complex); Y=Y-0; P=64; N=len(G)
r=Y[0]; print('flat repeat', 20*np.log10(min(np.linalg.norm(np.roll(Y[-1],s)-r) for s in range(P))/np.linalg.norm(r)))
sh=[0]*N; tr=[i for i in range(1,N-1) if i%5]; te=[i for i in range(1,N-1) if i%5==0]
best=None
n=np.arange(P)
F=np.fft.fft(r); th=(np.angle(F[1])-np.angle(F[-1]))/2; ph=(np.angle(F[1])+np.angle(F[-1]))/2
x=np.cos(2*np.pi*n/P+th)*np.exp(1j*ph)
from itertools import product
def dic(sc,off,interp=True):
    u=np.abs(np.cos(2*np.pi*(n-off)/P+th))*sc; i0=np.clip(np.floor(u).astype(int),0,15); f=np.clip(u-i0,0,1); D=np.zeros((17,P),complex)
    for t in n:
        D[i0[t],t]+=(1-f[t]); D[min(i0[t]+1,15),t]+=f[t]
    D[16]=0; return D[:16]*np.roll(x,0)*np.linalg.norm(r)/np.linalg.norm(x)/0.5625
def align(D,idx):
    M=G[idx]@D; e=[]; s_=[]
    for m,i in zip(M,idx):
        c=np.array([np.vdot(np.roll(Y[i],s),m).real for s in range(P)]); s=int(c.argmax()); s_.append(s); e.append(c[s]/np.linalg.norm(m)/np.linalg.norm(Y[i]))
    return np.array(s_),np.mean(e)
res=[(align(dic(sc,off),tr[:40])[1],sc,off) for sc in (8,10,12,14,15,16,18,20,24,32) for off in (0,)]
print(sorted(res)[-4:]); _,sc,off=max(res); D=dic(sc,off); D=np.vstack([D,np.zeros(P)])
g1=lambda idx: np.c_[G[idx],np.ones(len(idx))]
for it in range(12):
    s,_=align(D[:16],tr); A=np.array([np.roll(Y[i],k) for i,k in zip(tr,s)])
    X=g1(tr); D=np.linalg.solve(X.conj().T@X+1e-3*np.eye(17),X.conj().T@A)
def err(idx):
    out=[]
    for i in idx:
        m=np.r_[G[i],1]@D; out.append(min(np.linalg.norm(np.roll(Y[i],k)-m) for k in range(P))/np.linalg.norm(Y[i]))
    return 20*np.log10(np.sqrt(np.mean(np.square(out))))
print('train err dB',err(tr),' held-out err dB',err(te)); np.save('awg8_D.npy',D)
S=np.linalg.svd(D[:16],compute_uv=False); print('singular values',np.round(S/S[0],3))
B=np.abs(np.fft.fft(Y,axis=1))**2; f=np.fft.fftfreq(P,1/320)
B=B.mean(0); o=np.argsort(-B); print('99% power within +-MHz', max(abs(f[o[:np.searchsorted(np.cumsum(B[o])/B.sum(),.99)+1]])), ' flat: ', [(round(f[k]),round(10*np.log10(abs(F[k])**2/abs(F).max()**2))) for k in np.argsort(-abs(F))[:6]])
