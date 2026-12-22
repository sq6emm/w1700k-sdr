# DPD tables as a waveform memory (band 0, chain 1) [measured, 2026-12-22]

The TX pattern generator (BN+0xfc00) runs through the chain's DPD stage. Its table turns the generator's amplitude into a
complex gain, so a two-tone from the generator (its envelope sweeps the entries) comes out as a waveform we write: about 200 MHz wide,
continuous, with no preamble, pilots, cyclic prefix or gaps. `iq.py` comes from `re/eht320/tools`, `cw.py` from `tools/txbench`; set `W1700K_HOST` (the unit) and `W1700K_TOKEN_FILE` (its web token). Run with `MODE=usb`
(silent keying; the default 1 kHz tone adds to the signal).

- **Enable:** chain+0xaf00 = 0, +0xaf04 = 0xe3000000, +0xaf08 = 0xaa000000. af04 [29] and af08 [25] are enough for the amplitude; the phase needs more of them (`awg5.py`).
- **Entry** chain+0xa000 + bank<<8 + 4*i: [8:0] signed, gain = 1 + v/512 (0.5..1.5); [26:16] signed phase, about 2048 = 360 degrees.
- **Entries used:** 8; with BN+0xff44 bit 0 set 16 in bank 0. Index = amplitude, changed by the gain BN+0xfd34 (0x80008000 | g<<16, signed), the last entry also takes everything above.
- **Bank:** BN+0xff00 = 0x01100400 | n. One write changes the whole table.
- **Two-tone:** fc00 = 0x82200000 | step<<16 | bin<<8, +-0.625 MHz * 2^step * bin. 0x82230100 = +-5 MHz.
- **Prediction** (`awg8.py`, `awg8fit.py`): a linear model fitted on random tables predicts tables it has not seen to -11.2 dB. Repeat error -52 dB.
- **Streaming banks** from DSP core 0 (`awg9.py`, `awg10.py`): 10 M/s good (random sequence over 8 random tables, 85 of 86 codewords recognised, 99 % of the power in +-103 MHz);
  11.4 M/s has the best coherence (not decoded); from 13.3 M/s up the stream slips although the DSP reports no late write (13.3 M/s: 53 of 86).

Limits: 16 free values a table, and the envelope is symmetric in time, so the waveform is not free. New information arrives only at the rate of register writes
(~16-20 M/s for the whole PHY). This is a wideband waveform generator / codeword modulator, not a 320 MS/s I/Q stream.
Not tried: bands 1/2, the MemDPD tables (5 x 144 words, chain+0x9000.., no effect in the settings tried), designing a wanted waveform.
