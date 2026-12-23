# Towards 320 MS/s transmission without inserts [2026-12-22]

Raw I/Q at 320 MS/s has no known way into the PHY. The MAC path (`re/eht320`) carries a chosen 320 MS/s waveform inside EHT-320 frames; this
directory holds what was done about the parts of the frame that are not ours. Each `REPORT.md` separates measured, simulated and guessed.
All scripts that key the transmitter are for dummy loads. They use the tools in `re/eht320/tools`.

| directory | question | result |
|---|---|---|
| `pilots` | remove the pilots | [measured] two streams and our own beamforming profile cancel all 64 at chain 0, about -17 dB; their tones stay empty |
| `gi` | shorten the cyclic prefix | [measured] the reserved GI code 3 gives 0.4 us instead of 0.8 us (symbol period 4224 samples) |
| `combo` | both at once, with a chosen waveform | [measured] whole-signal error of 300 MHz noise -5.8 -> -11.3 dB (channel fitted on the same captures; preamble and pause not counted) |
| `cp` | limits set by the prefix | [simulated] one chain cannot do better than about -12.3 dB (0.8 us) or -15.2 dB (0.4 us) for an arbitrary waveform |
| `gap` | the pause between PPDUs | [measured] about 16 us + 1.6 us a frame + 36 us timeout + 0.5 us a frame; 263 -> 175 us at 99 frames with ODTR 0x830e40cc = 0x00020004 and a retried PPDU. Two queues do not help |
| `amsdu` | fewer frames in a PPDU | [measured] MPDUs of 16 KB, four times fewer: 202 us of pause at 380 symbols with a retried PPDU, 261 us with fresh ones |
| `final` | everything together | [measured] 93.0 % own signal, -11.2 dB for 300 MHz noise, without end. The usable tool that came out of it is `re/wave320` |
| `dataroute`, `wide` | a faster way for data into the PHY | [measured] none: DSP stores of 4, 8 and 16 bytes all give 17.8 M words/s, MEM_DMA 11.8 |
