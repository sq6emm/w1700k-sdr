# MT7996 EHT-320 captures vs. the ehtmodel: findings

Static analysis of `vec_*_s5d.npz` (band-1 RX at 320 MS/s, the same centre and reference clock, an unknown static coupling).
The corrected model is in `model/` (`eht_tx_fixed.py`, `eht_paint.py`, `gen.py`, `selftest.py`, `test_fixed.py`).
The original `../ehtmodel/` was not touched.

## Timing (µs from L-STF start, confirmed by CP correlation)
| field | start-end |
|---|---|
| L-STF, L-LTF, L-SIG, RL-SIG | 0-8, 8-16, 16-20, 20-24 |
| U-SIG (2 sym) | 24-32 |
| EHT-SIG (2 sym, MCS0) | 32-40 |
| EHT-STF | 40-44 |
| EHT-LTF 4x (GI 3.2) | 44-60; data at 60+16n |
| EHT-LTF 2x (GI 0.8) | 44-51.2; data at 51.2+13.6n |

- PE = 0 for every capture.
- Number of data symbols: bcast 5, gi08 5, mcs13_4890 1, mcs13_9790 2.
- L-SIG decodes at 6 Mb/s with parity OK. Lengths: 87, 72, 33, 42. These fit `ceil((TXTIME-20)/4)*3-3`.
- U-SIG decodes with CRC OK and is identical in every capture:
  - EHT, 320-1, DL, BSS colour 0, TXOP 0
  - EHT SU, no puncturing
  - EHT-SIG MCS0, 2 EHT-SIG symbols
- EHT-SIG is **not** decoded. Its content is identical on all 16 x 20 MHz copies. The best interleaver/layout tried still has 15-20 wrong coded bits out of 104.

## Hypotheses checked on MCS0 (gi08: 18 clean PPDUs; bcast: 1 PPDU)
| item | result |
|---|---|
| 996-RU pilots (HE ±24,92,158,226,...) | **WRONG.** Hardware uses ±18,86,152,220,266,334,400,468 in every 80 MHz subblock. Fixing this cut LDPC corrections from 50-90 to 0-12 per codeword. |
| gamma_on_data | **False.** EHT-LTF, data and pilots carry no per-20 MHz rotation. |
| seg_mode he, ascending, forward, D_TM 20, chunk 1 (BPSK) | confirmed (parity oracle 0.825 vs about 0.5 for every alternative) |
| LDPC plan: L=1944, ncw 9, nshrt 416, npunc 416, a=1, npld 8332, extra_bits_first, shortening position | confirmed. All codewords converge, and the shortened bits decode as 0 without being forced. |
| nsd_short 984 | confirmed (TXV length 1039 = floor((npld-16)/8)) |
| pilot sequence rotate8, z = 4 + N_EHT-SIG = 6 | confirmed: 319/320 pilot signs agree; MCS13 consistent |
| post-FEC pad | **null.** Tones that carry only pad bits have \|D\| about 0.21 vs 0.93. New option `post_fec_pad='null'` (default). |
| scrambler eht11 x^11+x^9+1 | confirmed. SERVICE keystream is 0101010001000000. |
| SCSEED to state | 0x5d gives state 0x5df = (SCSEED<<4)\|0xF. One data point; helper `seed7_to_state`. |
| delimiter CRC-8 of gen.py | **confirmed** on both captured delimiters |

When the decoded PSDU is re-encoded with `eht_tx_fixed`, the data-tone signs agree 99.0-99.6 % per symbol (the misses are weak tones). Pilots agree 98-100 %. The PHY-pad bits differ: the hardware uses `10` at bits 8328-8329, where the model puts `00` (new param `phy_pad_bits`).

## What the hardware sent (descrambled, PSDU bytes)
- gi08 (unicast retry): `60 42 f9 4e | 70 2a 00 00 a5 7c b6 91 34 d4 63 91 33 4a ...`
  - Delimiter: EOF 0, length field 0x1098 = 4248.
- bcast: `61 52 88 4e | 70 22 00 00 a5 7e 96 81 26 d4 e3 91 ...`
  - Delimiter: EOF 1, length field 0x1498 = 5272.

The delimiter CRC and signature are valid in both. Neither length field equals the 1004-byte MPDU.

Byte 5 differs by 0x08, which is where the Retry bit sits. Bytes 6-7 (Duration) are 0.

