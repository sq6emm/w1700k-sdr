# EHT 320 MHz / MCS13 "spectrum painting" — signal-processing model

Files: `eht_tx.py` (forward chain + decoder + self-test), `eht_paint.py` (inverse + scenarios + self-test),
`seed_recovery.py`, `qc/` (802.11n QC-LDPC base matrices from github.com/YairMZ/LDPC, `ldpc/code_specs/ieee802.11/*.qc`;
row 1 of N1944_R56 matches my memory of the standard), `paint_results.log` (raw numbers).
Run: `docker run ... python:3.12-slim python eht_tx.py` / `eht_paint.py` (numpy only).

## 1. Numbers (320 MHz, 4x996 RU, MCS13, 1 SS)
N_SD=3920 data + 64 pilot tones; N_BPSCS=12; N_CBPS=47040; N_DBPS=39200 (R=5/6). LDPC L=1944,k=1620, Ncw=ceil(39200*nsym/1620)
(25 cw for 1 symbol, 49 for 2, 97 for 4 ...). Per-codeword shortening ≈ (Ncw*1620-Npld)/Ncw, puncturing small (≈1 bit/cw at nsym=4; 10/cw at nsym=1).
Choosing PSDU = 39200*nsym/8 - 2 bytes fills every symbol exactly (a_init=4, no pre-FEC pad, PE=0); LDPC "extra symbol" rule not triggered for nsym=1,2,3,4,8.
Symbol = 12.8 µs + GI (0.8/1.6/3.2 µs), spacing 78.125 kHz.

## 2. Validation
* LDPC encoder reproduces all 300 reference codewords (N=1944,R=3/4) of YairMZ/LDPC `tests/test_data/ieee_802_11`; R5/6 codewords satisfy H·c=0.
* Scrambler all-ones sequence = 0000111011110010..., pilot polarity p0..7 = 1,1,1,1,-1,-1,-1,1 (matches 11a Annex).
* Round trip (random PSDU → tones → hard demap → LDPC re-encode check → descramble) is exact for 3 segment-parser variants.
* Painter self-test: 1500 of 3920 tones exactly reproduced, decode OK, SERVICE keystream pinned.
NOT validated against a real EHT PHY (no open-source one found: Sionna/gr-ieee802-11/openwifi have no 11be PHY; MATLAB WLAN Toolbox is closed). Parameters are from memory.

## 3. Key result: which bits are controllable
After the LDPC encoder only 5/6 of the bits are free **but you choose which 5/6**: any 324 H-columns that are independent
may be the "determined" bits (c_det = H_det^-1 H_free c_free). `eht_paint.py` picks them by GF(2) Gauss-Jordan with column
priority = cost of being wrong (punctured parity first, then cheap label bits, never protected tones). So the parity noise can be *steered*:
* naive systematic encoding (target bits only on info positions): 83% of bits right, but 18% of tones contain >=1 parity bit (82% have none, 15% are entirely parity); EVM vs target ≈ -4.7 dB (useless). Parity tones form a pseudo-comb: tone mapper t(k)=20*(k mod 49)+k div 49 sends the 27 parity points of each 162-point codeword to tones spaced 20 apart (= 1.56 MHz comb, 49 interleaved phases), repeating in each 80 MHz segment; codeword boundaries are not point aligned (1944 = 162*12 but shortening shifts them) so patterns shift per codeword.
* fully random point on every tone: 1/6 of bits cannot be set. Best placement = LSBs → EVM ≈ -27 dB, ~30% of points exact (every point carries ~2 random LSBs). This is the "picture of arbitrary full-band content" bound: 5-bit/axis effective resolution, SNR ≈ 27 dB, flat.
* band-limited signal: protect the tones you care about (weight ≫) and the determined bits migrate to the other tones. Painting exactly (error-free 4096-QAM points, in-band error = lattice quantisation only, EVM ≲ -36…-50 dB) works for protected fraction up to ≈80% of the 3920 tones; 85% → 12% of points wrong, 90% → 34%, 95% → 55% (EVM -24 dB). So limit ≈ 1 - (324-punct)/ (1944-shortened) ≈ 80–83%, independent of where the band sits (tone mapper spreads every codeword over all frequencies).
* the unprotected ("off") tones: a constellation has no zero; minimum is ±1±1j (power 2 vs average 2730 = -31 dB re average OFDM load). Determined bits placed there are chosen as sign bits (flip ±1→∓1 costs 0 power) then LSBs; result: OOB tone power -26…-27 dB relative to a tone of amplitude ~±27 (ideal -28.5 dB). Costs defined by *power increase* (`dark_costs`) rather than by value error — important (value-error costs gave only -20 dB).
* picture test "SQ6EMM" (14 symbols × 3920 tones, 40% lit): lit exact (EVM -50 dB), lit/dark power contrast 22.5 dB (naive 5.9 dB; ideal 29 dB for amp 40).
* PAPR of painted time signals 13–14.5 dB (random-phase QAM in a band) — the chip's PA/DAC clipping/DPD will matter; use constant-phase-design / low-PAPR phases if needed.
* Pinned bits: SERVICE (16 zero bits, scrambled = keystream) occupy the first ≈2 points of codeword 0 in symbol 0 (tones at the start of segments); put a sacrificial symbol first. The MAC header (≈24–30 B) at PSDU start and the 4-byte FCS (HW appends CRC32 of the rest, so those 32 bits are not free; ≤32 wrong bits in last codeword) are further pinned bits; `pin_extra` supports the header, FCS not modelled. Cost ≈ <1 symbol.
* Cost of painter: ~0.1 s per codeword (numpy), trivially parallel.

