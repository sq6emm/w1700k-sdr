# MAC-transmitted PPDUs from our firmware (band 2): notes and tools

Working notes from the night of 2026-12-21. Nothing here is committed. The tools still
read and write the session scratchpad (`/tmp/claude-1000/s/893765047286/scratchpad/`):
the token, JSON dumps and `txwatch_best.npy`. Fix the paths before using them anywhere else.

All TX went into the dummy loads, on band 2 at 5760 MHz. Each step uses the TXUN unlock
(`Wm.unlock_tx`), never UNLK.

## What works

1. **A plain OFDM 6 Mb/s frame.**
   - TXD: `1200041c 040da003 00000028 c000ffc0 00000001 0 0000001c 1fff0000` (wcid 3, Q_IDX 9, TGID 2).
   - Enqueue it through the PLE CPU port with `C_EN_QUEUE_0 = 0x9c01afff` (destination QID 0x1c, port 2, TGID 2).
   - Copy LWTBL and UWTBL for wcid 3 from the stock test mode (`dumps/stock_ple.json`).
   - Write ARB TQSM0 `0x830e3160 = 0x11f`; our firmware leaves it at 0, so ALTX/BMC never start.
   - Write the stock per-rate power table, TMAC `0x830e4140..0x830e433c`.
   - Clear ARB_SCR `0x830e3000` bit 8 for as long as TX should run.
   - Result: the TXV matches the stock one, thousands of PPDUs complete with no PHY or MAC aborts, and the A-die keys in hardware.
2. **EHT-320.** Take the LWTBL/UWTBL from the stock EHT dump (`dumps/stock_e_c4_5760000_b1.json`) and add:
   - WF_RATE BWCR `0x830ee008 = 0x90`. RF_BW [4:2] = 4; 0x80 means 20 MHz. Without it the TXV BW is 0 or 3.
   - PHY BN_MODE `0x83281000 = 0xa4000000`. [27:24] is the BW class, [23:20] the primary 20 MHz.
   - Nothing else: an automated bisection showed the 130 stock PHY words (`tools/phy320.txt`, kept in `recipe.json` as optional) are not needed. The earlier "halves fail" came from the random load state.
   - The TXV is then `0109f400 0000007f 0100ffff ...`, the same as the stock test mode.
   - The stock test mode itself needs `ENCODE_MODE=1` (LDPC) for any bandwidth above 20 MHz.
3. **A fixed scrambler seed.** TXFD_7 `0x8328B010`: write `seed<<12`, then `| 1<<20` (SET_SCSEED). The data symbols of repeated PPDUs then correlate at 0.94–1.00 (0.01–0.09 without it). Only the last ~16 µs (packet extension, MAX_PE 2) differs.
4. **Painting.** Send a 20 MHz PPDU (BWCR 0x80) inside the 320 MHz PHY channel.
   - It goes out on the primary subchannel `P`, given by `0x83281000 [23:20]` together with TMAC TFCR0 `0x830e40e8` PRIM20M_CH [19:16]. It sits at −150 + 20·P MHz from the centre.
   - Rewriting P while frames are going out moves them live.
   - `mac15.py` with `PATTERN=` or `PAINT=TEXT` drives it: one step takes 8.5 ms from the host.
   - See `plots/wf_sweep.png` (zig-zag) and `plots/hell_sq6emm*.png` ("SQ6EMM", HELL style, 0.3 s per column).

## Measuring

- **Band 2's own receiver** is T/R-blanked during MAC TX. It sees only ~0.3 µs saturated switching spikes.
- **Measure with band 1 instead:** `api configure band 1, 320 MS/s, lo 5760 MHz, lna 0`. Band 2's TX state survives the switch (`tools/recipe.sh`).
- **The spectrum shape** seen through the coupling is not flat: there is a hump at ~5860 MHz absolute.
  - Legacy OFDM duplicated over 320 MHz has the same shape, so the shape is the receive path, not the signal.
  - The between-PPDU background at +50..+150 MHz is unexplained.
- `wsfall.py` records the unit's averaged spectrum over the WebSocket, as a waterfall that integrates time-multiplexed pixels. `wfall.py` uses raw IQ snapshots instead.

