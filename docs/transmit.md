# The transmitter

The unit can transmit: CW, SSB, AM, FM, test tones and arbitrary I/Q, from its own web page, on
any of its three bands: band 0 (the MT7976, 2.1-2.75 GHz) and bands 1 and 2 (the MT7977s,
4.6-7.5 GHz), from chain 1 of the band the receiver is on. The page's microphone is the modulation source; an I/Q file can be
played instead. It is for experiments by radio amateurs whose licence allows them, into a load
or an antenna they may use, on a frequency the unit's owner has allowed (below).

Everything here was measured with the unit's own receiver as the analyser: chain 1 transmits,
chain 0 receives what leaks across, at the same LO. Levels are dBFS on that receiver (LNA 2,
LPF 5), not dBm at a connector. [measured, 2026-12; an analyser on the connector is still to
come]

## How it works

The MT7996's transmit path has, per chain, TX LO-leakage words (`MT7996_PHY_TXLO_I/Q`,
RFINTF+0x660/+0x680): a signed byte for each TX gain step that is added to the I and to the Q of
the transmit baseband, so the vendor's calibration can null the carrier. Written at audio rates
they are an 8-bit I/Q DAC whose output the chain's own mixer puts on the LO:

- a constant is a carrier on the LO, a complex tone at f a carrier at LO + f;
- any modulation in the samples (SSB, AM, FM, data) goes out as it is.

The pieces:

| | |
| --- | --- |
| `firmware/stream/txp.h` | the player in our WM: complex 8-bit samples from a ring in the probe page, at 48 kHz, linearly interpolated in four steps, written into every TXLO word of the chain (the hardware picks the one of its gain step). It runs in the control slice, so the stream's producer loses nothing |
| `kernel/w1700k_sdr/webtx.h` | the keying recipe, the power table, the modulators and the CW keyer |
| `kernel/w1700k_sdr/web.c` | keying and unkeying (each word it changes is read and put back), the thread that feeds the player, the checks below |
| `platform/.../web/tx.js` | the page's transmitter panel: the microphone, an I/Q file, the key |
| `tools/txbench/` | the bench the recipe came from |

Keying (`webtx_recipe`): the chain's A-die bank is forced through standby into its TX state
(`CHAIN_OVR`, `CHAIN_EN`), its PA gain made manual, and the band's test-signal generator
configured as the DPD power sweep and started with the word that brings the TX datapath up while
the generator's own output stays silent (BN+0xa004 = 0x41000000). Without the datapath up the
TXLO words do nothing; with the generator's usual start word it radiates a wideband test signal.

## The checks

- **Where.** Nothing transmits unless `/etc/w1700k/transmit` exists; it lists the ranges the
  signal may occupy, one `LOW_HZ HIGH_HZ` a line (`#` starts a comment). Everything the
  transmission can put energy on must lie inside one range: the LO itself (the check plays
  constants there, and what is left of the carrier stays there) and the mode's width around the
  offset (`webtx_span`: SSB 3 kHz to its side, AM ±3 kHz, FM ±(deviation + 3 kHz), a tone ±100 Hz
  around it, CW ±250 Hz, I/Q ±24 kHz). It is checked on keying and again on every change of
  mode, tone, deviation or offset while keyed; a change that would leave the range is refused.
  The player's interpolation images (at 48 kHz minus the signal's offset, 47 dB down for 3 kHz,
  18 dB for 12 kHz) are not counted: keep the offset small. The image ships the file with every
  frequency open (`1 20000000000`), for the experiments; the root is a RAM overlay over the
  image, so an edit on the unit lasts until the next start, and a lasting one is made in
  `platform/rootfs/overlay/etc/w1700k/transmit` and built in. For the 13 and 6 cm bands:
  ```
  2300000000 2450000000
  5650000000 5850000000
  ```
  A transverter's IF out of an amateur band is the owner's line to add.
- **The guard.** The firmware's guard refuses the TX blocks' registers unless its transmit unlock
  ('TXUN') is set; `w1700k-web` sets it when it keys (never the full unlock, which also lifts the
  eFuse and the die wedges), and puts back what was there when it unkeys. The player refuses to
  start without it, and writes only TXLO words.