## 4. Scrambler / seed
* Polynomial x^7+x^4+1, 7-bit seed (11a/n/ac/ax). I did **not** find/recall an 11-bit seed for EHT data; UNCERTAIN (verify from a capture: if LFSR period were 2047 the keystream would not repeat every 127 bits).
* SERVICE = 16 zero bits, so the first 7 coded info bits of a PPDU ARE the keystream → seed (`seed_from_keystream`). Receiver captures with 14-bit 320 Msps: decode first symbol hard-decisions (MSB bits are robust).
* `estimate_seed`: transmit all-zero PSDU, correlate hard bits with the 127 candidates → correct 20/20 even at EVM -5 dB with one symbol. So the seed of any frame we send is recoverable from our own capture, *after* the frame. For painting we need it *before*: if the chip's seed is constant (many MACs) or an incrementing/pseudo-random sequence with a learnable pattern, it works; if random per PPDU, painting needs either a fixed-seed register/TXD bit, or retry-until-seed-matches (P=1/127 per try) — painted data bits = PSDU ⊕ keystream, wrong seed XORs ks(seed⊕seed') over everything (a different 127-periodic mask) — it ruins painting. Mitigation: seed-independent design is impossible, but different-seed frames could be pre-computed for all 127 seeds and the right one picked from capture feedback only if seed is predictable.

## 5. Uncertain parameters (flag) — all affect only *where* bits land, not the method
1. Segment parser for LDPC at 320 MHz (existence, block size s: tried 1, 6, 12 bits). Painter result is robust: only seg_block=12 gave the best EVM (-48 dB vs -38 dB at 6, -31 dB at 1 in the 50% band test) because the determined LSBs align with label bits; hence identify by capture.
2. LDPC tone mapper: D_TM=20, applied per 80 MHz segment (980 tones). If 11be uses one 3920-tone mapper (D_TM=20? or other) the comb changes.
3. Which codewords carry the extra shortening/puncturing bit (assumed first ones); repetition placement (unused at 5/6 full symbols).
4. LDPC length-selection thresholds 912/1464/2916×(1-R) (from 11ac; irrelevant at 320 MHz, nsym≥1 → always 1944).
5. Pre-FEC padding factor / PE signalling for EHT (U-SIG/EHT-SIG) — I assume the chip lets us hit a_init=4, PE=0 by choosing a frame length that exactly fills symbols (check the TX length granularity; chip may add its own padding/A-MPDU delimiters/EOF padding → PSDU would then contain extra non-free bytes at the end).
6. Pilot pattern per 80 MHz and polarity offset z (only affect 64 pilot tones; they are fixed energy, ≈1.6% of tones).
7. DC plan: 996-RU = ±3..±500 per 80 MHz block at centres ±512, ±1536 (5 DC-ish nulls per block gap). Pilots ±24,92,158,226,266,334,400,468 (11ax). Subcarrier index ↔ RF: tone k at fc + k*78.125 kHz.
8. Scrambler seed width/seed policy of the chip (above); whether chip bypasses/forces scrambler (some firmware has test-mode register).
9. Chip-side effects not modelled: TX filtering/window (OFDM symbol windowing smooths GI boundaries), CSD/ power scaling, DPD, clipping, I/Q imbalance, LO leakage at the DC null, preamble (L-STF..EHT-LTF) energy in front.

## 6. What to measure from a real captured frame
(a) first 7 info bits → seed policy over many frames; (b) send all-zero and all-ones-like PSDU patterns with known seed and compare hard bits against `eht_tx` for each seg_block option (127 seeds × 3 variants) — the right variant gives ≈100% bit agreement (BER≈0 at EVM<-30 dB), wrong ones ≈50%; (c) the parity location comb: send random PSDU and check which tones violate the H·c=0 under each hypothesis; (d) measured EVM floor of the chip (spec -38 dB at MCS13), which will dominate over lattice quantisation (-36 dB).