**Problem:** after the delimiter, nothing matches the host MPDU:
- The frame-control bytes read `70 2a`, where `88 08` was expected.
- No address, SNAP or body counter appears in any bit order or alignment.
- No valid CRC-32 FCS appears at any start offset or length.
- No second delimiter or EOF padding appears.
- The keystream implied over the tail is not an LFSR.
- gi08 and bcast differ in about 15 % of bits, spread evenly. This does not fit a convolution of the plaintext difference.

The PHY chain is right: the LDPC codewords are valid and the re-encode matches. So the transform happens in the MAC, above the PHY, for example LWTBL cipher, header translation or a payload taken from somewhere else. Painting therefore cannot control body bits until this transform is known.

## MCS13
- Timing, L-SIG, U-SIG and pilots fit the model.
- The data constellation shows no 4096-QAM grid, even averaged over 20-30 PPDUs on the strongest tones (grid metric ≤0.12).
- A deterministic in-band floor at about -10 dB (seen on null tones; it scales with the local channel, so it comes from the TX side) and a BPSK EVM of -4 to -7 dB with known data make 4096-QAM undemodulable.
- **Not verified:** QAM bit mapping, normalisation, QAM segment parsing, LDPC for MCS13.

## Broadcast PPDUs 0-4 (snapshot 6)
These show power spikes at 34-37 µs and 62-66 µs and do not decode, although their L-SIG and U-SIG are the same as PPDU 5's. The cause is unknown.

## Captures that would unblock
1. Any MCS with a cabled path, an attenuator and lower TX power or backoff, to find out whether the -10 dB floor is TX compression. Then MCS7, 9, 11 and 13 to verify the QAM mapping step by step.
2. A frame sent with no LWTBL cipher, a known all-zero body and an unprotected data frame, plus a raw dump of the TXD/TXP. This is needed to explain the post-delimiter bytes.
3. Two or three other SCSEED values, to confirm `seed7_to_state`.
4. Any EHT-SIG reference, for example from a commercial EHT AP.

## Scripts
- Pipeline:
  - `rxlib.py`, `ppdu.py`: detection and extraction
  - `eq*.py`, `signs.py`: channel and equalisation
  - `oracle.py`, `ldpcdec.py`, `dec0.py`: layout and decoding
  - `reencode.py`: model vs. capture
- Signal fields: `sigdec.py`, `ehtsig*.py`
- Other checks: `pilots.py`, `tonefind.py`, `delim.py`, `delimscan.py`, `fcsscan.py`, `tailpad.py`, `deconv.py`
- Run any script with `./run.sh script.py args`. Outputs go to `out/`.

## Session-2 captures (zero / ff / cnt_s2a / cnt_s7f; script `mac.py`, `rmschk.py`)
- All four decode cleanly: every LDPC codeword converges and the shortened bits come out as 0.
- **The four descrambled PSDUs are bit-identical**, whether the body is zero, ff or the counter.
  - The 1039 bytes on air do not depend on what the host writes.
  - None of the host's bytes appear anywhere in them, header included (`88 00 ...` is absent).
  - The first bytes are `40 42 d3 4e | 60 28 00 00 b5 7c b6 00 26 f4 63 11 93 ca ...`. They are saved in `out/onair_session2.bin`.
- **Delimiter:** valid CRC-8. EOF is 0. The length field reads 0x1090 = 4240 in VHT/HE form, or 1060 in HT form (B4-B15). Neither form matches the 1000-byte MPDU, and the 4240 form is larger than the 1039-byte PSDU. Session 1 read 4248 (HT form: 1062).
- **Session 1 vs session 2:** 1238 of 8312 bits differ (15 %), with no structure by bit position, 32-bit word or 128-byte page. The two captures from session 1 differed by the same amount.
  - This fits a buffer the host never writes that holds power-up SRAM contents: mostly stable bits plus some unstable ones, a ones density of 0.45, and stable within one power-up.
  - The MAC still builds the delimiter itself, since the CRC is valid despite the bit flips. So it probably takes the length from a stale TXD in that same buffer.
- **Waveform:** our PPDUs have the same power in all captures (data rms 0.147). The capture-level rms differences come from other bursts in the snapshots.
- **seed7_to_state is confirmed:** 0x2a gives 0x2af and 0x7f gives 0x7ff, both matching the decoded SERVICE. The npz `seed` field says 93 in all four files, so that metadata is wrong.
- **Conclusion:** the MAC fetches the TXD and frame from a different place than the host writes through the PLE window at `fid<<15`. No byte permutation explains the output, because the output does not depend on the input at all. Next steps:
  1. Read the window back after writing.
  2. Search a dump of PLE SRAM (all FIDs and pages) for `onair_session2.bin` to find which page the MAC actually reads.
  3. Or fill the whole PLE with address-tagged words and capture once: the on-air bytes then name the page and offset.

