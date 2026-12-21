"""seed recovery from a noisy copy of our own all-zero-PSDU EHT transmission (hard-decision bit agreement over 127 seeds)"""
import numpy as np, eht_tx as T
rng = np.random.default_rng(7)
lay = T.Layout(1)
zero = np.zeros(lay.npld - 16, np.uint8)
for evm_db in (-5, -10, -15, -20, -25, -30):
    ok = 0; trials = 20; marg = []
    for t in range(trials):
        seed = int(rng.integers(1, 128))
        P = T.encode_ppdu_data(zero, 1, seed, lay=lay)["points"]
        sig = np.sqrt((abs(P) ** 2).mean())
        sd = sig * 10 ** (evm_db / 20) / np.sqrt(2)
        Pn = P + sd * (rng.normal(size=P.shape) + 1j * rng.normal(size=P.shape))
        est, sc = T.estimate_seed(Pn, lay, 1)
        ok += est == seed
    print("EVM %4d dB (1 symbol): seed recovered %d/%d" % (evm_db, ok, trials))
