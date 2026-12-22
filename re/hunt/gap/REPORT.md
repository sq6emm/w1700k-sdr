# The ~1 ms pause between EHT-320 PPDUs

Desk study. The unit was not contacted. Tags: [M] measured (by whom is stated), [D] MediaTek register description, [I] inferred, [G] guess.
Register descriptions come from the MT7986/MT7915 headers (`mt7986_coda`); field positions for our chip from
`mt7990_coda` and `bellwether_coda`. The meaning is assumed unchanged between generations.

## Cause

Pause = fixed ~48 us + a serial walk over the PPDU's frames.

- [M, from captures already on disk, `aux/gapfit.py`] `amp_*.npz` (retries without end, REM_TX_COUNT 31, sequence numbers from 0):
  113.0 us at 20 frames, 284.0 at 72, 374.0 at 100. Fit 47.7 + 3.27 us a frame, residual < 1 us. The same 113.0 us at MCS5 and MCS10:
  frames count, not bytes or air time.
- [M, README] Endless stream (REM 1, numbers from 1): ~1.0 ms at 470 frames, so ~2.0 us a frame. AGG PROSTS state 4 lasts ~1.6 us a frame. Number 0 costs
  0.75 ms more at 470 frames = 1.6 us a frame.
- [I] So one pass over the frames costs ~1.63 us each; retry-from-0 pays two passes (3.27), the stream one plus ~0.4. SN and REM differ between the two sets,
  so this split is not separated by a controlled test (cases `sn0`, `retry`).
- [D] SMCR0 [6:4] is PROSTS, PP is PDUPRE, i.e. (my reading) status processing after the PPDU and preparation of the next one.
- [I] No block ack ever arrives, so each MPDU is taken as failed. Whether the walk is shorter after a block ack is NOT known. ACR6 [6] "always release 64 bitmap
  index to PLE" hints at release by bitmap, no more than that.
- [I] The fixed part contains the 28 us OFDM_CCA_TOUT: TMAC ODTR 0x830e40cc = 0x001c003c in `our_wide_320.json`.
- Not the cause: the WM feeder (trains queued in advance pause ~275 us at 104 frames, `amp_st_qpsk`), backoff (CW 0, AIFS 1 are set).

Duty is therefore nearly independent of PPDU length: at MCS13 a symbol carries 1.235 frames = 2.5 us of pause per 13.6 us.

## Already scanned, and what the scans could not see

| tried | result | limit of the test |
|---|---|---|
| gapscan: single bits of 36 AGG, 21 ARB, 32 TMAC, 7 PLE words | none shortens it | only changes > 5 % of a ~1.65 ms period (~80 us) are printed, so the 28 us timeout would not show; one bit at a time, one queue, TXOP limit 0; no result file found on disk |
| twoq: two / four ACs | no gain | same station, same TID, same numbers; ARB 0x830e3004 bit 2 (BF_WAIT_AGG_IDLE) was 1 and AGG 0x830e2044 bit 20 (abort if AGG busy) was 1; order of the PPDUs not observed. The docstring names "two stations", the plan list has none |
| ackpol | no gain | changed only the 802.11 header; TXD DW3 bit 0 (NO_ACK) stayed 0 |
| frames > 4095 B (bigmpdu) | MACTX hang | one MSDU in several buffers; real hardware A-MSDU not tried |
| EDCA, SN from 1, null delimiters, TX_MEM | in use | |

Never touched for the pause: TXOP limit of our queue (AC20 = TMAC 0x830e436c [15:0], reads 0 = one PPDU per TXOP [D]); ODTR 0x830e40cc; THOCR1 0x830e4034;
any LWTBL field (DW31 ALL_ACK bit 26, BA_MODE [31:29]); TXD bits; a second station; combinations.
Side finding: `Tx.limits()` also writes 0x830e2140, which in the MT7990 map is TCCR, not an aggregation limit (AALCR2..7 are 0x128..0x13c).

## Experiments, best first

"Pause" is for 470 frames. Run with `gaplab.py` (untested on hardware; dry-run against a fake WM only).

1. **Two stations on two queues, overlapping** - `base q2 q2_overlap sta2q2 sta2q2_overlap`, and `sm` first.
   PPDUs alternate (QID 8, wcid 3) and (QID 9, wcid 4 = clone); 0x830e3004 bit 2 = 0; 0x830e2044 bit 20 = 0. Idea: queue B goes out while PROSTS works on A.
   Expected 20-60 us if PROSTS/PDUPRE exist per queue or station, unchanged (~1 ms) if there is one machine. [G, about even]
   `sm` reads SMCR0..3 over selectors 0..63 (SMDCR 0x830e22e8): several independent busy machines = go on, one = drop this idea.
