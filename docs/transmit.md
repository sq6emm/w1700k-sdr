# The transmitter

The unit can transmit: CW, SSB, AM, FM, test tones, HELL (text on a waterfall) and arbitrary I/Q, from its own web page, on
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
| `kernel/w1700k_sdr/webtx.h` | the keying recipe, the power table, the modulators, the CW keyer and the HELL font and layout |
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

## HELL: text on the waterfall

`mode: "hell"` draws text on a waterfall. A 5x7 font, a column of the text's pixels a tone, the
columns side by side across `hell_width` (both sides of the TX frequency, the I/Q being complex),
a row of pixels `hell_row_ms` of time; on a waterfall that scrolls down the text stands upright
(`hell_flip` for one that scrolls up). `hell_chars` characters a line, broken at spaces, `|` a
break; `hell_repeat` sends it over and over. Every lit column of a row is a tone of its own, so
the power of a row is shared among them; the player's roll-off towards its rate is made up per
column. HELL plays at 96 kS/s (`hell_rate`, 48000 or 96000; 192 kS/s outruns the feeder), so its
width is at most 86 kHz.

### Wide HELL: across the receiver's whole band

`{"op":"txhop"}` writes the text across tens of MHz, wider than any I/Q the player can make: the
receiver stays on its band (1 or 2, an MT7977) and the *other* MT7977 transmits a constant carrier,
its synthesizer hopping from lit pixel to lit pixel. A program of up to 128 `RF_HOLD` ops (the
synthesizer's words alone, no lock, within ±16 MHz of the last lock) runs in the WM as one ioctl:
about 1300 hops a second [measured, 2026-12-20], against ~200 with a tune per hop. Each lit column
is 8 frequencies across 0.8 of its width, visited there and back; a blank row parks the carrier
beyond the receiver's band. A width past ±16 MHz of the centre falls back to full tunes (slow).
The page: HELL, **across the whole band…** and its width in MHz (30 by default); it turns on the
peak waterfall (a hop dwells a short while in each place, so the mean dilutes it) at 10 frames a
second. Both bands' LO ranges and the transmit ranges must take the text and the park frequency.

| `txhop` | |
| --- | --- |
| `band` | the transmitting band, 1 or 2, not the receiver's (default the other) |
| `center_hz`, `width_hz` | where the text goes (100 kHz..400 MHz; within ±16 MHz for HOLD hops) |
| `text`, `chars`, `repeat` | as HELL |
| `row_ms` | a row of pixels, 20..5000 ms (1000) |
| `fill` | frequencies a lit column, 1..16 (8) |
| `dwell_us` | a pause at each frequency, 0..20000 |
| `power` | dB |

The `tx.hell` stats member then carries `hopping`, `hops_s`, `lo`, `hi`, `hold` (1: HOLD
programs) and `hold_status`. The key off (or any unkey) ends it, the band put back where it was.

## How fast could it go? [measured, 2026-12-20]

The player's 96 kS/s is the feeder's limit (an ioctl of 126 samples between the receiver's
sweeps), not the chain's. Measured on band 0, chain 1, into a load:

- **One word is enough.** Any single TXLO word of the eight (`words: 1`) gives the same output as
  all eight; the words do not alias each other on reading back. A sample is two writes, not 16.
- **The DAC is flat to at least 450 kHz at 1 MS/s.** `{"op":"txloop"}` (while keyed in `tone`,
  after its check) has the WM player play a test signal of its own from the ring, round and round
  (`TXP_LOOP`), at up to the player's 1 MHz: tones at 100, 300 and 450 kHz come out within 4 dB
  of each other (the sample-and-hold's sinc). Images at ±fs are 7-20 dB down: there is no
  reconstruction filter.
- **The DSP can drive it at 8 MS/s.** DSP core 0 (640 MHz, `firmware/dsp/occ.c`) reaches band 0's
  PHY at the WM's addresses (bands 1 and 2 read `0xfee1c001` from it: each core its own band) and
  writes a TXLO word in 56 ns (17.8 M writes/s; a read takes 184 ns). Its timed player
  (`OCC_BENCH_PLAY`: a ring of 4096 samples in its DTCM into the I and Q words, a sample every
  N cycles) played 12.8 million samples at 8 MS/s with none late, a tone at 3.6 MHz as strong as
  one at 300 kHz; at 10 MS/s every sample is late (two writes are 112 ns). The 56 ns between the
  I and the Q write puts a mirror image up that grows with frequency (3 dB under the tone at
  3.6 MHz); a Q computed 56 ns ahead brings it to -36 dBc.
- **The path from the network now exists**: the next section.

No block of the MT7996 plays arbitrary I/Q at the PHY rate as far as we found: its test-signal
generator, ICAP (capture only) and the vendor driver's test modes (frames, continuous TX, a
carrier, a tone) are all there is.

## I/Q from the network, up to 8 MS/s [measured, 2026-12-20]

`{"op":"txstream"}` plays I/Q that arrives over UDP, at up to 8 MS/s, on 2.4 GHz:

```
sender (send.py, paced) --UDP--> w1700k-web: recv, cs16 -> cs8, Q 56 ns ahead (8-tap FIR)
  --4 MiB ring--> pusher thread (SCHED_FIFO) --ioctl W1700K_SDR_PUSH, 4 KiB packets-->
  w1700k_sdr: host WFDMA0 TX 17 (the WM command ring, idle after the download)
  --PCIe--> MCU_DMA0 RX ring 1, its descriptors ours (firmware/stream/txs.h)
  --> 16 slots of 4 KiB: 10 in DSP core 0's DTCM, 6 in its ITCM (4 ms at 8 MS/s)
  --> DSP core 0 (occ.c OCC_BENCH_STREAM): a sample every 640 MHz / rate, I word then Q word
  --> band 0's TX LO-leakage words --> the I/Q DAC
```

- **No copy on the chip.** RX ring 1 of MCU_DMA0, which carries the WM's commands during the
  download and nothing after it, lands each 4 KiB packet straight into a slot of DSP core 0's
  memory. The WM only counts the slots that land and hands a slot back to the DMA once the DSP
  says it has played it: the DSP's pace is the flow control all the way back to the sender.
- **The host sends only what fits.** A packet sent while RX ring 1 has no free descriptor stalls
  the whole of MCU_DMA0, the receiver's stream (TX ring 0) with it, until the stream ends with
  "TX0 did not drain" [measured]. So the driver reads RX ring 1's indices (through the BAR's fixed
  MCU_DMA0 window) and queues a packet only while fewer are in flight than it has descriptors free.
  Pausing the RX DMA to move the ring (GLO_CFG RX_DMA_EN) stalls TX ring 0 too, for good
  [measured]: the ring is moved with nothing left to the DMA, then its pointer reset.