## Frame completion (fixed during the night, see `txdone_report.md`)

The first TXD was wrong in three ways:
- DW0 `0x1200xxxx` is PKT_FT 0 (cut-through) on Q_IDX 9 (AC21). A cut-through frame's release waits for a host report that nothing drains.
- DW3 REM_TX_COUNT 31 means unlimited retries.
- DW7 `0x1fff0000` is garbage.

The correct values:
- **TXD:** DW0 `0x20800000 | bytes` (Q_IDX 0x10 = ALTX0, with the band taken from TGID; PKT_FT 1 = SF); DW3 `0xc0000800` (REM 1, TX_COUNT 0), `| 1` for no-ACK; DW7 0.
- **PLE FID record**, which must match the TXD: ALLOCATE_2 `0x820c0358 = 0x01000000 | bytes`, ALLOCATE_0 `0x820c0350 = 0xa0000000 | words`.

In a good load, N broadcast frames give exactly N EHT-320 PPDUs. The ALTX queue then empties and the free pages return to 0x800, run after run, for frame lengths from 64 to 996 bytes. At 996 bytes PLE DATA_OPER_ERR_P1 (`0x820c0304` bit 11) is set, but the frame is still sent and released.

Band-2 MIB, as the stock WM sets it up: `0x830ed000 = 0x7fffffff`, `0x830ed004 = 0x07feffff`, then `0x830ed0f0 |= 1` (the bit clears itself).

## Load states and tools

Each `api load` of band 2 ends up in one of these states. A state lasts for the whole load.
- **Good:** N broadcast frames give exactly N PPDUs with no aborts.
- **MAC-aborted:** every PPDU is aborted by the MAC, sometimes by the PHY as well.
- **Nothing:** frames stay queued, and 0 PPDUs go out.
- **Storm:** a frame is retransmitted thousands of times even with REM_TX_COUNT 1.

Roughly half the loads are good. Retuning (`configure` away and back) does not change the state. The state comes from the load itself: register dumps taken before TX show no consistent difference between states. Before the first TX the band-2 CCA reads idle in every state. After a failed TX, primary CCA (MIB MCTR5 `0x830eda70`) reads ~80% busy and CHANNEL_IDLE_COUNT is 0, which looks like a PHY stuck after TX. Pulsing the PHY reset `0x83280014 = 0x0103ffff` clears it only briefly. Changing TMAC TRCR0 `0x830e4010` CCA_SRC_SEL or SEC_SRC_SEL does not help.

External 5.8 GHz traffic is visible on the band-1 RX at 5800–5880 MHz, inside our 320 MHz channel: data+ACK pairs with ~50% duty, despite the dummy loads. It is not the cause, though: at 5300 MHz 0 loads in 6 were good.

Tools:
- `tools/goodload.sh [tries]`: reloads until two clean `--broadcast 5` runs in a row (LO from env `LO`).
- `tools/loadstat.sh N LO`: classifies N loads.
- `tools/pleflush.py [flush]`: shows the band-2 ALTX queue (FL_QUE_CTRL `0x820c03e0 = 0x9c220fff`, then head/tail `0x3e8` and count `0x3ec`). With `flush`, TX is turned off and the whole list is moved to the free queue 0x7f: C_DE_QUEUE_1 = tail<<16|head, _2 = `0x7f00c000`, _4 = `0x1fff`, _0 = `0x9c93a000|0xfff`. Tested: 165 stuck frames removed and the free pages returned to 0x800. It does not cure the stuck-CCA state.
- `tools/pcca.py [reset_mask]`: primary CCA busy over 0.5 s.
- `tools/ehttx.py`:
  - `ONCHIP=1 G=n DELAY_US=d`: sends n frames per WM program, about 285 frames/s.
  - `--pattern`: places each frame on a 20 MHz subchannel.
  - `PRIM=p`: primary subchannel.
  - `CABT=base`: MIB TX-abort source counters `0x830ed090/094` and `0x830ed0a0..0ac`.
  - `SAMESEQ=1`: the same sequence number in every frame.
