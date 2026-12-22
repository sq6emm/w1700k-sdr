"""repeat, with the part of the pilot residue that is really pilot (coherent from symbol to symbol after squaring: pilots are +-1), and higher MCS"""
from e15 import *
def coh(n=6):
    """per pilot: total power, and |E X^2| (sign-independent coherent power), both against the data beside it"""
    a = np.zeros(4096); c = np.zeros(4096); k = 0; N = 0
    for _ in range(n*3):
        r = syms(np.asarray(iq.grab(256)[2]))
        if r is None or r[1] < .3 or len(r[0]) < 60: continue
        X = r[0]; a += (abs(X)**2).mean(0); c += abs((X**2).mean(0)); k += 1; N += len(X)
        if k >= n: break
    if not k: return None
    i = PT+2048; nb = np.mean([a[i+d] for d in (-4, -3, -2, 2, 3, 4)], 0); return dict(tot=10*np.log10(a[i]/nb), coh=10*np.log10(c[i]/nb), N=N, k=k, P=a/k)
def rep(nm, m):
    good = np.r_[0:32, 48:62]                                      # without 5760+512..990 kHz.. (block 2 upper half: coupling notch and other traffic)
    f = lambda v: f'mean {10*np.log10(np.mean(10**(v/10))):.1f} median {np.median(v):.1f} worst {v.max():.1f}'
    print(f'{nm}: {m["N"]} symbols; pilot/data total: {f(m["tot"])} dB | coherent: {f(m["coh"])} dB | outside block 2: total {f(m["tot"][good])}, coherent {f(m["coh"][good])}', flush=True)
if __name__ == '__main__':
    run(['add (0 deg)', 'cancel (180 deg)'], CASES, 'e16a.npy', 4, coh, rep)
    for mcs in (7, 9, 11, 13):
        print('two streams, MCS', mcs); run(['cancel (180 deg)'], CASES, f'e16m{mcs}.npy', mcs, coh, rep)
