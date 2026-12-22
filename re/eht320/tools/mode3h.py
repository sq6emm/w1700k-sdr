"""mode3h.py: helpers for the TXFD mode tests: spectrum over silence and envelope at 320 MS/s."""
from runs import *; import iq, gapcap
R12 = 0x8328b024
def spec(n=4):
    P = 0
    for _ in range(n): x = np.asarray(iq.grab(256)[2]); x = x-x.mean(); P = P+(abs(np.fft.fft(x[:len(x)//1024*1024].reshape(-1, 1024)*np.hanning(1024), axis=1))**2).mean(0)
    return np.fft.fftshift(P/n)
def bands(P, P0): d = 10*np.log10(P/P0); return [round(float(np.median(d[i*64:(i+1)*64]))) for i in range(16)]
def rate(t, s=.4):
    a = t.w.run([rf.r32(0x81060068), rf.r32(0x8328c084), rf.r32(T0+0x24)]); time.sleep(s); b = t.w.run([rf.r32(0x81060068), rf.r32(0x8328c084), rf.r32(T0+0x24)]); n = (b[1]-a[1]) & 0xffff; return f'period {round((b[0]-a[0])/max(n, 1))} us, {(b[2]-a[2])/max(n, 1):.0f} frames each, PSDU {t.rd(0x8328a858) & 0x3fffff}, TXV0 {t.rd(0x8328a830):x}'