- `tools/capvec.py TAG [ehttx args]`: captures band-1 IQ while ehttx sends, saved to `dumps/vec_TAG.npz` with the PSDU.
- `tools/rx320.py VEC.npz`: model-free symbol finder (cyclic-prefix correlation, 4096-point FFT).

Test vector `dumps/vec_mcs0_996_s5d*.npz`: 400 identical broadcast EHT-320 MCS0 PPDUs (FRAMELEN 996, seed 0x5d, SAMESEQ), 10 snapshots of 1.64 ms. Snapshot 6 holds 9 PPDUs, also cut out as `vec_mcs0_996_s5d_ppdus.npz`. Observed:
- The data-field symbols are 16 µs, i.e. GI 3.2 µs.
- CFO between the band-1 RX and band-2 TX is 0, since they share a clock.
- The first two 16 µs symbols are identical across PPDUs (correlation 1.00); the later ones are not. Either the hardware puts its own sequence number into the frame, or the first two are LTFs. Not resolved yet.

Leads for puncturing in one 320 MHz PPDU: AGG PCR0 `0x830e2028` PTEC_PRMB_PUNC_EN [19:18], MUCR1 EHT_AUTOBW_THEN_PUNC_EN [20]. These look like hardware dynamic puncturing driven by per-20 MHz CCA, so forcing CCA busy on chosen subchannels might puncture them. Untested.

## Rate, A-MPDU and leftover frames (late night)

- **Rate.** It comes from LWTBL wcid 3 because TXD DW1 FIXED_RATE = 0. The rate word is [13:10] NSS−1, [9:6] MODE (15 = EHT SU, as the stock test mode uses), [5:0] MCS. DW10..13 hold RATE1..8.
  - EHT-320 MCS13 (4096-QAM 5/6) with GI 0.8 and PE 0: `LWOVR="4=78000000,5=00400d1f,10=03cd03cd,11=03cd03cd,12=03cd03cd,13=03cd03cd"`.
  - Result: TXV8 = …8d (MCS9 gives …89), and no aborts.
  - TXV4 [19:16] is the number of data symbols.
- **A-MPDU delimiter.** The MAC adds a 4-byte delimiter. With MCS13 one symbol holds MPDU ≤ 4894 B (the frame is 4890 B + FCS), i.e. PSDU = 4 + MPDU = 4898 B = (3920·12·5/6 − 16)/8. Two symbols hold an MPDU of 9794 B.
- **Leftover frames kept transmitting after ehttx exited.** ehttx restored the ARB bit, so a frame retried without end (REM 31 unicast), or one stuck behind it, went on after the script returned and blocked later frames. That explains some of the "nothing / CCA 80% busy" observations. ehttx now flushes the ALTX queue on exit.
- **Painting test, first attempts.** I sent dark/bright alternating symbols at MCS13 from `model/gen.py` (default params, and legacy7/eht11 with seed 0x5d, msb/lsb mapper, with A-MPDU). No power contrast in any of them, so a model assumption is wrong. The vectors `dumps/vec_mcs13_4890_s5d.npz`, `vec_mcs13_9790_s5d.npz` (known payload, unicast retries) and `vec_mcs0gi08_996_s5d.npz` went to an analysis agent (LDPC parity-check oracle).
- PHY reset `0x83280014` bit 7 clears the stuck CCA (`PHYRST=0x80` in ehttx).
- MIB TX-abort sources 33–36, 42, 125 and 127 count every MAC abort (`CABT`). Their names are unknown.

## Spectrum painted with the payload: works on hardware (05:30)

Bodies come from `rx/model/pbgen.py` (fixed model + `eht_paint`), assuming what the MAC does:
- sets Retry;
- recomputes the FCS;
- delimiter with EOF 0;
- PSDU exactly one symbol (no padding).

Sent with `CTTXP=1 PKTFT=0 FBUF=0xe0100000 EVICT=0x40000 EVBASE=0xe0180000 LWOVR=…rate… BODYFILE=…`, unicast REM31, captured on band 1 and measured with `rx/contrast.py` (channel-normalised per-tone power, painted tones on vs off):