## Short frames (len64 / len120 / len300, session 3; `short.py`, `short2.py`)
- All three decode cleanly: every codeword converges and the shortened bits come out as 0. The scrambler state is 0x5df.
- **Not our bytes.** At most 4 bytes per frame match the host MPDU + FCS, and the FCS is wrong in all three.
- The three on-air PSDUs are bit-identical over their common length, so they are again the same stale buffer.
  - Delimiter `60 42 f9 4e`: CRC valid, EOF 0, len 4248 (HT form: 1062). This is the same delimiter as session 1.
  - Header `70 28 00 00 b5 7e be 01 34 d4 e3 91 ...`.
  - The bits differ from sessions 1 and 2 by 14-15 %, which fits power-up SRAM that the host never writes.
- So the problem is not linked pages: even a single-page 64-byte frame comes from the stale buffer.
- TXV10 (PSDU length) = host MPDU + 53/58/62 (and +39 for the 996 B frame). That is not MPDU + FCS + delimiter (+8).

## single_uc64 (C_EN_QUEUE_1 = fid<<16|fid; `short.py single_uc64:121`, `uc64.py`)
- The capture decodes cleanly. It is **still not our bytes**: 66 of 68 bytes are wrong and the FCS is wrong.
- Delimiter `60 72 dd 4e`: CRC valid, EOF 0, len 7320 (HT form: 1830).
- Header `70 28 00 00 a5 7c b6 00 36 d4 63 95 ...`.
- It differs from the earlier stale buffers by 14-16 % of bits, far from the 50 % expected for unrelated data, so it is the same power-up-SRAM region again.
- Changing the queue end value did not change which buffer the MAC fetches.

## ft3_uc64 (PKT_FT 3 in TXD DW0 and in ALLOCATE_2; `ft3.py`)
- The capture decodes cleanly (0 corrections). It is **still not our bytes**: 66 of 68 bytes are wrong and the FCS is wrong.
- Delimiter `60 72 dd 4e` (len 7320), the same as single_uc64.
- Header `70 2a 00 00 a5 5c 36 00 36 d4 e3 91 ...`.
- It differs from the earlier buffers by 13.5-15 % of bits, so it is the same stale region.
- There is no correlation with the 96 B read at window 0x1fff<<15: no full-overlap alignment beats chance in either bit order or with dword swapping, and that read is 87 % ones against 0.44 on air.

## cttxp (CT TXD + hardware TXP, stock test-mode layout; `cttxp.py`, `cttxp2.py`) — OUR BYTES ON AIR
- **uc64: correct.** The PSDU (121 B) consists of:
  - Delimiter `40 04 47 4e`.
  - The MPDU `88 08 00 00 00 11 22 01 02 f3 02 'SQ6EM' ...`, identical to the host's except FC byte 1 = 0x08: the **MAC sets Retry**.
  - A new FCS, **recomputed by the MAC** and valid over the Retry-set header.
  - Then `00 00 14 4e` null delimiters up to the end of the PSDU.
- **Delimiter format, measured:** EOF (B0) = 0, even for this single unicast MPDU. The MPDU length (including FCS) has its low 12 bits in B4-B15 and its high 2 bits in B2-B3, so `40 04` = 68 and `80 3e` = 1000. The CRC-8 rule is as before. `gen.py` is fixed: it reproduces both delimiters byte for byte, and a new `eof=0` option matches the hardware.
- **uc996: partly correct.** The delimiter `80 3e 72 4e` (1000) is correct.
  - MPDU bytes 0-319 (exactly 5 x 64 B pages) are wrong. They are mostly-ones stale data that looks like the 0x1fff window read (bits differ by 15 %), and they apparently vary between retries: LDPC codewords 0-2 do not converge when the PPDUs are averaged.
  - Bytes 320-995 are ours. The FCS at the end is wrong, as expected when the leading bytes are corrupted.
  - The MAC fetches pages 0-4 of the frame from the wrong place: it looks as if only part of the page chain is followed.
- **Painting consequences:**
  - The PSDU tail is known: `00 00 14 4e` repeated.
  - The Retry bit and the FCS are set by the MAC and can be predicted: FCS = CRC-32 over the MPDU with Retry = 1.
  - The PSDU length is chosen by the MAC (TXV10), not the model's `psdu_len_for`. So paint should treat the MPDU length as free and the trailing null delimiters as constants.

