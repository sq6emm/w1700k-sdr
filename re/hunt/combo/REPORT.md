# Chosen 320 MS/s waveform, two streams, pilots cancelled, 0.4 us prefix (2026-12-22)

**Verdict: works, confirmed on air.** Whole-signal error (prefix, pilot tones, null tones included; preamble and pause NOT): band-limited noise -5.8 -> -11.3 dB,
12.8 us-periodic chirp -12.4 -> -14.3, slow chirp -3.4 -> -10.8; a chirp built only from data tones -15.9 -> -21.4. Preamble and the pause between PPDUs remain.

## On air, same metric, port 0 only, band 1 receiver, averaged over n captures (80 symbols a PPDU)
Error / wanted power over the whole data part, after one 192-tap channel fit (from the bit-exact expected signal). Floor = received against expected signal:
receiver noise, other traffic and transmitter distortion together. "Flat" = equalised, every frequency weighted alike, floor power subtracted [inferred].
| waveform | version | model | **on air** | n | floor | flat |
|---|---|---|---|---|---|---|
| noise 300 MHz | today (1 x MCS13, 0.8 us) | -6.7 | **-5.8** | 2 | -22.8 | -7.2 |
| | 1 x MCS13, 0.4 us, new encoder | -9.6 | **-9.4** | 2 | -24.3 | -9.9 |
| | 2 x MCS7, 0.4 us | -10.7 | **-10.7** | 2 | -23.9 | -10.8 |
| | 2 x MCS8, 0.4 us | -11.1 | **-11.3** | 5 | -25.2 | -11.3 |
| | 2 x MCS13, 0.4 us | -11.3 | **-11.4** | 5 | -24.3 | -11.4 |
| chirp 305 MHz every 12.8 us | today | -12.1 | **-12.4** | 5 | -26.8 | -12.4 |
| | 1 x MCS13, 0.4 us | -12.6 | **-13.1** | 3 | -26.1 | -13.0 |
| | 2 x MCS8, level x 0.75 | -13.6 | **-14.3** | 8 | -26.9 | -13.9 |
| same chirp, data tones only | today | -16.4 | **-15.9** | 5 | -25.8 | (floor-limited) |
| | 1 x MCS13, 0.4 us | -17.8 | **-17.2** | 6 | -26.5 | |
| | 2 x MCS8, level x 0.75 | -22.7 | **-21.4** | 5 | -26.3 | |
| chirp 280 MHz in 136 us | today | -5.2 | **-3.4** | 2 | -20.3 | -6.4 |
| | 2 x MCS8 | -10.7 | **-10.8** | 5 | -23.1 | -10.9 |
| noise 36 MHz wide (-78..-42 MHz) | today | -4.2 | **+2.2** | 2 | -14.2 | -5.8 |
| | 2 x MCS8 | -11.2 | **-8.6** | 5 | -16.1 | -11.6 |
The received metric weights frequencies by the stray coupling (+8 dB at +82..118 MHz, -22 dB at -158..-122 MHz), hence the +2.2: junk outside the wanted band is heard louder.
Also: 200-symbol PPDUs (2.64 ms, 1 175 998 B) -10.9..-11.5 in every 40-symbol piece; a cs16 file of 4 PPDUs looped for 20 s+: all 4 seen, -11.1 each; no MAC/PHY error flags.

## Found on the way
- **Bit order verified** [measured]: LDPC over both streams, stream parser h = N_BPSCS/2 bits in turn, then today's segment parser and tone map per stream. Received = predicted to -25 dB
  (the one-stream floor); a wrong order would give about 0 dB.
- **The pilot agent's profile skews the data.** The PHY interpolates stream 1's weight linearly over 4 tones even with the bypass bit: |stream 2 / stream 1| = 1.00, 1.05, 1.08, 1.06 by tone mod 4.
  Fix: phi11 = -phi22's slope / 2 shares the rotation; ratio then 1.00 on all four (percentiles 5..95: 0.98..1.02).
- **The port signal is a cyclic delay of -64 samples of s1 - s2** (-128 with the old profile): the prefix does not sit where the plain model has it. Unaccounted for, the floor is -12.6 dB. The encoder turns the points back.
- **GI code 3 = plain 128-sample prefix**, no other change.
- **Why two streams help the encoder:** Gray labels are linear in the level index, so flipping the same index bit in both streams leaves s1 - s2 unchanged wherever the bits agree. These free directions
  absorb all LDPC parity and FCSs. Rate 3/4 (MCS8) has nearly enough of them: as good as 2 x MCS13 with 60 % of the bytes. s1 - s2 = 0 is possible, so unwanted tones can be empty.
- **Remaining tone error (-15..-20 dB) was mostly MAC headers** (30 fixed bytes an MPDU). Addresses 1 (except its first byte), 2 and 3 can be chosen by the encoder: the MAC sends them as given. Gains 2-3 dB on the tones.
- **Compression:** chirp at full level: floor -21; 2.4 dB lower: -26.9.

## What limits it now (model, 300 MHz noise: ideal points -11.7)
0.4 us prefix -15.2, 89 null tones about -16.4, 64 empty pilot tones about -17.9, encoder about -20. The encoder is within 0.6 dB of this limit. Signals of period 12.8 us that avoid 153+ tones escape it.

## Not done / caveats
- Channel fitted from the expected signal of the same captures (192 parameters against 338 000 samples). "today" noise and one-stream rows rest on only 2-3 captures.
- One port, chains 1 and 2 in standby. Pause not measured here; the gap work (ODTR, retry) not combined. More MPDUs lengthen it (119 frames for 80 symbols against 99).
- Clip quantile: best 0.94-0.95 for one stream (not 0.93), 0.98-0.985 for two.

## Files
`enc2.py` encoder (1/2 streams, prefix 256/128, delay, free addresses); `gen.py`, `run.sh` (remote ~/work/w1700k-combo); `iqenc2.py IN.cs16 OUT.npz NSYM MCS` any file; `hw.sh OUTDIR FILES` + `hw.py`
(reload, transmit, capture; SECS=, NCAP=; under the lock); `an.py dir=cap2 CASE_WAVE..`, `anm.py`, `anl.py` (error); Log: final.log; the captures are not in the repository.
