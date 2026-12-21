"""paintplots.py: plots/paint_bars.png, plots/paint_sq.png, plots/paint_wf.png from the painted captures."""
import os, numpy as np
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
import rxlib as R, ppdu as P, eht_sel as E
os.makedirs('plots', exist_ok=True)
US, GI = R.US, 256
p = E.EHTParams(mcs=0, gi_us=0.8); b = E.band(p); dt = b.data_tones + 2048; f = b.data_tones * 0.078125

def tone_power(fn, min_snr=25):
    d, snaps = R.load(fn); Q = []; first = None
    for si, t0, snr in P.good_ppdus(snaps, min_snr):
        x = snaps[si]; t_ltf = t0 + 44 * US; t_d = t_ltf + 256 + 2048
        if t_d + GI + 4096 + 64 > len(x): continue
        Y2 = R.eht_sym(x, t_ltf, 256, 2048)
        G = np.zeros(4096); G[0::2] = np.abs(Y2) ** 2 * 2; G[1:-1:2] = 0.5 * (G[0:-2:2] + G[2::2])
        g = G[dt]
        Y = R.eht_sym(x, t_d, GI, 4096)
        Q.append(np.abs(Y[dt]) ** 2 / np.where(g > 0, g, np.inf))
        if first is None: first = (x, t0)
    Q = np.array(Q); q = np.median(Q, 0) / RR
    return q / np.median(q), len(Q), first

def ref_ratio(fn, nsym, min_snr=25):
    """per-tone data-symbol power / EHT-LTF power for an unpainted (uniform-power) capture: corrects the
    measured LTF/data gain mismatch of this transmitter (findings: 0.45-1.6 per tone)."""
    d, snaps = R.load(fn); Q = []
    for si, t0, snr in P.good_ppdus(snaps, min_snr):
        x = snaps[si]; t_ltf = t0 + 44 * US; t_d = t_ltf + 256 + 2048
        if t_d + nsym * (GI + 4096) + 64 > len(x): continue
        Y2 = R.eht_sym(x, t_ltf, 256, 2048)
        G = np.zeros(4096); G[0::2] = np.abs(Y2) ** 2 * 2; G[1:-1:2] = 0.5 * (G[0:-2:2] + G[2::2])
        g = G[dt]
        for n in range(nsym):
            Y = R.eht_sym(x, t_d + n * (GI + 4096), GI, 4096)
            Q.append(np.abs(Y[dt]) ** 2 / np.where(g > 0, g, np.inf))
    r = np.median(np.array(Q), 0)
    return np.maximum(r / np.median(r), 1e-3)

REF = os.environ.get('REF', 'vec/vec_fbufev_uc996.npz:5')
RR = ref_ratio(REF.split(':')[0], int(REF.split(':')[1]))
print('reference', REF)


def smooth(v, n=9):
    return np.convolve(v, np.ones(n) / n, mode='same')

def panel(ax, q, mask, title):
    db = 10 * np.log10(np.maximum(q, 1e-4))
    ax.fill_between(f, -40, 15, where=mask, color='tab:orange', alpha=0.18, step='mid', label='painted "on" (mask)')
    ax.plot(f, db, lw=0.3, color='tab:blue', alpha=0.5, label='per tone')
    ax.plot(f, 10 * np.log10(np.maximum(smooth(q), 1e-4)), lw=1.2, color='tab:blue', label='9-tone mean')
    c = np.median(db[mask]) - np.median(db[~mask])
    ax.set_xlim(-160, 160); ax.set_ylim(-30, 12); ax.grid(alpha=0.3)
    ax.set_ylabel('data power / (|H_LTF|$^2$ x ref) (dB)'); ax.set_title(f'{title}   contrast on/off {c:.1f} dB (median dB)')
    return c

# 1. bars
fig, axs = plt.subplots(2, 1, figsize=(13, 7.5), sharex=True)
for ax, (tag, lab) in zip(axs, [('mcs10_1', 'MCS10 (1024-QAM 3/4)'), ('mcs9_1', 'MCS9 (256-QAM 5/6)')]):
    q, n, _ = tone_power(f'vec/vec_pb_{tag}.npz'); m = np.load(f'out/pb_{tag}_mask.npy')
    c = panel(ax, q, m, f'{lab}, 1 painted data symbol, median of {n} PPDUs')
    print(tag, 'PPDUs', n, 'contrast %.1f dB' % c)
axs[0].legend(loc='lower right', fontsize=8); axs[1].set_xlabel('frequency offset from 5760 MHz (MHz)')
fig.suptitle('MT7996 EHT-320 payload painting, 8 x 20 MHz bars: data-tone power normalised by the EHT-LTF channel\n(LTF/data gain per tone corrected with an unpainted capture)')
fig.tight_layout(); fig.savefig('plots/paint_bars.png', dpi=130); plt.close(fig)

