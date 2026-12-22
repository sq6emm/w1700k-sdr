"""mkstream.py MCS NSYM NAME [RETRY [SN0]]: test waveforms -> out/st_NAME.npz (frames for ampcap.py / fresh.py, and the wanted waveform). NAME: qpsk | sweep | text | noise"""
import sys, time, numpy as np
sys.path.insert(0, 'model')
import eht_tx_fixed as E, eht_stream as S
mcs, ns, name = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]; retry = int(sys.argv[4]) if len(sys.argv) > 4 else 1; p = E.EHTParams(mcs=mcs, gi_us=.8); N = ns*4352; t = np.arange(N)/320e6; r = np.random.default_rng(5); q = .995
def filt(x, g): F = np.fft.fft(x); return np.fft.ifft(F*g(np.fft.fftfreq(len(x), 1/320e6)))
if name == 'qpsk':                                        # single carrier 200 Msym/s, RRC 0.25 (periodic over the burst)
    M = N*5//8; a = np.exp(1j*(np.pi/4+np.pi/2*r.integers(0, 4, M))); f = np.fft.fftfreq(N, 1/320e6); u = abs(f)/100e6; g = np.where(u < .75, 1, np.where(u > 1.25, 0, np.cos(np.pi/4*(np.clip(u, .75, 1.25)-.75)/.25))); x = np.fft.ifft(np.fft.fft(a)[np.round(f/320e6*N).astype(int) % M]*g); x /= x.std()
elif name == 'sweep': T1 = 10*4352/320e6; u = np.mod(t, T1); x = np.exp(2j*np.pi*(-140e6*u+.5*280e6/T1*u*u)); q = .9995       # 280 MHz every 136 us
elif name == 'text':
    sys.path.insert(0, '../tools') if False else None; F = {'S': '01110 10001 10000 01110 00001 10001 01110', 'Q': '01110 10001 10001 10001 10101 10010 01101', '6': '00110 01000 10000 11110 10001 10001 01110', 'E': '11111 10000 10000 11110 10000 10000 11111', 'M': '10001 11011 10101 10101 10001 10001 10001'}
    im = np.concatenate([np.concatenate([np.array([[int(c) for c in row] for row in F[ch].split()]), np.zeros((7, 1), int)], 1) for ch in 'SQ6EMM'], 1); w = r.normal(size=N)+1j*r.normal(size=N); x = np.zeros(N, complex); rh = N//9
    for y in range(7):
        def g(f, y=y): c = np.floor((f+145e6)/290e6*im.shape[1]).astype(int); return np.where((c >= 0) & (c < im.shape[1]), im[6-y if False else y][np.clip(c, 0, im.shape[1]-1)], 0)
        seg = np.zeros(N); seg[(y+1)*rh:(y+2)*rh] = 1; x += filt(w*seg, g)
    q = .999
else: x = filt(r.normal(size=N)+1j*r.normal(size=N), lambda f: abs(f) < 155e6)
hdr = bytes(np.load('vec/vec_fbufev_uc996.npz')['psdu_wo_fcs'][:26])
if __name__ == '__main__':
    t0 = time.time(); z = S.from_waveform(x, ns, p, hdr, q=q, retry=retry, sn0=int(sys.argv[5]) if len(sys.argv) > 5 else 0); fr = z['frames']; print(f'{name}: MCS{mcs}, {ns} symbols = {ns*13.6:.0f} us, {len(fr)} frames, {len(z["psdu"])} B; data tones NMSE {z["nmse_db"]:.1f} dB, inconsistent {z["bad"]}, {time.time()-t0:.0f} s', flush=True)
    np.savez(f'out/st_{name}.npz', lens=[len(f) for f in fr], bytes=np.frombuffer(b''.join(fr), np.uint8), x=x.astype(np.complex64), psdulen=len(z['psdu']), mcs=mcs, ns=ns)
