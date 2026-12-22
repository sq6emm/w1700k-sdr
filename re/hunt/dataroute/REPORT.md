# Data routes into the MT7996 PHY other than single register writes (offline study, 2026-12-22; unit not contacted)

## Verdict
No route was found that gives continuous arbitrary 320 MS/s. But "nothing faster than 16-20 M words/s exists" is not proven:
all measurements were single 32-bit stores by a CPU/DSP core. Two burst writers were never tried on the PHY and are testable.
Even if both work, what they can feed (tables, filter taps) does not make a raw 320 MS/s DAC (bound below).

## What limits 16-20 M/s
- DSP store: 36 cycles = 56 ns [measured, ours and the t0x0 fork, docs/tx-sdr.md:114,140, "160 MHz / 9"]. The fork's "hard limit" is an
  explanation, not a test of bursts: it ran `sw` only.
- WM and DSP together reach ~20 M/s, above the DSP's own 17.8 [measured, project memory]. So the shared end takes about 50 ns or less per
  transaction, and the DSP alone is limited partly by its own path [inferred]. Whether the cost is per transaction or per 32-bit word is unknown.
- Precedent for per-transaction cost: the WM copies into DSP DTCM at 35 MB/s, MEM_DMA into the same DTCM at ~0.9-1.1 GB/s [measured,
  dsp.h:112, mcu_dma.h:236]. That is another slave, so it says nothing certain about PHY registers.
- Vendor bus header has PHY0/PHY1 AXI GALS at +0x1318/+0x131c (wf_mcu_bus_cr.h, MT7990 family): the PHY sits behind AXI [static, other chip of the family].

## Writers
1. DSP 64/128-bit stores. The vendor DSP image does this to PHY registers: `sq x20,0(x24)` at 0x2230 (opcode 0x014c202b), called at 0x5dae,
   0x5dbe with chain +0xd614/+0xd624 and at 0x60c2..0x60e2 with +0xd640/650/660; `sd` at 0x2252 for +0xd634; `lq` reads at 0x2268. [static]
   So the PHY accepts them. Their rate has never been measured. (agentC/dec/PHY_0_86000000.s on the remote)
2. MEM_DMA (0x58000000), or host TX17 -> MCU_DMA0 RX1, with the receive descriptor's buffer in the PHY. agentC section 4 already noted this and
   dropped it because DMA addresses increment (fc08 is one word). True for fc08; not a problem for tables. Never tried.
   No fixed-address mode in the MEM_DMA register header (GLO_CFG, EXT0, EXT1 fields read). One 4-byte descriptor a sample: unmeasured, unlikely to beat the DSP [guess].
3. CMDBT (0x87000000): one init function writes 45 words; the bus header lists it as a bus master with protection ranges. Program format unknown; low value.
4. ICAP, CSI/RDD AHB bridge, XCAP: write out of the PHY only, as documented. No reader mode found.

## Parallel bands and inputs
- Each DSP core writes its own band. The fork reports 3 x 16 MS/s at once with no interference (tx-sdr.md:122) [reported by others, not ours].
  Total ~48-53 M words/s. Only bands 1 and 2 share a tuning range: two blocks 15.6 MHz apart, summed outside, ~31 MHz at most.
  Zero-order-hold images of one land in the other and must be solved jointly.
- Inside a band: one pattern generator, one chain at a time (fc04 [12:10]) [measured before]. Chains have their own digital shifters by name
  (TXFE_85 +0xd130 CFO manual [31], value [26:0]; TXFE_28 +0xd04c), but all chains share the band's write budget, so no extra data rate.