| body | rate | frame | contrast median (model) |
|---|---|---|---|
| pb_mcs9_1 (8 bars of 20 MHz) | MCS9 | 3256 B | **10.9 dB** (23.3) |
| pb_mcs10_1 (8 bars) | MCS10 | 3665 B | **11.6 dB** (29.6) |
| pb_mcs9_1_sq (bar code "SQ6EMM", 54 segments of ~72 tones) | MCS9 | 3256 B | **10.0 dB** (21.1) |

The ~10–12 dB ceiling matches the TX in-band floor (about −10 dB) seen in all captures; the model gives more. Unpainted captures read about 0 dB.

### The −10 dB "floor" was the transmitter in saturation [measured, 2026-12-21]

The rate-power table copied from stock (TMAC `0x830e4140..0x830e42e0`, signed bytes) drives the TX into compression:
on our captures the gain fell 6 dB and the phase turned ~20° from small to large amplitudes. `PWRTAB=N` in
`tools/ehttx.py` shifts the whole table (TXV power byte 09 → f3 at −22). Known 996 B MCS0 frame, data symbols 0–3:

| PWRTAB | EVM, one PPDU | EVM, PPDUs averaged |
|---|---|---|
| 0 (as before) | −8.3 dB | −8.7 dB |
| −8 | −11.2 | −11.5 |
| −16 | −15.3 | −15.4 |
| −22 | −21.3 | −25.4 |
| −28 | −21.7 | −25.2 |

Painted 1-symbol MCS10 frame (pb_mcs10_1): EVM −8.4 → −20 to −22 dB; contrast 9.7 → 16.0 dB (mean power) and
13.0 → 21.1 dB (medians), with `PWRTAB=-22` and the band-1 receiver at LNA 3, LPF 5 (`plots/paint_power.png`; model 29.6).
What is left at low power is at least partly the receiver's noise and other traffic. PWRTAB −20 captured no PPDU, not explained.

The earlier "EVM −4 dB" also counted the last data symbol, whose post-FEC pad tones the PHY fills with something that
changes per PPDU, while the model has zeros there. Tools: `tools/pwrsweep.sh`, `rx/evmpow.py`, `rx/paintq.py`.

### Arbitrary 320 MS/s waveforms, one symbol at a time [measured, 2026-12-21]

`rx/model/eht_shape.py` picks payload bits so the data subcarriers land near chosen COMPLEX points (phase too: the LDPC
constraints are absorbed by the least significant bits), so the FFT part of a data symbol (12.8 µs, 4096 samples) approximates any
waveform within the 320 MHz channel. MCS10, one symbol, 3665 B frames, `PWRTAB=-22`, made by `rx/wavegen.py`, received on band 1 and judged by
`rx/waveval.py` with the channel taken from the other captures (error power / signal power, whole time waveform):

| waveform | model | received (median) |
|---|---|---|
| chirp, 280 MHz in 12.8 µs | −10.8 dB | −8.5 dB |
| single-carrier QPSK, 200 Msym/s | −8.1 | −4.5 (7 % symbol errors) |
| complex Gaussian noise | −9.2 | −5.4 |

Limits: one symbol per PPDU (MPDU ≤ 4000 B), after ~50 µs of Wi-Fi preamble that cannot be changed; the 0.8 µs before the symbol is a copy of
its end; pilots, the gaps between the 80 MHz blocks and the band edges are not ours. On the data tones alone the model reaches −17.2 / −12.6 / −13.7 dB.
In the model MCS13 gains 1–3 dB more, but needs a 4890 B frame. Plot: `plots/arbitrary_wave.png`.

### Milliseconds of arbitrary 320 MS/s waveform [measured, 2026-12-22]

One transmission now carries up to 392 data symbols (5.33 ms), all of them ours. (Corrected 2026-12-22: the "53 µs apart, 99 %" first written here was a
sampling artefact; the pause is ~1 ms, see "Without end" below, which also replaces the 1024-frame limit and the lead-in.)
Plot: `plots/stream_1ms.png` (one 1.09 ms transmission each: text, 280 MHz sweeps, 200 Msym/s QPSK).