- **The buffer is the chip's.** The host's packets now and then take ~2.4 ms longer to land (some
  3.5 times a second while the receiver streams, at 40 or 80 Msps alike; never with it stopped)
  [measured: 7 slots, 1.5 ms, starved 0.3 % of the time; the WM steps the stream at least every
  2 µs throughout]. 16 slots (4 ms) starve none: 961 MB in 60 s at 8 MS/s with no sample short and
  no datagram lost, the receiver running at 40 Msps throughout. DSP core 0's code ends at 0x4f20
  of its ITCM and its working memory at 0x4f48 of its DTCM, so 0x5000-0xefff of the DTCM (over the
  occupancy's report and snapshot: occupancy off) and 0x8000-0xdfff of the ITCM hold the slots. It
  loads from its ITCM at 11 cycles a load [measured], MCU_DMA0 writes there.
- **The host's CPU.** One A53 (of four) receives the datagrams and converts them, in integer
  blocks the compiler vectorizes (a float sample-at-a-time loop managed 9-11 MB/s); a second
  waits in the driver's push at real-time priority, so the slots are refilled within
  microseconds. The push busy-waits (`udelay`): `usleep_range` sleeps far longer than asked on
  this kernel and held a push to 6 MB/s.
- **Quality.** A 2.4 MHz tone at 8 MS/s (cs8 file, Q not pre-compensated) at -30.4 dBFS on the
  receiver: the mirror at -63.5 (33 dBc; -38.6 without the skew compensation), the images at
  -fs -54.7 and +fs -62.0, the floor -103 [measured, 5 of 6 runs; one gave a -50 mirror]. A 1 MS/s
  cs16 tone at +100 kHz: the mirror 37 dBc down. None of the DSP's samples late.
- **Band 0 only, in the server so far.** The hardware is not the limit: a DSP core sees its own band's
  PHY at band 0's addresses (core b's 0x8308xxxx is the MCU view's 0x8308xxxx + b << 20) and
  0xfee1c001 at the others [measured, 2026-12-21; the claim that cores 1 and 2 reach no PHY was wrong].

Use: key 2.4 GHz in `tone` and wait for its check (the page does both: I/Q, **from the network**),
then `{"op":"txstream","rate":8e6,"port":5555,"format":"cs8","skew_ns":56}`. It runs on the
radio's worker until the transmitter unkeys (Stop), its time limit, or 3 s (`timeout_s`) without
data; any end unkeys. `rate` is 640 MHz over a whole number (10 kS/s..8 MS/s). The I/Q is
centred on the receiver's centre (the chain shares its synthesizer): put the signal off DC.

```
tools/txstream/send.py 192.168.12.83 tone.iq --rate 8e6 --loop
```

sends a file paced: `--target` seconds (0.15) at once, so the radio does not start on an empty
buffer, then at the rate, trimmed by up to 0.5 % to keep the unit's buffer at that target (the
radio's clock is not the sender's). The unit answers every 50 ms with a datagram: `W1TX`, `u32`
1, `u64` bytes taken in, `u64` bytes into the radio, `u32` bytes waiting on the unit, `u32`
samples the radio was starved, `u32` datagrams the socket lost, `u32` the rate.

