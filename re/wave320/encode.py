"""encode.py IN.cs16 OUTDIR [--symbols N] [--clip Q] [--scale S] [--mcs M] [--check]: 320 MS/s complex int16 samples -> what play.py sends.

Writes slots.bin (4 KiB slots, the pieces of the A-MSDU MPDUs in order) and plan.json. The signal is cut into transmissions of up to 334 symbols of
13.2 us, an even number of them (every other one carries another TID, and the encoder counts on it). A file that is no whole number of them long gets
the symbol count that fits best and zeros at the end; one shorter than a transmission is repeated first, without a seam where that works out. --check writes expect.cs16 too, the signal
that should come out of the antenna port.

Two streams, prefix 128 samples, pilots cancelled by play.py's beamforming profile (re/hunt/README.md). Every MPDU = delimiter, 26-byte header, 4 pieces,
FCS; the MAC writes the big-endian (piece length - 14) into bytes 12-13 of each piece, everything else in a piece is ours."""
import argparse, json, os, resource, sys, time
from multiprocessing import Pool
import numpy as np
import frame2 as F2
from frame2 import E, N, DT, bins, delimiter, err, psdu_len, solve_tones, syn
GI, NSS, NP, FMAX, SLOT, NSMAX, SLOTS = 128, 2, 4, 127, 4096, 334, 65536
S = N+GI; ROT = np.exp(2j*np.pi*DT*-64/N)              # the port sends s1 - s2 shifted by -64 samples
def units(L):
    left = L//128; o = []
    while left:
        f = min(FMAX, left)
        if 0 < left-f < 2: f -= 2                      # no tiny last MPDU
        o.append(f); left -= f
    return o
def pieces(b):
    """b bytes of 802.3 buffers in 4 pieces, all but the last a multiple of 4 (firmware/stream/txa.h txa_piece())"""
    q = b//16*4; p = [q]*3+[b-3*q]; assert max(p) <= 4092 and min(p) >= 64, p; return p
def header(sn, tid): return bytes([0x88, 0x02, 0, 0, 0, 0x11, 0x22, 0x0f, 0x02, 0xf3])+bytes(12)+((sn & 0xfff) << 4).to_bytes(2, 'little')+bytes([0x80 | tid, 0])
CFG = dict(tid=0, plan=[])
def layout(ns, mcs, nss, hdr, sn0=1, fmax=0):
    L = psdu_len(ns, mcs, nss); us = units(L); t = bytearray(); c = bytearray(); sp = []; CFG['plan'] = []
    for k, f in enumerate(us):
        m = 128*f-8; pc = pieces(m-26); s = len(t); t += delimiter(m+4)+header(sn0+k, CFG['tid']); c += b'\1'*30
        for p in pc: t += bytes(12)+(p-14).to_bytes(2, 'big')+bytes(p-14); c += bytes(12)+b'\1\1'+bytes(p-14)
        t += bytes(4); c += bytes(4); sp.append((s+4, s+4+m)); CFG['plan'].append(pc)
    while len(t) < L: t += delimiter(0); c += b'\1'*4
    return L, [128*f-8 for f in us], bytes(t[:L]), np.frombuffer(bytes(c[:L]), np.uint8).astype(bool), sp
F2.layout = layout
class Here:
    """a Pool that works here: the transmissions are what runs side by side"""
    def __init__(s, n): pass
    def __enter__(s): return s
    def __exit__(s, *a): pass
    def imap_unordered(s, f, jobs, chunk=1): return map(f, jobs)
