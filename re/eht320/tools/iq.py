"""Fetch IQ snapshots from the unit: iq.grab(slices) -> (centre, rate, complex numpy array)."""
import ssl, struct, urllib.request
import numpy as np
TOKEN = open('/tmp/claude-1000/s/893765047286/scratchpad/token').read().strip()
CTX = ssl._create_unverified_context()
def grab(slices=32):
    req = urllib.request.Request(f'https://192.168.12.83/api/iq/{slices}', headers={'Authorization': f'Bearer {TOKEN}'})
    d = urllib.request.urlopen(req, context=CTX, timeout=20).read()
    assert d[:4] == b'W1IQ', d[:40]
    centre, rate, n = struct.unpack_from('<dII', d, 8)
    a = np.frombuffer(d, dtype='<i2', offset=32, count=2 * n).astype(np.float32).reshape(-1, 2)
    return centre, rate, (a[:, 0] + 1j * a[:, 1]) / 8191.0
def psd(x, nfft=8192):
    w = np.hanning(nfft); segs = len(x) // nfft
    p = sum(np.abs(np.fft.fftshift(np.fft.fft(x[i*nfft:(i+1)*nfft] * w)))**2 for i in range(segs)) / segs
    return 10 * np.log10(p / (w.sum()**2) + 1e-20)
if __name__ == '__main__':
    import time
    t=time.time(); c, r, x = grab(64); print(f'{len(x)} samples in {time.time()-t:.2f}s centre {c} rate {r} DC {np.mean(x):.5f} rms {np.sqrt(np.mean(abs(x)**2)):.5f}')