What it took (`tools/ampdu.py` does all of it):
- **A-MPDU.** A queued frame is at most 4095 B with its TXD, so long PPDUs are aggregates. `AGG_EN` = bit 31 of PLE `ALLOCATE_2` (0x820c0358), the
  station's own AC queue (QID 8 for WMM set 2: `C_EN_QUEUE_0 = 0x8001a000 | 8 << 24 | wcid`, TXD Q_IDX 8), LWTBL DW4 window != 0, AGG limits
  0x830e2020.. raised, sequence numbers counting up.
- **More than one TXP buffer** needs mt76's `{buf0, len0 | len1 << 16, buf1}` layout; the "pairs" layout hung MACTX. (That was half of the "4000 B MPDU limit".)
- **PLE_FUNC_CTRL_0 0x820c0060 = 0xffe20010** (stock; ours was 0xffa20050). Without it null delimiters appear between the MPDUs from ~120 µs on.
- **Payload in the host's RAM:** driver ioctl `TX_MEM` (16 MiB, client `w1700k-txmem`). In the TXP length word bit 15 = last and bit 14 = chip-local address:
  0xc000 for WM CRAM, 0x8000 for host memory. `HOST_REPORT0` 0x820c0090 bit 1 set, or the PLE pages of such frames never come back.
- **Planned length:** the MAC plans the PSDU from `TXBYTE` in `ALLOCATE_2`; frame length + 4 gives exactly what `rx/model/eht_stream.py` expects (checked 80..392 symbols).
- **Contention:** the EDCA words that matter are 0x830e30b0..0x13c.
- **First PPDU:** it went out 20 MHz wide and took 29 frames; see below.

Quality (MCS13): the frames hit the wanted points to −13.5 dB (QPSK), −14.7 (noise), −10 (sweep, text) in the model; on air the symbols match the frames
to about −24 dB EVM for random payload, −18 dB for the QPSK. The receiver used here (band 1 through stray coupling) has deep notches, so the waveform itself reads
−5 dB over the whole band (−10 to −11.5 dB where the coupling is good; 200 Msym/s QPSK: 9 % symbol errors).

Limits: the 0.8 µs before every 12.8 µs is a copy of its end; pilots, the gaps between 80 MHz blocks and the preamble are not ours; the random load states remain (`tools/acload.sh`).

### Without end [measured, 2026-12-22]

`tools/txiq.py IN.cs16 SECONDS` repeats up to 41 ms of 320 MS/s waveform (8 transmissions, the 16 MiB of `TX_MEM`) for as long as asked. The WM feeds the MAC
itself (`firmware/stream/txa.h`, ~75 000 frames/s). Longest run: 302 s, 48 478 transmissions of 5.17 ms, 22.8 million frames, no MAC error; 116 transitions between
the transmissions of a stepped test file seen on the receiver, none out of order (`tools/steps.py`). 200 Msym/s QPSK after 20 s: 7.7 % symbol errors, -11 dB
where the coupling is good, as in single shots (`tools/streamcap.py`, `rx/steval.py`).

On air 83 % of the time: 5.17 ms on, ~1.0 ms off. What it took:
- **Sequence numbers go round** (1..PER in every PPDU). The MAC sends only numbers within ~1024 of a window start that sits at 0 and that nothing moves.
  Number 0 itself makes the MAC take 0.75 ms longer a PPDU.
- **The TSSI loop muted the transmitter.** Averaging 8 packets (BN+0xfd00 [30:28]), it switches it off for 8 PPDUs, on for 8, and so on, while every MAC and PHY
  counter says all is well. Cleared, let run for 8..15 PPDUs, then stopped (`PKT_MODE` [31] = 0) it leaves it on (`Stream.hold_power`). Captures that held no burst
  in the older sections probably come from this too.
- **TMAC 0x830e4004 bit 16 cleared** (or ARB 0x830e3150 bit 6 set): otherwise the first PPDU goes out 20 MHz wide, 5 ms for 29 frames, and every later one starts at
  the wrong frame.
- **Every other PPDU on another TID** (TXD and PLE `ALLOCATE_0` [27:24]): the MAC does not aggregate across TIDs, so each PPDU starts at its own first frame.
  Without it one PPDU cut short shifted all that followed, after ~28 s in one run.