F2.Pool = Here
def fit(n, nsmax=NSMAX):
    """(symbols a transmission, transmissions) for n samples"""
    pairs = max(1, -(-n//(2*nsmax*S))); return min(nsmax, max(1, -(-n//(2*pairs*S)))), 2*pairs
def again(n, nsmax=NSMAX):
    """a file shorter than one full transmission: how many times over it fills two, and their symbols; if any 200 or more symbols take it whole times, those"""
    if n > nsmax*S: return 1, 0
    for ns in range(nsmax, min(200, nsmax)-1, -1):
        if 2*ns*S % n == 0: return 2*ns*S//n, ns
    k = 2*nsmax*S//n; return k, fit(n*k, nsmax)[0]
def ppdu(x, n, k, ns):
    y = np.zeros(ns*S, complex); a = x[k*ns*S:min((k+1)*ns*S, n)]; y[:len(a)] = a[:, 0]+1j*a[:, 1]; return y
def tones(y): return solve_tones(y.reshape(-1, S), GI)*ROT
def peaks(d): return np.maximum(abs(d.real), abs(d.imag)).ravel()
A = {}
def one(k):
    a = A['a']; ns = A['ns']; y = ppdu(A['x'], A['n'], k, ns); d = tones(y); CFG['tid'] = 3*(k & 1); r = F2.shape(d*A['g'], a.mcs, NSS, b'', seed=k+1); blob = bytearray(); s = 0
    for f, pc in zip(r['frames'], CFG['plan']):
        i = 26
        for p in pc: blob += f[i:i+p]+bytes(SLOT-p); i += p
        assert i == len(f)
    out = syn(bins(r['port']*ROT.conj()), GI)/A['g']; e = err(out, y) if abs(y).any() else None
    with open(f'{a.out}/part{k:04d}', 'wb') as h: h.write(blob)
    if a.check:
        with open(f'{a.out}/expect{k:04d}', 'wb') as h: h.write(np.clip(np.round(np.stack([out.real, out.imag], 1)), -32768, 32767).astype('<i2').tobytes())
    return k, e, [sum(p) for p in CFG['plan']], len(r['psdu']), resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
def join(out, name, part, cnt):
    with open(f'{out}/{name}', 'wb') as h:
        for k in range(cnt):
            f = f'{out}/{part}{k:04d}'
            with open(f, 'rb') as g: h.write(g.read())
            os.unlink(f)
def main():
    p = argparse.ArgumentParser(); p.add_argument('file'); p.add_argument('out'); p.add_argument('--symbols', type=int, default=NSMAX); p.add_argument('--clip', type=float, default=.985)
    p.add_argument('--scale', type=float, default=1.); p.add_argument('--mcs', type=int, default=8); p.add_argument('--procs', type=int, default=8); p.add_argument('--check', action='store_true'); a = p.parse_args(); t0 = time.time()
    if not 40 <= a.symbols <= NSMAX: sys.exit(f'--symbols 40..{NSMAX}')
    x = np.memmap(a.file, '<i2', 'r'); x = x[:len(x)//2*2].reshape(-1, 2); n = len(x)
    if not n or not x.any(): sys.exit('no signal in the file')
    k, ns = again(n, a.symbols)
    if k > 1: x = np.tile(x, (k, 1)); print(f'{n} samples, {k} times over'+(', without a seam' if n*k == 2*ns*S else '')); n = len(x); cnt = 2
    else: ns, cnt = fit(n, a.symbols)
    per = len(units(psdu_len(ns, a.mcs, NSS)))
    if 4*per*cnt > SLOTS: sys.exit(f'too long: {n/3.2e8:.3f} s; at most {SLOTS//(4*len(units(psdu_len(NSMAX, a.mcs, NSS))))//2*2*NSMAX*S/3.2e8:.3f} s')
    look = np.unique(np.linspace(0, cnt-1, min(cnt, 8)).astype(int)); top = 2*(2**(E.MCS[a.mcs][0]//2)-1)
    g = np.quantile(np.concatenate([peaks(tones(ppdu(x, n, k, ns))) for k in look]), a.clip)
    if not g > 0: sys.exit('no signal in the parts looked at')
    A.update(a=a, x=x, n=n, ns=ns, g=a.scale*top/g); print(f'{n} samples: {cnt} transmissions of {ns} symbols ({ns*13.2/1000:.2f} ms), {per} MPDUs each, {cnt*ns*S-n} zeros at the end', flush=True); E_ = []
    q = F2.plan(psdu_len(ns, a.mcs, NSS), a.mcs, NSS); F2.maps(q, F2.params(a.mcs)); E.LDPC.get(q['L'], q['rate'])      # shared by the workers
    with Pool(min(a.procs, cnt), maxtasksperchild=1) as po:
        for i, (k, e, lens, L, m) in enumerate(po.imap(one, range(cnt))):
            E_.append(e); assert len(set(lens[:-1])) <= 1
            if i % max(1, cnt//10) == 0 or i == cnt-1: print(f'{i+1} of {cnt}, {time.time()-t0:.0f} s, {m/1e6:.1f} GB, whole-signal error {e:.1f} dB' if e is not None else f'{i+1} of {cnt}: silence', flush=True)
    join(a.out, 'slots.bin', 'part', cnt)
    if a.check: join(a.out, 'expect.cs16', 'expect', cnt)
    json.dump(dict(symbols=ns, count=cnt, per=per, bytes=lens[0], bytes_last=lens[-1], psdu=L, mcs=a.mcs, samples=n, error_db=[None if e is None else round(e, 2) for e in E_]), open(f'{a.out}/plan.json', 'w'))
if __name__ == '__main__': main()
