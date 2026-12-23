# Endless chosen 320 MS/s waveform: two streams, no pilots, 0.4 us prefix, 16 KB MPDUs (2026-12-22)

**Verdict: works, both ways.** Own symbols (their 0.4 us prefixes included) are 93.0 % of the time in endless streaming of a multi-PPDU file, 94.2 % when one PPDU is retried;
the error over those symbols is unchanged from the 80-symbol tests: -11.2 dB for 300 MHz noise, -14.4 dB for the 12.8 us chirp. Before: 83 %, and -5.8 / -12.4 dB.
What is still inserted: preamble (~60 us) and pause (271 us) after every 4.41 ms, and the 0.4 us prefix in every 13.2 us. The pause stretches the file in time, it does not drop samples.

## Measured (2 x MCS8, GI code 3, ODTR 0x00020004, port 0 only, band 1 receiver; every row 0 MAC/PHY errors)
"Pause": TXD_END -> next TXV, WM 1 MHz clock. "Period": PPDU counter over the run. Error: single shot, 40-symbol windows, one 192-tap channel a window, metric of combo/an.py.
| file | mode | symbols a PPDU | MPDUs | pause us | period us | **own symbols** | **error** | against bit-exact prediction |
|---|---|---|---|---|---|---|---|---|
| noise 300 MHz | retry | 80 | 29 | 67 | 1183.6 | 89.2 % | -11.3 | -23.1 |
| noise | retry | 200 | 73 | 130 | 2830.6 | 93.3 % | -11.2 | -23.1 |
| noise | retry | 300 | 109 | 193 | 4214.0 | 94.0 % | not analysed | |
| **noise** | **retry** | **334** | 121 | 211 | 4680.7 | **94.2 %** | **-11.2** | -22.7 |
| chirp every 12.8 us | retry | 334 | 121 | 211 | 4676.3 | 94.3 % | **-14.4** | -25.7 |
| noise, 4 PPDUs looped | feeder, 8 s | 80 | 29 | ~90 | 1206.6 | 87.5 % | -11.3 | -22.7 |
| **noise, 8 PPDUs (35 ms) looped** | **feeder, 90.2 s, 19 032 PPDUs** | 334 | 121 | ~271 | 4740.3 | **93.0 %** | **-11.2** (worst window -11.0) | -23.0 |
| chirp, 2 PPDUs looped | feeder, 60.1 s, 12 672 PPDUs | 334 | 121 | ~271 | 4740.7 | 93.0 % | **-14.4** | -24.9 |
- Feeder pause is off the receiver (274-276 us off, less the ~3-5 us edges); all others off the WM clock.
- **Order: right.** 20 captures of 13 ms at 40 MS/s, 52 changes of PPDU, 0 out of order, spacing 4740.8-4740.9 us each time (order.log). Only the noise file can show it: the chirp repeats every 32 symbols.
  Over the 90 s, PPDUs started = ended, and the number queued agrees within the queue; every look at the PSDU length gave the planned one (one look per 0.5 s, not every PPDU).
- Calculated, not measured: pause and preamble counted as error against a target that would run without a break: noise -8.5 dB (feeder), -8.9 (retry), before -4.1; chirp -9.8, -10.3, before -6.6.

## Limit: 335-336 symbols a PPDU
- 400 symbols at 2 x MCS8 (2 351 998 B) are cut to 1 968 346 B (335 symbols), at 2 x MCS7 (1 959 998 B) to 1 642 728 B (336). The same symbol count at different byte counts: a time limit, not bytes [measured].
  Fits a MAC that counts GI code 3 as 16 us a symbol against the 5.484 ms PPDU limit [inferred]. 334 symbols are safe; 400 would add only ~0.3 % [calculated].
- A start can be dead (no PPDU at all, no error flag): 300 symbols and 400 at MCS7 each failed once and ran on the next try; same with the old plain mode. Counted (stat.log, plain*.log): two-stream A-MSDU streams 0 dead of 9;
  plain mode 2 of 9 on the new image, 0 of 8 on the original (too few to call a difference). One warm-up failed and the script reloaded by itself.

## Byte map (enc3.py)
Delimiter 4 | header 26 | 4 pieces | FCS 4. MPDU 16 256 B (pieces 4052 x 3 + 4066), the last one of a PPDU smaller, always 4 pieces. Bytes 12-13 of every piece = piece length - 14, big-endian; everything else in a piece is free.
Header 88 FC1 0000 | 00 11 22 0f 02 f3 | 12 zeros | SN<<4 | 80+TID 00, FC1 = 02 for a fresh PPDU, 0a for a retry.
**Checked by decoding** (d3.npz, one stream, MCS3, queue mode): 6 PPDUs, all 269 code words each, both FCSs good, bytes equal to the prediction for (TID 0, Retry 0) and (TID 3, Retry 0) and to no other combination.
Retry = 1 (TID 0) is confirmed by the match to the prediction on air (-23 dB; wrong bytes would give ~0 dB) and by amsdu/REPORT.md. TID 3 with Retry 1 was not run.
A file for the feeder needs an even number of PPDUs: every other one goes out with TID 3, and the encoder counts on it.

## Feeder (copy only: fw/, patch txa_amsdu.patch, `git apply --check` passes on the repo)
- QUEUE bit 31 = A-MSDU mode: 4 slots a frame, 16-word page, LENS = bytes of an MPDU's pieces in all, SLOTS a multiple of 4 PER, LEAD 0. Without the bit the pages are as before (tests/txa_check.c prints both).
- 43 firmware tests pass. The WM image is the only one of the four that changes. The host must set the PSE quotas and send the warm-up frames first (flib.py `warm`).
- Changing the receiver's rate during a stream stops the feeder: the queue ran empty with STATE still 1. Set the rate first.

## Reproduce
`re/wave320` (the scripts named here were its forerunners and are not in the repository).

## Not done
- Payload changed while streaming (host writing TX_MEM behind the feeder): only looping files. Encoding is ~10 000 times slower than real time anyway.
- 2 x MCS13 with 16 KB MPDUs; a shorter pause for fresh PPDUs; the error in the last 14 symbols of a PPDU (windows of 40 cover symbols 0-319).
- Real output power and spectrum on an analyser: all figures come from the unit's own band 1 receiver.
