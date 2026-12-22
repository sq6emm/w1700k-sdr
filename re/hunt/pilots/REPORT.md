# Pilots removed from the EHT-320 signal at one port, by steering (2026-12-22)

**Verdict: yes.** Two streams + a beamforming profile written by us cancel all 64 pilots at chain 0. No data tone is lost. The pilot tones become
empty; they do not become ours. Preamble, CP and the ~1 ms gap are unchanged. No waveform of our own has been sent this way yet (random payload only).

## Method that works
Row 0 of the steering matrix = (1, -conj c(k))/sqrt 2, c(k) = the 400 ns cyclic shift of stream 2 (32-tone period). Both streams carry the same pilots,
so they cancel; data give (s1 - s2)/sqrt 2.
- Rate word NSS 2 ([13:10] = 1). LWTBL DW3: PFMU index [15:8], TBF_EHT [30]. TXV then shows it (word 0 bit 11, word 9 = index).
- PFMU memory port, band 2 PHY (BN = 0x83280000). Found in the stock TESTMODE WM: e00acede (command), e00ad114 (tag 1), e00ad1e8 (tag 2), e00ada48 (data):
  - BN+4 and BN+8 |= 0x1fffe while accessing (e00addba)
  - command BN+0x5004: entry [9:0], profile [19:10], 0 data / 1 tag1 / 2 tag2 [21:20], [26] = 1 (beamformer), [30] read, [31] write
  - write data BN+0x5008..501c (words 0-5), 51a4..5200 (6-29), 5900.. (30-59; this last range found by probing, [measured])
  - read data BN+0x5020..5038 (0-6), 513c..51a0 (7-32), 540c (33), 5700.. (34-66)
  - 14 words per 80 MHz segment; phi11 [8:0] psi21 [15:9] phi21 [24:16] psi31 [31:25] of word 0, phi22 [24:16] psi32 [31:25] of word 3
    (mt7990_cr.h txbf_seg0_angle); phi = (code+.5) pi/256, psi = (code+.5) pi/256
- Enable as stock: BN+0x5000 |= 2, 0x5230 |= 0x418, 0x5490 bit 31 = 0.
- **BN+0x5254 bit 19 = 1: smoothing/interpolation bypass** (production WM e012d612 -> e00abf34, UNI_CMD_BF_CFG_PHY SmthIntlBypass).
  Without it the hardware keeps ONE phi22 per 80 MHz segment and nothing works.
- Tag1: Nr 3, Nc 2, LM EHT, DBW 320, eBF, rows 0-3. Angles: psi21 = code 64 (45 deg), phi22 = 11.25 deg x tone + 180, others 0. phi22 needs Nr = 3 (Nr = 2 has only a row phase).
- Chain 2 (and 1) must not radiate: A-die chain regs 0x010 = 0x23c1, 0x011 bit 31 = 1 before the transmitter opens (`hold()` in e11lib.py).

## Measured (band 1 receiver, chains 1 and 2 in standby, so only port 0 is seen)
| case | pilot / neighbouring data power, 64 pilots |
|---|---|
| 1 stream (baseline) | 0.0 dB (p10 -0.2, p90 0.2) |
| 2 streams, plain, port 0 | 0.0 |
| 2 streams, steered to ADD (control) | +2.9 (p10 2.5, p90 3.2; theory +3.0) |
| 2 streams, steered to CANCEL | median -16.9, mean -13.8, worst -5.2 |
| same, coherent (pilot-like) part only | median -24.2, mean -21.9, worst -13.9 |
| same, outside the third 80 MHz block | total mean -17.2, coherent mean -24.8 (about the estimator's own floor) |
The total is limited by the receiver: tones that carry nothing read -14..-17 dB here, and the third block has a coupling notch. MCS 4, 7, 9, 11, 13 give the same
(total median -16.2..-17.1). 200-symbol PPDUs, up to 1.96 MB at 2 x MCS 13, no PHY abort. A 300-symbol 2 x MCS 13 PPDU (2.94 MB) gave no PPDUs in 6 loads.

## Paper analysis, checked
- EHT pilots are identical on all streams, before the per-stream cyclic shift. Checked: plain two streams through both ports, and 45 deg steering:
  pilot power follows 1 + cos(2 pi k/32), fit rms 0.08, T = 400 ns.
- So a flat (1, -1) row is not enough: it nulls only tones where the shift is +-180 deg.
- One stream (Nr 2, Nc 1): psi = 90 deg at the pilots empties port 0. Only entries tone+3 (tone = 0 mod 4) are read, amplitudes interpolated over 4 tones, `ngroup` ignored.
  Pilots at +-152, 220, 400, 468 fell to -11..-21 dB, but tones +-1/2/3 lose 10.4/5.5/2.2 dB. Pilots at 2 mod 4 need two entries and lose more. Inferior.
- Data freedom with two streams: (s1 - s2)/sqrt 2 of two QAMs: twice the bits a tone, 3 dB more peak. The gain in waveform error is NOT computed or measured.
- SPE index: 0 = chains 0,1 in order, 1 = chain 1 first. Not swept further (it would key chains 2, 3).

## Commands (in eht/tools, PYTHONPATH=<repo>/host)
`acload.sh`; `e1.py 1,0 1,1 2,0` (baselines); `bf.py`, `bf2.py`, `bf3.py` (memory, no TX); `e9.py 0 1 2 3` (grid); `e10.py` (1-stream nulls);
`e13.py`, `e14.py` + `a13.py` (phi22, bypass); `e15.py` (**the result**); `e16.py` (repeat, coherent part, MCS). Data: e*.npy.

## State left
Band 2 reloaded and good, transmitter closed (ARB_SCR 0xf0007100), A-die overrides 0. Slip: a failed `cd` put x.py, q.py and a string dump into <repo>/re; moved out at once, nothing overwritten.