The pause: after each PPDU the MAC goes through its frames one by one (AGG SMCR0 0x830e22f0 PS state 4, ~1.6 µs a frame), frees them, plans the next. No bit of the
AGG, ARB, TMAC and PLE control words scanned shortens it (`tools/gapscan.py`), nor do two ACs in turn (`twoq.py`) or the ack policy (`ackpol.py`). Fewer, longer frames are out: over
4095 B the MACTX hangs whatever `MACTX_LENGTH_LIMIT` says (`bigmpdu.py`).

**No register bit found switches pilots or the cyclic prefix off**, but two streams with our own beamforming profile cancel the pilots at one port, and the reserved GI code 3 halves the prefix (`re/hunt/README.md`): all 185 writable bits of the PHY's OFDM block BN+0xb000..0xb0fc were flipped one at a time with
the receiver measuring CP, symbol period and pilots (`tools/ofdmscan.py`); none changes them. MediaTek's register header names no such field either.
`TXFD_12` 0x8328b024 MODE [6:4] = 1, 2, 3 are the PHY's continuous STF, LTF and data: mode 3 at 320 MHz has no preamble inside, runs 3.2 ms (100-symbol PPDUs) with 18 µs pauses,
but its data are the PHY's own (0.998 the same for two different payloads, `mode3p.py`, `mode3q.py`).

### 2-D picture (time × frequency)

`plots/paint_2d.png` shows "SQ6EMM" in a 5×7 font, doubled vertically, over 36 columns. Each column is one MCS10 1-symbol body (`dumps/col/`, `col_seq.txt`), sent as a continuous unicast stream and captured. `tools/colrun.sh` does this: it uses `capseq.py` with `ehttx.py BODYSEQ` and reloads and resumes whenever the load dies.

Two findings came out of it:
- **An all-on body is unusable:** with every tone at maximum magnitude the phases line up, the PAPR is 35 dB, the TX clips it and the spectrum is destroyed. Columns that should be all on now carry plain uniform QAM (`col_12b.bin`).
- **The cache-eviction area must not overlap the CRAM frame slots,** or a frame stays dirty in the cache and the MAC sends the previous body. Slots are now 0xe0100000 + (fid%32)·0x4000 and the eviction reads from 0xe0180000. Reading 0xe0200000 and above seemed to kill the load.

## Our bytes on air (found at ~05:00): CT TXD + hardware TXP + frame in WM CRAM + D-cache eviction

The layout that works is the one the stock test mode uses (`stock_ple.json`, fid 0). In `ehttx.py`:
`CTTXP=1 PKTFT=0 FBUF=0xe0100000 EVICT=0x40000`.

- **PLE buffer:** only a CT TXD (DW0 = 0x20000000|(len+32), Q_IDX ALTX0, DW7 0x1fff0000) and a hardware TXP: `0000ff01 00000000 buf0 (0xc000|len) 0…`.
- **buf0** points at the frame in WM CRAM: 0xe0100000 + (fid%64)·0x4000. Our image ends at 0xe0065188.
- **CRAM is cached write-back in the WM.** After writing the frame, read one word per 64 B line over 256 KB at 0xe0210000 so the dirty lines reach memory. Without this, the MAC sends whatever was in DRAM behind the cache.
- **Verified by demodulation** (`rx/findings.md`): a 996 B frame, every byte ours. The MAC also:
  - sets the Retry bit and recomputes the FCS;
  - prepends a delimiter with EOF 0, the low 12 bits of the length in bits 4–15 and the high 2 bits in bits 2–3;
  - pads the PSDU with null delimiters `00 00 14 4e` up to its own length (TXV10).
- **PLE allocation:** allocate just 16 words (TXD + TXP, one page), as stock does (`FBUFNW`). Allocating the whole frame length gives PLE `err 00080810` (QSTRUCT, DATA_OPER_P1, PAGE_UDF_P1) for frames > ~2 KB and kills the load.
- **MAC TXP** (connac3): `token|0x8000`, TID, then `{buf, len[11:0] | addr_h[13:12] | 0xc000 last}` per buffer.
- **MPDU length limit** (explained above: buffer list layout, and 4095 B a queued frame)**:** 4000 B works; 4090 B and longer (also split over several TXP buffers) gives PLE `err1 00100000` (BN2_MACTX_HANG) and kills the load. Paint therefore uses one symbol at MCS9/MCS10.
- **Dead ends along the way:**
  - SF TXD with the frame in the PLE (the old method) sends a stale buffer;
  - CT+TXP with the frame in the PLE: frames ≤ 600 B are fine, longer ones get a 320 B block from fid 0x1fff.