2. **NO_ACK in the TXD** - `noack noack_hdr noack_txop noack_rifs`. DW3 bit 0 with AGG_EN forced in ALLOCATE_2. The PLE text says NO_ACK frames are not to be
   aggregated [D], so it may fall back to single frames. If it holds: at least the 28 us go; the walk goes only if it belongs to the failure path.
3. **TXOP burst** - `txop txop_r2t`. 0x830e436c [15:0] = 0xffff, 0x830e2028 bit 14, 0x830e2038 bit 5, MRCR 0x830e2050 [1:0] = 1, ODTR 0x00020004. Removes contention and
   timeout (~30-40 us), not the walk by itself. Needed with 1, 2 or 5 to get to 16 us.
4. **Retry loop as a circular buffer** - `retry retry_txop`. One PPDU, REM 31, numbers from 1, payload rewritten in TX_MEM between passes; no feeder, no block-ack window.
   Expected ~0.8 ms [I]. A small gain, but it separates SN from REM.
5. **Give it a block ack** (no code). Band 1 sends an OFDM BA (RA = our TA, TA = peer, 1024-bit bitmap, all ones) on band 2's primary 20 MHz, 5610 MHz for BN_MODE 0xa4000000;
   ODTR raised to ~300 us so timing is loose. Pause = SIFS + ~45 us at 54 Mb/s + SIFS = ~80-100 us IF success is handled in bulk. Unknown: whether band 2's MAC receiver runs under
   our firmware, and whether it hears band 1. Check first that the band-2 MIB BA counter moves (0x830ed674 in the bellwether map, unverified here).
6. **LWTBL** - `allack bamode0..7`. Cheap; meanings undocumented. [G]
7. **Hardware A-MSDU**, 3 x ~3.8 KB per MPDU: PLE 0x820c1000 bit 0, TXD DW3 bit 5, DW6 MSDU_CNT [9:4] = 3, 802.3 header format, header translation in the WTBL. If the walk is per MPDU: ~0.4 ms.
   The encoder must model the subframe headers. Risk of a MACTX hang; do it last.
8. **Lower MCS**, works today: fewer frames a symbol. Own symbols on air (limit, without preamble and fixed part): MCS13 84 %, MCS11 87 %, MCS9 89 %, MCS7 92 %. Costs waveform accuracy.

Zero is not reachable with one band: each PPDU still starts with a 51.2 us preamble. With a 16-20 us pause, 380 symbols: ~98.6 % own symbols (83 % now).

## Two bands over each other

- Timing works: at 50 % stagger each band need only be on longer than it pauses, true for any length (pause ~19 % of on-time).
- Clock: common; CFO between band 1 RX and band 2 TX measured 0 [M, README]. Phase: separate synthesizers, so a constant unknown offset per lock [I]; calibrate after each tune.
- 320 MHz on band 1 is the open point. For: the MT7990 bn1 TMAC header has EHT320 / 996X4 fields. Against: MediaTek and mt76 offer 320 MHz on 6 GHz only, and our own measurement table lists
  band 1 as BW160 (`include/hw/mt7996/iq_format.h:228`); the tools' "320 MS/s on band 1" is a receive rate, not proof of a TX bandwidth. If it is 160 MHz, band 1 fills only half the spectrum.
- Seam: the incoming band's preamble (51.2 us, full level) lands on the other's data. Options: mute that chain until its data starts (a timed write, untested), or subtract the known preamble in the
  other band's waveform (limited by our -10..-14 dB accuracy). Both bands' idle overlap can be painted with small constellation points, except pilots.
- Synchronise by starting both feeders from one WM program and trimming with TXA_PACE; PPDU starts jitter with contention, so expect microseconds, not samples [I].
- First test: band 1 BWCR = 0x90 (the band-1 twin of 0x830ee008) and BN_MODE [27:24] = 4, one EHT-320 PPDU, look at TXV0 and the spectrum on band 2's receiver.

Trigger-based / TXCMD TX: the stock test mode builds its PPDUs that way in firmware (`txdone_report.md`); not studied further, no evidence it skips PROSTS.
Vendor IPG control (mt7915 `tm_set_ipg_params`) only programs SIFS/slot/AIFS/CW and cannot remove the walk. PHY mode 3 has 18 us pauses but sends the PHY's own data (README).

## Files (all in this directory)

- `gaplab.py` - 26 cases, `sm`, `live`. Untested on hardware.
- `txa_two_queues.patch` - feeder: second station [15:12], second queue [23], NO_ACK [31] in the QUEUE word. Applies cleanly, passes `gcc -fsyntax-only`; not built, not run. `aux/txa_patched.h` is the result.
- `aux/dry.py` - runs gaplab with network and processes blocked. `aux/gapfit.py` - the fit above.
