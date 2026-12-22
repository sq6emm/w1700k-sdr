from awg import *
P = 512
def fold(x, ref=None):
    k = len(x)//P; y = x[:k*P].reshape(k, P)
    # align every period to the first by phase only; report coherence
    m = y.mean(0); coh = np.linalg.norm(m)**2*k/np.linalg.norm(y)**2
    if ref is not None:
        c_ = np.fft.ifft(np.fft.fft(m)*np.conj(np.fft.fft(ref))); s = int(np.argmax(abs(c_))); m = np.roll(m, -s); m = m*np.exp(-1j*np.angle(np.vdot(ref, m)))
    return m, coh
if __name__ == '__main__':
    out = {}
    with Awg(0x82200100) as a:
        a.reg(bn(0xfd34), 0x80d08000)
        x = a.cap(); r0, co = fold(x); print('n', len(x), 'coherence', round(co, 5)); out['flat'] = r0
        m, co = fold(a.cap(), r0); print('repeat error dB', 20*np.log10(np.linalg.norm(m-r0)/np.linalg.norm(r0)), co)
        for i in range(0, 33):
            v = [0]*32
            if i < 32: v[i] = 0xc0
            a.lut(v); m, co = fold(a.cap(16), r0); out[f'amp{i}'] = m; d = abs(m)/np.maximum(abs(r0), 1e-6) - 1; ok = abs(r0) > 0.03*abs(r0).max()
            hot = np.where(ok & (d > 0.05))[0]
            print(i, 'coh', round(co, 4), 'hot', len(hot), 'peak gain', round(float((d*ok).max()), 3), 'env range', (round(float(abs(r0)[hot].min()/abs(r0).max()), 3), round(float(abs(r0)[hot].max()/abs(r0).max()), 3)) if len(hot) else '', flush=True)
        for ph in (0x10, 0x40, 0x80, 0x100, 0x200, 0x3ff, 0x400, 0x600, 0x7c0):
            a.lut([ph << 16]*32); m, co = fold(a.cap(16));
            h = r0; s = 0
            c_ = np.fft.ifft(np.fft.fft(m)*np.conj(np.fft.fft(h))); out[f'ph{ph:x}'] = m
            print(f'all phase {ph:#x}: level {20*np.log10(np.linalg.norm(m)/np.linalg.norm(h)):.2f} dB coh {co:.4f} shape match {abs(c_).max()*P/ (np.linalg.norm(m)*np.linalg.norm(h))/P*1:.4f}')
    np.savez('awg2.npz', **out)
