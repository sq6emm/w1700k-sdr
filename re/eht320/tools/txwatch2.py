import sys, threading, subprocess, time, os
import numpy as np, iq
stop = False; res = []
def loop():
    while not stop:
        try:
            c, r, x = iq.grab(256); x = x - x.mean(); a = np.abs(x)
            res.append((time.time(), float(np.sqrt(np.mean(a**2))), float(a.max()), x))
        except Exception as e:
            res.append((time.time(), -1, -1, None)); time.sleep(0.2)
t = threading.Thread(target=loop); t.start(); time.sleep(1.5)
t0 = time.time(); out = subprocess.run(sys.argv[1:], capture_output=True, text=True).stdout; t1 = time.time()
time.sleep(1.0); stop = True; t.join()
best = max(res, key=lambda r: r[1])
for ts, rms, pk, x in res: print(f'{ts - t0:+7.2f} ac rms {rms:.5f} peak {pk:.4f}', '<-- cmd' if t0 <= ts <= t1 + 0.3 else '')
print(out[-900:])
if best[3] is not None:
    np.save('txwatch_best.npy', best[3]); print('best saved, rms', best[1])