## Banked: 11.85 MS/s [measured, 2026-12-20]

Past 8 MS/s `txstream` plays **banked** (`"banked":true`, the default above 8 MS/s; the page's
10 / 11.43 / 11.85 MS/s): three PHY writes for two samples instead of two for one.

- **The TX LO-leakage words are a table.** Each of the 8 I words (RFINTF +0x660..+0x67c) and 8 Q
  words (+0x680..+0x69c) holds a byte per TX gain step (step k: word k / 4, byte k % 4), and the
  chain adds the byte of the step that RFINTF +0x250 [26:20] selects. That field is looked up in
  the BN +0xfc30 table (a byte a code: the step; on band 0 code 0x00 -> 13, 0x24 -> 9, 0x28 -> 15,
  0x29 -> 14, 0x2a -> 4, 0x3e -> 0 ...), all 19 codes tried matching it [measured: a ramp in the
  words, the code stepped, the receiver's DC]. The level does not depend on the code (the PA's own
  gain is the A-die's 0x200): +0x250 is a pure selector. This is why any one word "set the level"
  earlier: the keyed code 0x3e selects step 0, in word 0.
- **Two banks.** Words 2 and 3 (steps 8..11, 12..15) take turns: while one plays, a step a sample
  (one +0x250 write each), the other takes the next four samples' I bytes and Q bytes in one write
  each. 1.5 writes a sample, 56 ns each: 640 MHz / 54 = 11.85 MS/s. The DSP toggling +0x250 at
  full speed switches it as fast as it switches a word [measured: 16.5 M writes/s either way].
  I and Q change together, so there is no skew to make up: the mirror is 35 dB down unaided
  (2.4 MHz-scaled tone at 0.3 fs, at 8, 10, 11.43 and 11.85 MS/s alike, -31 dBFS on the receiver).
- **Limits.** 54 cycles a sample leaves the loop almost no slack: with the receiver streaming,
  about half the four-sample groups end a few cycles late and once in a minute or so a host packet
  comes late enough to starve the 16 slots (2.76 ms at 11.85 MS/s; ~10 ms short in 60 s, 1.4 GB
  sent, none lost); with the receiver stopped none of either [measured, 60 s runs]. A stall past
  four samples drops the time owed (OCC_BENCH_LAST counts these) rather than play the samples it
  owes at once. 12.3 MS/s and above fall apart. The server restores +0x250 and the two banks'
  words when the stream ends.

## Pattern generator: 16 MS/s, 12 bits [measured, 2026-12-20]

Past 11.85 MS/s (`"pattern": true`, the default there; page rates 12.8 / 14.22 / 16 MS/s) the core
writes each sample into the band's TX pattern generator instead of the TX LO-leakage words. Names
come from MediaTek's own register header for the MT7990 family (a leaked mt_wifi tree,
`bellwether_coda/bn0_phydfe_ctrl.h`): BN +0xfc00..+0xfc10 are TXPTN_CTL_0..5, +0xfcf0..+0xfcfc its
status, and +0xfc08 (CTL_2) is a DC word, **Q [27:16], I [11:0], 12 bits each**.