- **Does it transmit?** About one keying in four leaves the A-die short of its TX state, with every
  register we know reading as when it works [measured]. The receiver tells: TX and RX of a band
  share the synthesizer, so a constant played into the TXLO words lands on the receiver's DC,
  coherently. After keying, the server plays 0, +64 on I and +64 on Q, and reads the receiver's
  mean each time; no response, and the chain is taken through standby again (or the generator
  restarted) and checked again, up to five times. That needs the stream running on band 0; without
  it the transmission goes ahead unverified.
- **The carrier null.** The same three means give the (I, Q) that cancels what the chain sends at
  zero; it is refined twice from what is left. The reference is the receiver's DC with the chain
  keyed but its PA at the lowest code: keying moves the receiver's own DC as well, and where the
  chains couple weakly (5-7 GHz) by as much as a whole full-scale carrier, which the DC from before
  keying would have the null chase [measured]. The carrier ends 35-41 dB below full scale.
- **Watchdogs.** A transmission ends after 10 minutes; a voice or I/Q transmission ends when the
  page sends nothing of what its mode takes for 3 s; the page that keyed closing ends it;
  retuning or reloading the radio ends it. Such an end silences the chain at once (the player
  stopped, the generator's datapath down) and the radio's worker then puts every word back; a
  put-back that fails is tried again every 2 s, and no keying is taken until it succeeds. When
  the feed runs dry, the player plays the null. While a page holds the transmitter, other pages'
  settings and key are refused (a transmission keyed over HTTP has no page and takes them from
  anyone).
- **A web server that dies keyed.** What keying changed is also kept in `/run/w1700k-tx.saved`;
  the next `w1700k-web` (init restarts it) finds it and unkeys the chain.

## Performance

At 2400 MHz, power -6 dB, receiver chain 0 [measured]:

| | |
| --- | --- |
| power | 0 to about -22 dB in ~2 dB steps with the PA gain (codes 0x3e..0x28: the low three bits are 2 dB steps, bits 5:3 a coarser stage, bit 6 nothing; a table per die), below that digitally, to -60 dB |
| full scale | about -18 dBFS on the neighbouring receiver at 0 dB |
| carrier null | 40-50 dBc (bands 1, 2: 35-38) |
| opposite sideband (SSB), I/Q image | about 33 dB (the chain's I/Q balance, uncorrected) |
| two-tone IMD3 | below -50 dBc |
| images of the 48 kHz interpolation | at 48 kHz - f: -47 dB for f = 3 kHz, only -18 dB for f = 12 kHz: keep the offset small and move the LO instead |
| CW | 5 ms raised-cosine edges; key up 54 dB below key down |
| key-up time | 1-3 s (keying, the check, the null) |
| the feed | 0 player underruns over the soak runs; the page's audio is buffered 120 ms, and once the buffer strays 40 ms from that the server reads it up to 2 % faster or slower: a browser's audio clock is not the radio's (headless Chromium's ran 0.3-1 % slow), and without this a long transmission drains or floods the buffer |

The 8-bit DAC sets the floor: about 50 dB of SNR over the 48 kHz around the signal. `dither`
turns the quantization spurs into a flat floor.

The MT7977s (bands 1 and 2) at 5760 MHz, measured the same way (chain 1 to chain 0 of the same
band) [measured, 2026-12-20]: the same recipe keys them; through the server 30 of 30 cycles on
each, band 2 always at once, band 1 one in seven after a re-sequencing; the PA steps follow the MT7976's pattern within 2 dB (`webtx_power_7977`);
the opposite sideband is 28-35 dB down on band 1 and 35-40 dB on band 2 at full power, less at low
PA codes. The neighbouring receiver sees band 1 about 10 dB weaker than band 2: coupling, not
necessarily power.

## On the page

The **Transmitter** panel: a mode (CW, USB, LSB, AM, FM, tone, 2-tone, I/Q), the TX frequency
(the receiver's centre plus an offset of up to ±20 kHz, 5 kHz to start with; a frequency further
away retunes the receiver, which shares its synthesizer with the transmitter, to **Keep off the
centre** (5 kHz) below it, so the signal stays off the receiver's DC spike and the carrier's
remainder; 0 puts it on the centre; the images of a 5 kHz offset are about 38 dB down), power, microphone gain, FM deviation, the tone.
**Transmit** keys and starts the microphone (the browser asks for it; the page is https). In CW,
**Transmit** keys the chain and the key button (or the ` key held) keys the carrier, with a local
sidetone; the keyer sends text at a speed, once or as a beacon. In I/Q, a WAV file (stereo, 16-bit,
48 kHz, I left, Q right) is played, looped if asked. A red line on the spectrum marks the TX
frequency, a shaded band the signal. **Advanced: I/Q balance** sets the gain (±3 dB) and phase
(±20°) of Q against I, live while the slider moves, to lower the image against another receiver.

## The interface

| `op` | |
| --- | --- |
| `tx` `{on, mode, offset, power, mic_gain, fm_dev, tone, chain, dither, iq_gain, iq_phase}` | key (`on: true`), unkey (`on: false`, `why`), or change the settings and the power while keyed. `mode`: `cw`, `usb`, `lsb`, `am`, `fm`, `tone`, `twotone`, `iq`; `offset` Hz from the LO, ±20000; `power` dB, 0..-60; `mic_gain` dB |
| `txset` `{...}` | the same settings without the power, at once (not queued behind the radio) |
| `cw` `{key}` | the CW key |
| `txset` `{cw_text, wpm, repeat}` | the keyer; an empty text stops it |

Binary WebSocket frames from the page that keyed: `u8` 1, `u8` 0, then 16-bit mono audio at
16 kHz; or `u8` 2, `u8` 0, then 16-bit I, Q pairs at 48 kHz. At most 4096 bytes a frame.

The `stats` event carries `tx`: `allowed`, `ranges`, `keyed`, `checking`, `verified`, `tries`,
`mode`, `lo_hz`, `offset_hz`, `power_db`, `pa`, `secs`, `limit_s`, `peak` and `mic_peak`
(0..1), `fifo_ms`, `underruns` and `late` (the player), `short` (gaps in the page's input),
`carrier_db` and `null_db` (dBFS on the receiver), `zero`, `rate_ppm` (how much faster than nominal
the server reads the page's audio), `why` (why it last unkeyed).

`GET /api/iq/N` returns the N (1..256) latest slices of the ring as they came from the radio: a
32-byte header (`W1IQ`, `u32` 1, `f64` centre Hz, `u32` sample rate, `u32` samples, `u64` the
first slice's number), then `int16` I, Q pairs. It is how the bench measures.

## Not yet

- Frequency accuracy: the radio's 40 MHz crystal is free-running. Its error, measured as the
  WM's GPT4 (1 MHz, divided from the crystal [inferred from its divider word]) against an
  NTP-disciplined host over an hour, read-only: -2.4 to -3.7 ppm, the smaller while transmitting
  more (warmer) [measured, 2026-12-20]; if GPT4 is the crystal's, that is -7 kHz at 2400 MHz and
  -17 kHz at 5760 MHz. `{"op": "ppm", "ppm": P}` (the page: Receiver, Crystal correction) sets
  every LO for an error of P ppm, kept in `/etc/w1700k/ppm` (until the next start, like any edit
  of the root); the frequencies shown, received and sent are then true. It is 0 until set: confirm the error on a signal you know first. The GPS
  receiver's time or 1PPS could measure it on the unit (its PPS pin's routing is unknown).
- Transverter IFs: the LO reaches 2078-2750 MHz (band 0) and 4640-7533 MHz (bands 1, 2); an IF
  elsewhere is out of reach. A range is allowed by adding it to `/etc/w1700k/transmit`.

- The external front-end module's TX path: the recipe leaves its pins alone. Whether the signal
  reaches the connector through the FEM's PA, and at what power, wants the analyser.
- An automatic I/Q balance: the unit's only receiver has an image of its own at the same place
  as the transmitter's, so what it sees is their sum; minimizing that leaves the transmitter with
  the receiver's error, not none. The manual correction (Advanced on the page) is for tuning
  against another receiver. On the own receiver it moves the summed image as it should (-32 to
  -44 dBc at 2400 MHz with -0.5 dB) [measured].
- An output power reading: the A-die's TX detector (strobe 0x477 [15], read 0x5c4) reads a
  constant (20; 40 with the MT7976 detector path of rfmodes.h set up) whatever the power, and the
  chain in its TX-detector state (0x010 = 0xa0f803c7) drops the output 36 dB [measured]. Its path
  is not complete yet.
- A wider player: 48 kHz is what the control mailbox comfortably carries; the I/Q DAC itself
  could run faster.