## Writable stores on the transmit side (chain offsets; names from the MT7990-family header, wf4_phydfe_ctrl.h)
| store | size | read at | evidence |
| --- | --- | --- | --- |
| DPD table +0xa000 | 10 banks; 16 useful entries in banks 0-2 (ff44), 8 elsewhere | sample rate, by amplitude | written and heard on air [measured, re/dpdawg] |
| MemDPD tables +0x9000..+0xb500 | 5 x 144 words | by amplitude [inferred] | writable with d010[19]; no effect so far [measured] |
| TX flatness FIR +0xd034..044 | 17 taps symmetric, 9 free, 11 bit | sample rate [inferred] | stock calibration writes it (phy_cal.h:2059) |
| Pre-emphasis FIR +0xd014..028, d340..354 (BW160), d358..36c (BW320) | 18 taps, 10 bit, 3 a word | sample rate [inferred] | names; stock holds non-zero taps |
| OTFIQ FIR slots +0xd610..77c | 7 slots x 30 taps, 10 bit; slot picked by +0xd600/604 | sample rate [inferred] | vendor DSP writes them (phy_cal.h:2186) |
| FD IQ comp +0xd380..39c; TX IQ rows RFINTF +0x6bc | 15 taps; 9 rows x 15 taps | sample rate [inferred] | stock calibration |
| CFR FIR +0xd208..24c | 35 taps, 9 bit | only on clipped peaks [inferred from names] | stock non-zero |
Not found as addressable memory: IFFT buffers, LTF/STF tables, window, tone table. BF profiles are per-subcarrier phases loaded for frames
(mt76 testmode); they shape a frame's spectrum and carry no time samples.

The vendor DSP reads captures and writes filter taps, status and handshake words; no code in it feeds samples to the transmitter [static].

## What a fast table feed could give (lutdac_bound.py, simulation, linear table, no noise)
NMSE for a random complex waveform of the stated bandwidth; "real" = the table's gain range 0.5..1.5.
| envelope | words/s needed | 20 MHz | 100 MHz | 160 MHz | 320 MHz |
| --- | --- | --- | --- | --- | --- |
| 2.5 MHz pair, real | 170 M | -7.6 dB | -6.1 | -4.3 | -1.9 |
| 2.5 MHz pair, free gain | 170 M | -29 | -9.6 | -6.9 | -3.0 |
| 0.625 MHz pair, real | 42 M | -6.4 | -1.5 | -0.9 | -0.3 |
So even a perfect feed is worse than the MAC path's -10..-14 dB. The gain range is the main limit. Taps carry 3 real values a word,
at most ~1.5 times fc08's information per word. If the register bus is 32 bits at 160 MHz [inferred], 160 M words/s is its ceiling.

## Experiments, in order (all need TX off except 4)
1. `wide_store.patch` (applies, compiles; not run) adds OCC_BENCH_WIDE to the DSP program; `wide_run.py` writes DPD bank 0 of band 0 chain 1
   (0x8301a000, 32 words) with 4/8/16-byte stores, reads back, restores. ~36 cycles for 16 bytes: cost is per transaction, 71 M words/s.
   ~144 cycles: per word, and the ceiling stands for this writer. Lowest risk: the vendor does the same store.
2. `dma_phy.py dtcm`, then `one`, then `rate`: MEM_DMA into the same bank, register writes only. Not run on hardware; `--dry` checked only the op lists.
   HAZARD: a descriptor to an unreachable address once killed the MCU command path until RESET_MT + reload (mcu_dma.h). Do 1 first; occupancy and receiver off.
3. Three bands at once: OCC_BENCH_SEQ on cores 0, 1, 2 together, each to 0x8308fc08 (its local address), period 41, late counts against each alone.
4. FIR in the pattern's path (transmits, dummy load): tone fc00 0x82040100 (+10 MHz), chain 1 +0xd030 |= 1, then +0xd044 = 0 and
   +0xd034 = 0x200 (outer pair only). Taps at 320 MS/s: the tone vanishes (2 cos 90 deg); at 640 MS/s: +3 dB; no change: FIR not in the path. Restore d034 = 0, d044 = 0x200.
Only if 1 or 2 clearly beats 20 M words/s is it worth building a table feeder, and then as a wideband codeword modulator, not as raw I/Q.