- With the tone generator's start above, bin 0 and EN_TONE (fc00 = 0x82040000, then 0xc2040000),
  the generator plays the DC word. One write carries I and Q together (no skew), so a sample costs
  one 56 ns write: 640 MHz / 40 = **16 MS/s with no sample late**. Lateness starts at 16.8 MS/s.
- A complex tone from a table: 73 dB on the receiver, 16 dB above the TX LO-leakage DAC at full
  scale. The mirror is 28 dB down at 1.25 MHz and 18 dB down at 4.8 MHz (no correction applied).
- The stream (OCC_BENCH_STREAM_PATTERN) still carries signed bytes and plays them times 16, so the
  12 bits are not yet used end to end. 16 MS/s for 30 s: 963 MB, no datagram lost, no sample late.
  With the receiver streaming, one start-up and one 1.6 ms underrun were seen.
- Bands 1 and 2 take it too, from DSP cores 1 and 2 writing 0x8308fc08 (above): a looped 64-sample
  tone at 5760 MHz, no sample late up to 640 MHz / 41 = **15.61 MS/s** (16 MS/s is late: about
  15.7 comes out), the mirror 16-21 dB down with no correction [measured, 2026-12-21, chain 1, bench only: not
  streamed from the network, and the bands not run at once].
- The server saves the eleven words the setup writes (tx_pattern_setup) and puts them back when the
  stream ends. The carrier's null stays in the TX LO-leakage words.
- Field names worth knowing from the same header:
  - fc00: MANU [31], EN_TONE [30], CAL_MODE_EN [29], ..., INIT_PHASE_EN [7], MANU_IP [6:0].
  - fc04: EN_FIFO [31], EN_UP2X [30], EN_SYNC [29], EN_RAMP [28], EN_WEIGHT [27], FORCE_VALID
    [23], FORCE_DC [22], DPD_SEL [21], TRIG_BY_AWG [12], SOURCE_SEL [11:10], PN_RST [9],
    PN_BYPASS [8]. The 2026 MT7990/MT7992 firmware writes [12:10] as one 3-bit chain select
    (mask 0xffffe3ff, value chain<<10), and the hardware agrees (below).
  - Chain +0xd010: TX_MEM_EN [19], TX_PTN_MEM_SELECT [16].