## cttxp_off512_uc996 (frame at buf0 = base+512; `off512.py`)
- The result is identical to the +64 case. The delimiter `80 3e 72 4e` is correct.
- **MPDU bytes 0-319 are wrong** (mostly-ones stale data, `ef af 00 00 ff 73 f7 ff ...`). Bytes 320-995 are all correct.
- The FCS is wrong. It probably varies per retry along with the stale bytes, which would explain why LDPC codeword 8 does not converge when the PPDUs are averaged.
- So the bad 320 B depend on the position within the frame (the first 5 x 64 B), not on the buffer address.

## cttxp length sweep (uc300 / uc600 / uc1500; `lenrule.py`, `lr2.py`)
- **uc300 and uc600 are fully correct**: all LDPC codewords converge, the FCS is valid, and the only changed byte is the MAC-set Retry bit. Delimiters `00 13 7a 4e` (304) and `c0 25 46 4e` (604).
- **uc1500** (PSDU 1529, delimiter `00 5e 92 4e` = 1504):
  - **MPDU bytes 512-831 are stale** (320 B).
  - The header bytes 0-25 are **host bytes 512-537**, with Retry, Duration = 0 and SeqCtrl = 0x000c rewritten by the MAC.
  - Bytes 26-511 and 832-1499 are correct, apart from 3 single-byte bit errors. The FCS is wrong.
- **Rule so far:**
  - The bad block is always 320 B (5 x 64 B), whatever the buffer address.
  - It starts at frame offset X: X = 0 for 996 B and X = 512 for 1500 B.
  - The MAC also takes the 802.11 header from offset X. For 996 B the header therefore comes out stale too.
  - Frames of 600 B or less are clean. Fits consistent with the data: X = 512*floor(len/512) - 512, and the defect appears only when len - X > about 676. This is not proven.
- **The stale content is the PLE window of fid 0x1fff.** The first 64 B of the bad block differ from the coordinator's 0x1fff read by only 9-10 % of bits, which fits slowly drifting uninitialised memory; unrelated data would differ by about 50 %. 0x1fff is the value in the CT TXD DW7 (0x1fff0000), the next-FID or end-of-list field. The MAC appears to follow it for 5 pages.

## cttxp_dw70_uc996 (DW7 = 0; `dw70.py`)
- No change: MPDU bytes 0-319 are still stale and the FCS is wrong. The delimiter `80 3e 72 4e` is correct.
- The stale block still matches the 0x1fff window (first 64 B differ by 9.8 % of bits) and the earlier uc996 stale block (10 %). It is not fid 0: there is no TXD or 88 00 header pattern.
- So the TXD DW7 is not what makes the MAC fetch from 0x1fff.

## fbuf (buf0 in WM CRAM 0xe0100000 + (fid%64)*0x2000; `fbuf.py`, `fbuf2.py`)
- uc996 and uc1500: every LDPC codeword converges, the delimiter is correct (1000 / 1504) and the FCS is **valid** (the content is stable across retries). The null-delimiter tail is present.
- **The whole MPDU is foreign**: 990 of 996 and 1492 of 1500 bytes differ from the host frame.
  - The content looks random: ones density 0.49. The two captures are unrelated to each other (49 % bit difference) and to the 0x1fff stale block.
  - No 8-byte chunk of the host frame appears anywhere, as-is, dword-swapped or bit-reversed.
  - Heads: `82 6f 00 00 06 02 f2 40 ...` and `1c 8a 00 00 c0 2a 2a 37 ...`.
- The MAC fetches the whole frame from buf0 (no split at 320 B), but the CRAM at that address does not hold what the host wrote. Either the host write misses that address, or buf0 is translated differently.

## fbufev_uc996 (CRAM buf0 + D-cache eviction; `fbufev.py`) — FULL 996 B FRAME CORRECT
- Every LDPC codeword converges. The delimiter `80 3e 72 4e` (1000) is correct, the FCS is valid, and the null-delimiter tail is present.
- The MPDU equals the host frame byte for byte, except the MAC-set Retry bit (FC byte 1 = 0x08).
- The earlier random content was stale DRAM behind the write-back WM D-cache.

