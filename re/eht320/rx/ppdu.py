"""ppdu.py: per-capture extraction of equalised EHT symbols from all good PPDUs."""
import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
from rxlib import *

CFG = {  # ltf: '4x' or '2x'; gi in samples; ndata
    'vec/vec_mcs0_996_s5d.npz':     dict(ltf='4x', gi=1024, nsym=5, mcs=0, gi_us=3.2),
    'vec/vec_mcs0gi08_996_s5d.npz': dict(ltf='2x', gi=256, nsym=5, mcs=0, gi_us=0.8),
    'vec/vec_pb_mcs9_1.npz': dict(ltf='2x', gi=256, nsym=1, mcs=9, gi_us=0.8),
    'vec/vec_pb_mcs10_1.npz': dict(ltf='2x', gi=256, nsym=1, mcs=10, gi_us=0.8),
    'vec/vec_pb_mcs9_1_sq.npz': dict(ltf='2x', gi=256, nsym=1, mcs=9, gi_us=0.8),
    'vec/vec_fbufev_uc996.npz': dict(ltf='2x', gi=256, nsym=5, mcs=0, gi_us=0.8),
    'vec/vec_fbuf_uc996.npz': dict(ltf='2x', gi=256, nsym=5, mcs=0, gi_us=0.8),
    'vec/vec_fbuf_uc1500.npz': dict(ltf='2x', gi=256, nsym=7, mcs=0, gi_us=0.8),
    'vec/vec_cttxp_dw70_uc996.npz': dict(ltf='2x', gi=256, nsym=5, mcs=0, gi_us=0.8),
    'vec/vec_cttxp_uc300.npz': dict(ltf='2x', gi=256, nsym=2, mcs=0, gi_us=0.8),
    'vec/vec_cttxp_uc600.npz': dict(ltf='2x', gi=256, nsym=3, mcs=0, gi_us=0.8),
    'vec/vec_cttxp_uc1500.npz': dict(ltf='2x', gi=256, nsym=7, mcs=0, gi_us=0.8),
    'vec/vec_cttxp_off512_uc996.npz': dict(ltf='2x', gi=256, nsym=5, mcs=0, gi_us=0.8),
    'vec/vec_cttxp_uc64.npz': dict(ltf='2x', gi=256, nsym=1, mcs=0, gi_us=0.8),
    'vec/vec_cttxp_uc996.npz': dict(ltf='2x', gi=256, nsym=5, mcs=0, gi_us=0.8),
    'vec/vec_ft3_uc64.npz': dict(ltf='2x', gi=256, nsym=1, mcs=0, gi_us=0.8),
    'vec/vec_single_uc64.npz': dict(ltf='2x', gi=256, nsym=1, mcs=0, gi_us=0.8),
    'vec/vec_mcs0gi08_len64.npz': dict(ltf='2x', gi=256, nsym=1, mcs=0, gi_us=0.8),
    'vec/vec_mcs0gi08_len120.npz': dict(ltf='2x', gi=256, nsym=1, mcs=0, gi_us=0.8),
    'vec/vec_mcs0gi08_len300.npz': dict(ltf='2x', gi=256, nsym=2, mcs=0, gi_us=0.8),
    'vec/vec_mcs0gi08_zero_s5d.npz': dict(ltf='2x', gi=256, nsym=5, mcs=0, gi_us=0.8),
    'vec/vec_mcs0gi08_ff_s5d.npz': dict(ltf='2x', gi=256, nsym=5, mcs=0, gi_us=0.8),
    'vec/vec_mcs0gi08_cnt_s2a.npz': dict(ltf='2x', gi=256, nsym=5, mcs=0, gi_us=0.8),
    'vec/vec_mcs0gi08_cnt_s7f.npz': dict(ltf='2x', gi=256, nsym=5, mcs=0, gi_us=0.8),
    'vec/vec_mcs13_4890_s5d.npz':   dict(ltf='2x', gi=256, nsym=1, mcs=13, gi_us=0.8),
    'vec/vec_mcs13_9790_s5d.npz':   dict(ltf='2x', gi=256, nsym=2, mcs=13, gi_us=0.8),
}


def good_ppdus(snaps, min_snr=28):
    out = []
    for si, t0, L, sc in find_ppdus(snaps):
        H, m, nv = lchan(snaps[si], t0)
        snr = 10 * np.log10(np.mean(np.abs(H[m]) ** 2) / nv)
        if snr >= min_snr:
            out.append((si, t0, snr))
    return out


def extract(fn, back=8, min_snr=28):
    """Returns dict with per-PPDU raw FFTs: Y_ltf (P,4096) (2x: on even tones, odd = nan),
    Y_data (P,nsym,4096), H_L (P,1024), mask, pre-EHT symbols (P,6,1024)."""
    c = CFG[fn]
    d, snaps = load(fn)
    pp = good_ppdus(snaps, min_snr)
    YL, YD, HL, PRE, STF = [], [], [], [], []
    keep = []
    for si, t0, snr in pp:
        x = snaps[si]
        if t0 + 44 * US + 5120 + c['nsym'] * (c['gi'] + 4096) + 64 > len(x):
            continue
        keep.append((si, t0, snr))
        H, m, nv = lchan(x, t0, back)
        HL.append(H)
        PRE.append([pre_sym(x, t0, i, back) for i in range(6)])
        t_ltf = t0 + 44 * US
        if c['ltf'] == '4x':
            Y = eht_sym(x, t_ltf, 1024, 4096, back)
            t_d = t_ltf + 1024 + 4096
        else:
            Y2 = eht_sym(x, t_ltf, 256, 2048, back)
            Y = np.full(4096, np.nan + 0j)
            Y[0::2] = Y2 * np.sqrt(2)  # 2048-FFT bin m <-> tone 2m; scale to 4096-FFT amplitude
            # (FFT of N/2 samples of a period-N/2 signal: amplitude ratio 1/2 vs 4096-FFT? handled by LTF-based eq)
            t_d = t_ltf + 256 + 2048
        YL.append(Y)
        STF.append(fft_c(x[t0 + 40 * US:], 1024 * 1))
        ts = c['gi'] + 4096
        YD.append([eht_sym(x, t_d + n * ts, c['gi'], 4096, back) for n in range(c['nsym'])])
    return dict(cfg=c, d=d, pp=keep, Y_ltf=np.array(YL), Y_data=np.array(YD), H_L=np.array(HL),
                mask=lltf_grid() != 0, pre=np.array(PRE), stf=np.array(STF))