- What the header suggests and the hardware so far shows:
  - **There is no AWG behind "TRIG_BY_AWG"**: bit 12 is the top bit of the chain select. With
    fc04 [12:10] = 0..3 chain 1 plays; 4..7 silence it, and the output sample at +0xfcf0 reads 0
    with the valid flag +0xfcf8 [31] clear. That first looked like a generator waiting for a
    trigger. No firmware (2024 stock, 2026 linux-firmware MT7990/92/96, the WM ROM, the DSP) and no
    open source (mt76, MediaTek's feeds and softmac_mt76) has a sample player; the vendor's own
    TX tone (halPhyStartTxTone, 2026) also writes the DC word at fc08 from the CPU.
  - +0xfcf0 follows the output sample (0 when silent), +0xfcf8 [31] valid, [30:16] the
    ramp window gain. fc14..fc1c and fcc0..fcec are not implemented (writes do not stick).
  - EN_FIFO and EN_RAMP change nothing visible.
  - The stock RF test's "mode 0xc" (fc04 = 0x90800200) gives only a real 5 MHz square tone.
  - **chain +0xd010 bit 19 makes the per-chain tables** at +0x9000, +0x9500, +0x9a00, +0xb000 and
    +0xb500 writable (mask 0x07ff3fff, 144 words each, initialised to 0x1001, about 1.0 in Q12).
    They look like the memory-polynomial DPD's LUTs (five paths, MEM_DPD in TXFE_102..104), not
    samples.
  - The DFE "MemDPD" capture engine (XCAP) captures nothing on band 0 or band 2, in any mode, with
    or without transmission, without the stock OTFIQ calibration's setup.

## Other wide sources [measured, 2026-12-20]

- **The analog chain is wide.** An 8 MS/s complex square wave's harmonics reach the receiver out
  to +-145 MHz; they follow 1/k to +-105 MHz and then the receiver's own roll-off: band 0's TX
  path passes at least +-110 MHz. What limits the bandwidth is how samples reach the DAC.
- **The PHY's tone generator.** Continuous and 8 dB above the TX LO-leakage carrier, on band 0
  chain 1 with: BN +0xfd00 [31] = 0; WF_COMM +0xd4d0 = 1 << (24 + chain) | 0x101f1f01, +0xd4d8 =
  0x101f1f00; BN +0xfc04 = 0x100 | chain << 10 (the chain select the stock tone sequence leaves
  out); BN +0xfc00 = W, +0xfc08 = 0, +0xfc0c = 0x3420; BN +0x4 = +0x8 = 0x1b600000 (0x02000000 at
  rest: zeroing them wedges the receiver until a reload); BN +0xfc20 = 1; +0xfc0c pulse 0x3421 /
  0x3420; +0xfc00 = W | 1 << 30; chain +0xd008 [7:6] = 3. W = 0x82000000 | step << 16 | bin << 8:
  f = bin x 0.625 MHz x 2^step (step 4: 10 MHz, out to +-150 MHz; step 3: 5 MHz), below the LO
  as 0x60 - bin; [21] two tones at +-f, [26] a comb. The tone is a square complex one (-3f at
  -11 dB, +5f). No amplitude field: +0xfd34 changes nothing, and +0xfc08 is the DC word, which takes over at bin 0 (above). One +0xfc00 write retunes
  it. Not wired into the server. Beware: on 2.4 GHz Bluetooth and Wi-Fi around look like random
  tones; a real one is there 100 % of the time.
- **No arbitrary-sample path beyond these.** No block that plays a sample buffer into the DAC was
  found (the stock WM, TESTMODE and mt_wifi.ko have frame, continuous-TX, tone and capture only),
  and none is known in public sources. The test-signal generator (BN +0xa004..+0xa054) is no way in
  either: it makes the PHY send Wi-Fi PPDUs of its own (broken-off bursts: the 0.8 us / 3.2 us
  training periods, then data) from 20 words, with no sample memory. On band 2 the BW160 words gave
  160 MHz, the same words with the BW320 code still 160 MHz, and the DPD sweep's own BW320 words
  nothing [measured, 2026-12-21]. The continuous-TX frame generator gave only a ~27 MHz
  block on band 0 (its band set to 20 MHz); writing the band word BN +0x1000 [27:24] reconfigures
  the receive path too.

## 320 MS/s through the MAC [measured, 2026-12-23, bench tools only]

`re/wave320/tx320.sh FILE.cs16 SECONDS` plays a 320 MS/s I/Q file of up to 0.59 s round and round. It is not raw samples: the
file travels inside Wi-Fi 7 transmissions (EHT-320) whose payload is chosen so that what leaves the antenna port comes close to
it, in 306 MHz. Our signal is there ~93 % of the time (4.4 ms on, ~0.33 ms of pause and preamble), the first 0.4 us of every
13.2 us repeat their end, the pilots are cancelled, and the error over the whole signal is -11 dB for noise-like signals, -14 dB for
sweeps that repeat every 12.8 us. The payload comes from the driver's `TX_MEM` (host RAM), and the WM feeds the MAC
(`firmware/stream/txa.h`). How it works: `re/wave320/README.md`, `re/hunt/README.md`, `re/eht320/README.md`.

## On the page

The **Transmitter** panel: a mode (CW, USB, LSB, AM, FM, tone, 2-tone, I/Q), the TX frequency
(the receiver's centre plus an offset of up to ±20 kHz, 5 kHz to start with; a frequency further
away retunes the receiver, which shares its synthesizer with the transmitter, to **Keep off the
centre** (5 kHz) below it, so the signal stays off the receiver's DC spike and the carrier's
remainder; 0 puts it on the centre; the images of a 5 kHz offset are about 38 dB down), power, microphone gain, FM deviation, the tone.
**Transmit** keys and starts the microphone (the browser asks for it; the page is https). In CW,
**Transmit** keys the chain and the key button (or the ` key held) keys the carrier, with a local
sidetone; the keyer sends text at a speed, once or as a beacon. In I/Q, a WAV file (stereo, 16-bit,
48 kHz, I left, Q right) is played, looped if asked; or, with **from the network**, what arrives
over UDP at up to 16 MS/s (2.4 GHz only, above). A red line on the spectrum marks the TX
frequency, a shaded band the signal. **Advanced: I/Q balance** sets the gain (±3 dB) and phase
(±20°) of Q against I, live while the slider moves, to lower the image against another receiver.

## The interface

| `op` | |
| --- | --- |
| `tx` `{on, mode, offset, power, mic_gain, fm_dev, tone, chain, dither, iq_gain, iq_phase}` | key (`on: true`), unkey (`on: false`, `why`), or change the settings and the power while keyed. `mode`: `cw`, `usb`, `lsb`, `am`, `fm`, `tone`, `twotone`, `iq`; `offset` Hz from the LO, ±20000; `power` dB, 0..-60; `mic_gain` dB |
| `txset` `{...}` | the same settings without the power, at once (not queued behind the radio) |
| `cw` `{key}` | the CW key |
| `txset` `{cw_text, wpm, repeat}` | the keyer; an empty text stops it |
| `txset` `{hell_text, hell_width, hell_row_ms, hell_chars, hell_rate, hell_repeat, hell_flip}` | HELL's text and layout |
| `txhop` `{...}` | wide HELL (above) |
| `txloop` `{rate, subshift, words, samples, f1, a1 .. f4, a4}` | a test signal from the player alone: up to four complex tones (whole cycles in `samples`), at `rate` up to 1 MS/s (`rate << subshift` at most 1 MHz), into `words` words; while keyed, until the unkey |
| `txstream` `{rate, port, format, skew_ns, timeout_s}` | I/Q from UDP (above): band 0, while keyed in `tone` and checked; returns when the stream ends, unkeyed |

Binary WebSocket frames from the page that keyed: `u8` 1, `u8` 0, then 16-bit mono audio at
16 kHz; or `u8` 2, `u8` 0, then 16-bit I, Q pairs at 48 kHz. At most 4096 bytes a frame.

The `stats` event carries `tx`: `allowed`, `ranges`, `keyed`, `checking`, `verified`, `tries`,
`mode`, `lo_hz`, `offset_hz`, `power_db`, `pa`, `secs`, `limit_s`, `peak` and `mic_peak`
(0..1), `fifo_ms`, `underruns` and `late` (the player), `short` (gaps in the page's input),
`carrier_db` and `null_db` (dBFS on the receiver), `zero`, `rate_ppm` (how much faster than nominal
the server reads the page's audio), `why` (why it last unkeyed), `stream` (`on`, `rate`, `port`,
`from`, `rx` and `pushed` bytes, `under` samples starved, `drops` datagrams lost, `played` slots).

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
- A wider player on 5 and 6 GHz: the network stream is 2.4 GHz only (DSP core 0), and the WM's
  own player, fed through the control mailbox, is the rest's 48 kHz.