## Paint bodies for hardware (`model/pbgen.py`, notes in `out/pb_notes.txt`)
- The model assumes what the MAC does: delimiter EOF 0 with split length, header with Retry set, FCS over the Retry-set MPDU, scrambler state 0x5df.
- The frame length is chosen so that PSDU = `psdu_len_for(nsym)`, so there is no MAC padding.
- Every file is self-checked: the MAC-built PSDU equals the paint PSDU, it encodes and decodes, and H c = 0.

| file | mcs | nsym | frame len (no FCS) | body | PSDU | delimiter | model contrast |
|---|---|---|---|---|---|---|---|
| pb_mcs13_1.bin | 13 | 1 | 4890 | 4864 | 4898 | e431024e | 35.9 dB |
| pb_mcs13_2.bin | 13 | 2 | 9790 | 9764 | 9798 | 28649b4e | 35.9/36.0 dB |
| pb_mcs9_2.bin | 9 | 2 | 6523 | 6497 | 6531 | f4972b4e | 23.5/23.3 dB |

- The model frame lengths match the earlier hardware MCS13 captures: 4890 B gave 1 symbol and 9790 B gave 2.
- `contrast.py CAPTURE NSYM [MASK]` measures the bar contrast from a capture. It reads about 0 dB on unpainted captures. Expect the measured contrast to be capped by the TX in-band floor at about -10 dB.
- MAC PSDU-length rule: TXV10 = the largest PSDU with the same (nsym, a). This fits 5 of 6 MCS0 points; 600 B gave 611, not 672.

## 1-symbol paint bodies under the 4000 B MAC limit (`pbgen.py short`, notes in `out/pb_notes_short.txt`)
- pb_mcs9_1.bin: MCS9, frame 3256 B, PSDU 3264, delimiter c0cb044e, 8 x 20 MHz bars, model contrast 23.3 dB.
- pb_mcs10_1.bin: MCS10, frame 3665 B, PSDU 3673, delimiter 50e56b4e, 8 bars, 29.6 dB.
- pb_mcs9_1_sq.bin: MCS9, frame 3256 B, bar code "SQ6EMM" (start 101, 48 ASCII bits MSB first, stop 101; 54 segments of about 72 tones, low to high frequency), 21.1 dB. Use the `_sq_mask.npy` with contrast.py.
- MCS11 1 symbol needs a 4073 B frame, which is over the limit, so it was skipped.

## Painting verified on hardware (`paintplots.py`, `qamdec.py`; plots in `plots/`)
- **Bar contrast** (median dB on minus median dB off, PPDU median, LTF/data gain corrected with an unpainted capture): MCS10 13.6 dB, MCS9 13.1 dB.
- **Bar code:** decoded back from the hardware capture as "SQ6EMM", 0 of 54 segments wrong, using a local threshold (+-6 segments). A single global threshold gives 3 errors in the 40-80 MHz region, where the TX floor raises the "off" level.
- **QAM mapping** (pb_mcs9_1, pb_mcs10_1):
  - Encoding the same PSDU under each alternative (msb_first False, IQ swapped, seg_chunk_mult 2 or 4) gives a local-gain EVM of +13..+30 dB. The model default gives -2..-4 dB, so the **default mapping and segment parser are right**.
  - Re/Im signs on bright tones agree 99 %. The per-bit BER is lowest for the magnitude MSB.
  - **No LDPC codeword converges** (0/17 at MCS9, 0/21 at MCS10): the averaged EVM of -4 dB, the same TX in-band floor, is about 25 dB short of what 256/1024-QAM need. The decoded bytes therefore cannot be checked against the body; only the mapping is verified.

## 2-D picture "SQ6EMM" (`model/colgen.py`, `img2d.py`)
- 36 columns (5x7 font, x2 vertically: 14 rows of 22.86 MHz, row 0 = +160 MHz), **15 unique MCS10 1-symbol bodies**: `out/col_00..14.bin` + `_mask.npy`. The column order is in `out/col_seq.txt`, the notes in `out/col_notes.txt`, and the target in `out/col_img.npy`.
- Each frame is 3665 B and each PSDU 3673 B.
- col_03 is all-off: model mean |X|^2 = 0.012, i.e. -19 dB versus uniform QAM. col_12 is all-on (+4.5 dB).
- `img2d.py` does not normalise each column, so all-off and all-on columns keep their level. Run: `./run.sh img2d.py $(ls vec/vec_col_*.npz | sort)`. It was tested on 4 existing captures (`plots/paint_2d_test.png`).