## Payload painting: model fixed, but the MAC sends a payload that is not ours

The analysis agent's work is in `rx/` (`findings.md`, `model/eht_tx_fixed.py`, scripts):
- **Field timings** from the start of L-STF, in µs: L-STF 0–8, L-LTF 8–16, L-SIG 16–20, RL-SIG 20–24, U-SIG 24–32, EHT-SIG 32–40 (2 symbols), EHT-STF 40–44, then EHT-LTF. With 4x LTF and GI 3.2 it ends at 60 and data symbols follow every 16 µs; with 2x LTF and GI 0.8 it ends at 51.2 and data symbols follow every 13.6 µs. PE = 0.
- **U-SIG decodes** with a valid CRC: EHT SU, 320-1, no puncturing, EHT-SIG MCS0 in 2 symbols.
- **Model fixes:**
  - 996-RU pilots at ±18, 86, 152, 220, 266, 334, 400, 468 in each 80 MHz subblock (not the HE positions);
  - no per-20 MHz gamma rotation on the data field;
  - post-FEC pad tones are not transmitted (`post_fec_pad='null'`);
  - PHY pad bits are `10`.
- **Confirmed:** LDPC layout, segment parser and tone mapper (D_TM 20). The scrambler is x^11+x^9+1 with initial state = (SCSEED<<4)|0xF; checked for 0x5d, 0x2a and 0x7f.
- **Re-encode check:** the MCS0 captures re-encode 99%+ tone-exact, and every LDPC codeword converges.
- **Not verified:** the MCS13 constellation. A TX-side in-band floor about −10 dB below the signal (in this coupling) prevents demodulating 4096-QAM.
- **The bytes after the A-MPDU delimiter are not the frame we wrote.**
  - Every capture carries the same buffer (within ~15% bit drift), whatever body we write (zeros, 0xff, a counter) and whatever the frame length (64 to 996 B).
  - The delimiter is built by the MAC with a valid CRC, but its length field is stale (4240/4248/7320).
  - Our TXD is used: TXV length, REM_TX_COUNT and the symbol count follow it, and writing the frame at 128·fid instead of 64·fid makes the MAC retry without end. So the MAC reads our TXD but takes the payload from somewhere else.
  - Ruled out: PKT_FT 3 (firmware frame), queue list end = fid, cipher (CIPHER_SUIT 0), header translation (HDRT_MODE 0).
  - A PLE address-tag fill (`tools/pletag.py`) corrupted the PLE (reload needed) and showed the window aliasing is not simple, so it gave no answer.
  - **Until the MAC sends our bytes, payload painting cannot work on hardware.**
  - Next: find where SF/FW frames take their payload from, e.g. PSE pages or the page link table; check how the stock firmware lays out a TM frame across PLE pages (stock_ple.json has only 64 B per FID).

## Open problems

- **Per-load randomness**, see above. The workaround is `tools/goodload.sh`.
- **Flushing** a stuck queue (from the agent, untested): with TX off, ARB TQFM0 `0x830e3210 = 0x1f`, poll until it reads 0, then write TQSM0 `0x11f` again.
- **Puncturing.** In the stock test mode, TXV2 [15:0] is ~bitmap and any bitmap is accepted. It arrives in a firmware-built TXCMD-like PLE structure (Q_IDX 0x49, wcid 0x222, DW12 [31:16] = ~bitmap). The research agent on this was stopped by a safety classifier and returned nothing.
- **The 11-bit EHT scrambler versus the 7-bit SCSEED field** is unverified. The repeats are identical, but the seed value has not been decoded.
- **Bulk dumps:** do not read PLE `0x820c0300..0x35f`, the CPU-port registers.