# 2. bar code
q, n, first = tone_power('vec/vec_pb_mcs9_1_sq.npz'); m = np.load('out/pb_mcs9_1_sq_mask.npy')
NB = 54; seg = np.minimum((np.arange(b.nsd) * NB) // b.nsd, NB - 1)
sp = np.array([np.median(10 * np.log10(np.maximum(q[seg == s], 1e-4))) for s in range(NB)])
# local 2-means threshold (window +-6 segments): the TX in-band floor raises the "off" level near strong
# subchannels (40-80 MHz), so a single global threshold fails there
def km(v):
    t = np.median(v)
    for _ in range(20):
        hi, lo = v[v > t], v[v <= t]
        if len(hi) == 0 or len(lo) == 0: break
        t = 0.5 * (hi.mean() + lo.mean())
    return t
thl = np.array([km(sp[max(0, i - 6):i + 7]) for i in range(NB)])
th = km(sp)
bits = (sp > thl).astype(int)
bits_g = (sp > th).astype(int)
start, data, stop = bits[:3], bits[3:51], bits[51:]
txt = bytes(int(''.join(map(str, data[i:i + 8])), 2) for i in range(0, 48, 8)).decode('ascii', 'replace')
sent = np.array([m[seg == s].mean() > 0.5 for s in range(NB)], int)
nerr = int((bits != sent).sum())
txt_g = bytes(int(''.join(map(str, bits_g[3 + i:11 + i])), 2) for i in range(0, 48, 8)).decode('ascii', 'replace')
print('global threshold text', repr(txt_g), 'errors', int((bits_g != sent).sum()))
print('bar code: start', start, 'stop', stop, 'text', repr(txt), 'segment errors', nerr, 'threshold %.1f dB' % th)
fig, ax = plt.subplots(figsize=(13, 4.8))
panel(ax, q, m, '')
centres = np.array([f[seg == s].mean() for s in range(NB)])
ax.step(centres, sp, where='mid', color='k', lw=1, label='segment mean (dB)')
ax.step(centres, thl, where='mid', color='r', ls='--', lw=0.8, label='local threshold')
for i in range(6):
    ax.text(centres[3 + 8 * i: 11 + 8 * i].mean(), 9, txt[i], ha='center', fontsize=14, weight='bold')
ax.set_xlabel('frequency offset from 5760 MHz (MHz)'); ax.legend(loc='lower right', fontsize=8)
ax.set_title(f'MCS9 bar code painted into one EHT-320 data symbol (median of {n} PPDUs)\n'
             f'decoded from the capture: "{txt}"   ({nerr} of {NB} segments wrong; start 101, ASCII MSB first, stop 101)')
fig.tight_layout(); fig.savefig('plots/paint_sq.png', dpi=130); plt.close(fig)

# 3. spectrogram of one PPDU (mcs10_1)
_, _, (x, t0) = tone_power('vec/vec_pb_mcs10_1.npz')
seg_x = x[t0 - 2 * US: t0 + int(70 * US)]
N, hop = 256, 32
win = np.hanning(N)
S = np.array([np.fft.fftshift(np.fft.fft(seg_x[i:i + N] * win)) for i in range(0, len(seg_x) - N, hop)])
SdB = 20 * np.log10(np.abs(S) + 1e-6); SdB -= SdB.max()
fig, ax = plt.subplots(figsize=(12, 5.5))
ext = [-2 + N / 2 / US, -2 + (len(S) * hop + N / 2) / US, -160, 160]
ax.imshow(SdB.T, aspect='auto', origin='lower', extent=[ext[0], ext[1], -160, 160], vmin=-50, vmax=0, cmap='viridis')
for t, lab in [(0, 'L-STF'), (8, 'L-LTF'), (16, 'L-SIG'), (24, 'U-SIG'), (32, 'EHT-SIG'), (40, 'EHT-STF'), (44, 'EHT-LTF'), (51.2, 'data (painted)')]:
    ax.axvline(t, color='w', lw=0.5, alpha=0.6); ax.text(t + 0.3, 150, lab, color='w', fontsize=7, rotation=90, va='top')
ax.set_xlabel('time from L-STF start (us)'); ax.set_ylabel('frequency offset (MHz)')
ax.set_title('One MT7996 EHT-320 PPDU (MCS10, 1 painted data symbol), raw I/Q at 320 MS/s, 256-pt STFT (1.25 MHz bins), dB')
fig.tight_layout(); fig.savefig('plots/paint_wf.png', dpi=130); plt.close(fig)
