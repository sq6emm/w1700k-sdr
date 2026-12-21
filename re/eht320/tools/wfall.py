"""wfall.py OUT CMD... : grab IQ chunks continuously while CMD runs; per-chunk 20 MHz-bin powers -> waterfall png"""
import sys, threading, subprocess, time, numpy as np, iq
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
stop=False; rows=[]
def loop():
    while not stop:
        try:
            c, r, x = iq.grab(64); x = x - x.mean(); N=1024
            seg=x[:len(x)//N*N].reshape(-1,N); P=np.fft.fftshift(np.mean(np.abs(np.fft.fft(seg*np.hanning(N),axis=1))**2,0))
            rows.append((time.time(), 10*np.log10(P)))
        except Exception as e: time.sleep(0.1)
t=threading.Thread(target=loop); t.start(); time.sleep(1)
t0=time.time(); out=subprocess.run(sys.argv[2:],capture_output=True,text=True).stdout; time.sleep(1); stop=True; t.join()
W=np.array([r for _,r in rows]); ts=np.array([a for a,_ in rows])-t0
np.save(sys.argv[1]+'.npy', W)
plt.figure(figsize=(7,9)); plt.imshow(W, aspect='auto', extent=[-160,160,ts[-1],ts[0]], cmap='viridis', vmin=np.percentile(W,30), vmax=np.percentile(W,99.7))
plt.xlabel('MHz from 5760 (band-1 RX)'); plt.ylabel('s'); plt.title(sys.argv[1]); plt.colorbar(); plt.tight_layout(); plt.savefig(sys.argv[1]+'.png', dpi=80)
print(len(rows), 'rows'); print('\n'.join(l for l in out.splitlines() if l.startswith(('pat','PHY dbg'))))
