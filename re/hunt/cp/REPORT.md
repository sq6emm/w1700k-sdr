# Cyclic prefix on the MAC path: how close to an arbitrary continuous waveform
No contact with the unit. Everything numeric here is SIMULATED (repo encoder `eht_stream.py`/`eht_tx_fixed.py`: scrambler, LDPC 5/6, 4096-QAM, FCS;
MCS13, 28-48 symbols, no hardware noise) unless marked. Scripts and logs: sim1..sim7 in this directory. Error = error power / wanted power over the WHOLE time
(CP, pilots, null tones included), best complex gain, unless "ideal points" is said. PPDU preamble and the 1 ms gap are NOT included.

## 1. Registers and descriptors
- No CP-off encoding exists in public code: GI is 0.8/1.6/3.2 us for HE/EHT (mt76 mt7996/debugfs.c:1112-1117) and 0.8/0.4 for HT/VHT; the repo's 0.8 of 13.6 (5.9 %) is already
  the smallest share (HT/VHT 0.4 of 3.6 = 11.1 %, legacy 20 %). Greenfield changes the preamble only, LTF size the training only. A slower clock or narrower band scales CP and symbol alike.
- GI and LTF are 2-bit fields: LWTBL DW5 GI_EHT [25:24], LTF_EHT [23:22] (WF_LWTBL_BESRA_c_header.h:1032-1041); TXV3 HE_GI [27:26] at 0x8328a83c (macF report). Code 3 is reserved.
  The repo's tools use DW5 = 0x0040081f / 0x00400d1f (GI 0); GI 3.2 was seen too. No record of code 3. What it does is unknown; the best plausible case is 0.4 us (-15.2 instead of -12.3 dB).
- No register name in the MediaTek header copy (bn1_phytx_ctrl.h, bn0/wf4_phydfe_ctrl.h) mentions GI, CP or symbol windowing for TX. Named words outside the scanned b000..b0fc that touch the TX
  time domain: TXTD_MISC 0x8328c050 (TXTD_OUT_MODE [31]), TXFE HE_MANUAL/HE_FORMAT_EN chain+0xd058 [31:30], TX_LATENCY_* 0x8328e220.. (delays, zero counts). Untested; no evidence they touch the CP.
## 2. Cost of the CP, and a free 1-1.8 dB
Every transmitted symbol obeys s(t) = s(t+12.8 us) for the 0.8 us CP. Least-squares error for a target x: (1 - Re rho)/17, rho = correlation of x in the CP slots with x 12.8 us later.
Unrelated: 1/17 = -12.3 dB. Today's encoder copies the body and ignores the CP: 2/17 = -9.3 dB. Averaging CP and tail before the FFT gains 3 dB of the CP part.
| noise 306 MHz, real encoder | data tones | whole signal |
|---|---|---|
| today (body, clip quantile .995) | -14.3 | -6.6 |
| least squares, clip .90-.95 | -14.7..-15.3 | -8.3..-8.4 |
The clip level matters since pilots have fixed power: at .995 the data sit 5 dB below full level, so pilots weigh 5 dB more. The README's -10..-14 dB is on the data tones only.
Joins: s must step by x(CP)-x(tail) somewhere in each symbol. Weighting (sim7) only moves or spreads the step; least squares halves each and has the lowest error.
Free tones outside a wanted band can push the error out of it only for narrow bands: B 1 MHz -38 dB in band (helper power -6 dB), 2 MHz -25 (0 dB), 5 MHz -16, 20 MHz and up -13. Ideal points.
## 3. Classes (CP only, ideal points | whole signal, real encoder)
| class | CP only | real encoder |
|---|---|---|
| any waveform with period 12.8 us or 12.8/n (codes, repeated chirps, multitone on 78.125 kHz) | exact | noise-like -10.2; flat 305 MHz sweep per 12.8 us -12.0 (rest: pilots, nulls, encoding) |
| the same times a slow chirp of m tones a symbol | as chirp below | m=1 -12.0, m=5 -11.4 |
| own OFDM 4096+256 aligned, SC-FDE with 0.8 us CP per 12.8 | exact | not run |
| CW, offset d tones from the grid | (1-cos 2 pi d)/17: d .02 -33, .05 -25, .1 -19.5, .5 -9.3 | about 0 dB, see below |
| tones on 1/13.6 us (73.5 kHz) or period 13.6 us | -12.3 on average; exact only at multiples of 1.25 MHz | |
| chirp, slope m x 5.745 MHz/ms, integer m, best start frequency | m=1 -34.8, 2 -28.8, 3 -25.3, 5 -21.0, 10 -15.5, 17 and up about -12.3 (exact again at n x 320 MHz per 12.8 us) | about 0 dB, see below |
| chirp, other slope | -12.3 (m .25, .5); wrong start frequency at small m: -9.3 | |
| noise, unrelated OFDM (2048+144, 4096+288), code of another period | -12.3 to -12.7 | -8.4 (noise) |
**Sparse signals fail for another reason.** 4096-QAM has no zero point and 1/6 of the bits are parity, so one tone or a slow chirp comes with a floor about 36 dB below it in every
78 kHz over 306 MHz: whole-band error about 0 dB, and each of the 64 pilots is only about 5 dB below a CW. Dechirped, the error is -16..-27 dBc inside 100 kHz and -7..-11 dBc inside 1 MHz.
Chirps also vanish while crossing the null gaps (up to 23 tones = 1.8 MHz). Dense spectra are what this path is good for.
## 4. Two transmitters, external combiner
A sends x, B (offset in time) sends everything A misses: CP slots, A's known encoding error, pilots, nulls. Noise 300 MHz, both bit-exact, clip levels tuned.
| B relative to A | ideal B | encoded |
|---|---|---|
| (A alone) | | -8.4 |
| half a symbol, LO +30 tones (2.3 MHz) | -17.9 | **-15.9** |
| half a symbol, same LO | -13.7 | -13.0 |
| 1.6 us, LO +30 | -17.6 | -15.2 |
| 0.8 us, LO +30 | -15.1 | -13.5 |
| no delay, LO +30 | -11.7 | -10.8 |
B runs 9 dB below A. Tolerance (best case): 10 deg -15.3, 20 deg -14.0, 45 deg -10.2; 0.3 ns -15.4, 0.5 ns -14.6, 1 ns -12.2, one sample -6.1 (worse than A alone);
+-1 dB -15.6; frequency error under ~500 Hz over 300 us (sim4). Unknown hardware error on each path of -12 dB: A alone -7.0, A+B -10.6; -20 dB: -8.2 / -14.5.
- Two chains of ONE PPDU cannot do it by themselves: same symbol clock, CPs coincide. They need a delay line in one arm (0.8 us = ~165 m, 6.8 us = ~1.4 km of fibre) and share the LO (-13.0 at best).
- Two bands need: band 1 transmitting EHT-320 on band 2's channel (not shown), and a start offset known to ~0.3 ns, repeatable, before the payload is computed (unknown).
- Fillers: a perfect 16 MHz fc08 path improves -7.7 to -8.0 dB. The DPD table takes ~10 M words/s, 8 words per CP slot, against ~245 complex values: useless as a filler [estimate].
## 5. Impossible in principle on one chain
An arbitrary 306 MHz waveform better than -12.3 dB, however good the encoder. Pilots and the 112 null tones add to it. Only signals that repeat after 12.8 us in the CP slots escape.
