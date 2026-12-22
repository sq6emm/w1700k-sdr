"""runs.py [NSYM...]: strings of PPDUs that are on air (1) and missing (0), found on the PPDU grid of 13 ms captures. TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from timeline import *
import iq, gapcap
def env(x, us=5): n = us*40; x = x-x.mean(); return 10*np.log10((abs(x[:len(x)//n*n])**2).reshape(-1, n).mean(1)+1e-20)
def bits(x, T, us=5):
    p = env(x, us); on = p > -42; k = T/us; best = None
    # phase of the grid from the gaps of the ones on air
    e = np.flatnonzero(np.diff(on.astype(int)) == 1)+1
    if not len(e): return '0'*int(len(p)/k)
    ph = np.median((e % k)); return ''.join('1' if on[int(ph+i*k+.2*k):int(ph+i*k+.5*k)].mean() > .5 else '0' for i in range(int((len(p)-ph)/k)-0) if int(ph+i*k+.5*k) < len(p))
if __name__ == '__main__':
    def go():
        gapcap.recv(40000000)
        for ns in map(int, _A or ['100']):
            with Stream() as t:
                setup(t, ns, secs=60); time.sleep(.2); alive(t); T = period(t); s = [bits(np.asarray(iq.grab(256)[2]), T) for _ in range(12)]; j = ''.join(s); print(ns, 'symbols, period', T, 'us, on air', round(j.count('1')/len(j), 2)); print('  '+' '.join(s), flush=True); t.stop()
    def period(t): v = t.w.run([rf.r32(0x81060068), rf.r32(0x8328c084)]); time.sleep(.5); u = t.w.run([rf.r32(0x81060068), rf.r32(0x8328c084)]); return (u[0]-v[0])/((u[1]-v[1]) & 0xffff)
    persist(go)