## col_12 (all-on) failure (`col12chk.py`, `col12b.py`, `model/col12fix.py`)
- The five col_12 captures (columns 18, 24, 28, 30, 34) match no mask (r <= 0.12). Their spectrum is flat and low (median -10 dB, versus about +4 dB for painted "on").
- **Cause: the painted all-on body is degenerate.** Every tone sits at the maximum magnitude with phases that line up, so the model time-domain symbol has a PAPR of **35 dB**, an impulse; normal bodies are at 9-13 dB. The TX clips it: the measured data rms equals the L-LTF level (1.03) and the measured PAPR is 8.6 dB, so the spectrum is destroyed.
- Painting all-on without steering, or with another seed, is just as degenerate (PAPR 34-35 dB).
- **Fix:** `out/col_12b.bin` is a random-byte (uniform QAM) body: model PAPR 9.1 dB, <|X|^2> 0.99, about 4.5 dB below painted "on". The new order is in `out/col_seq_b.txt`, the target in `out/col_img_b.npy` (those columns at 0.7).
- Columns 18, 24, 28, 30 and 34 need recapturing with col_12b. `plots/paint_2d.png` has been rerendered against the new target but still shows the old col_12 captures.

## RX IQ-image hypothesis: rejected (`iqtest.py`, `evmdiag.py`)
- **Image fit:** per PPDU and per 16-tone block, Y[k] = A X[k] + B conj X[-k], with X known from the re-encode.
  - fbufev_uc996 (MCS0, 18 PPDUs x 5 symbols): EVM -4.2 dB with and without B; |B/A| = -24.8 dB.
  - pb_mcs10_1: -4.8 dB becomes -5.1 dB.
  - The image exists at about -25 dB but is not the floor.
- **Mirror test:** off tones whose mirror tone is painted on are not systematically brighter. The difference runs from -1.5 to +4.5 dB depending on the capture, confounded with frequency region (bar code: -8.1 vs -7.8 dB).
- **Where the error does come from** (fbufev, known X):
  - A per-tone gain fitted over 5 symbols still leaves -4.9 dB, and a per-symbol gain doesn't help, so the error is not a channel or LTF estimate problem.
  - Coherent averaging over 18 PPDUs only reaches -7.7 dB: the error is about half random per PPDU (about -7 dB) and half deterministic (repeats with the same frame, about -8 dB).
  - The residual does not correlate with X on the same tone, on adjacent tones (ICI) or in the previous symbol (ISI), all |r| < 0.02.
  - A memoryless cubic or 5th-order term, or clipping at 1.5 rms, improves it by only about 1 dB.
- iqfix.py was not written and paint_2d was not corrected, because the hypothesis did not hold.
- **Captures that would separate TX from RX:** the same frame with RX gain or attenuation changed by 10 dB, then TX power lowered by 10 dB; an 80 MHz-BW EHT capture to see whether the error is specific to 320 MHz.

## LNA-index captures (`evmlna.py`, `railpos.py`)
- EVM with known X (16-tone gain blocks): lna0 -4.2 dB, lna2 -1.4 dB, lna4 -3.2 dB (fbufev -4.2 dB). There is no trend with LNA index.
- **Rail:** the ADC rail is �8191 per component (|x| 1.33-1.41 is a corner sample). PPDUs do hit it: a pile-up in the last histogram bin, about 1-3e-4 of samples.
  - The hits are almost all in **L-STF** (288/357, 114/195, 94/116), i.e. AGC settling, plus a few in L-LTF, EHT-SIG and EHT-STF.
  - **Data symbols: 0, 36 and 9 rail samples** out of about 1.3 M data samples per capture.
- **Level:** PPDU rms is 0.189, 0.184 and 0.186, the same for every LNA index, and L-LTF SNR is 34.4 dB in all three. Either the LNA index is not applied or a digital AGC normalises the level.
- **Conclusion:** the floor is not ADC saturation. RX analog compression can't be ruled out while the gain doesn't actually change, so a test needs an external attenuator or a verified gain change.

## 2026-12-21: the floor explained
- The "-4 dB EVM" and "-10 dB TX floor" above are TX compression plus an artifact of the last data symbol (its post-FEC pad
  tones are not null on air; they vary per PPDU). `residual.py`, `lastsym2.py`: symbols 0-3 repeat to -29 dB between PPDUs.
- A phase or gain drifting within the PPDU was tested and rejected (`tvphase.py`). A TX limiter or polynomial explains part
  of the repeatable error (-8.7 to about -11.9 dB, `determ.py`, `gmp.py`); an RX one hardly any.
- Lower TX power removes most of it: `evmpow.py`, `paintq.py`; numbers in ../README.md.
