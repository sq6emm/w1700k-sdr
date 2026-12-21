# MT7990 PHY TX scrambler seed: static research (nothing touched the unit)

Short answer: the band PHY TX block has a debug override for the scrambler seed, **CR_BAND_TXFD_7 at BN+0xB010**:
SET_SCSEED is bit 20 and SCSEED is bits [18:12] (7 bits). On band 2 that is **0x8328B010**. No vendor firmware image
(2024 vendor or 2026 linux-firmware; mt7990, mt7992, mt7996; normal or testmode) writes these bits, so nobody has
validated how they behave. Measure them before relying on them.

Source trees (on the notebook): /tmp/claude-1000/s/893765047286/scratchpad/src/ (air6 = mt7990-wifi mt_wifi; rk/b7622 = mt7915-era mt_wifi).
Firmware disassembly (on the remote): ~/work/w1700k-re/agentE/d2/*.s (decrypted, Zbs-aware), scanned with agentE/scan3.py.
Below, B = bellwether_coda = air6/package/mtk/mt7990-wifi/src/wifi/mt_wifi/include/chip/bellwether_coda/

## 1. Band stride (BN base = 0x83080000 + band*0x100000)
- Header evidence: B/bn0_phyrx_ctrl.h:17 BN0_PHYRX_CTRL_BASE = 0x83080000, B/bn1_phyrx_ctrl.h:17 and B/bn1_phytx_ctrl.h:17 BN1_* BASE = 0x83180000.
  The TX-control block (phytx) is documented only for band 1 (BN1), so the band-0 address is taken as BN1 - 0x100000.
- Code evidence (mt7990 2026 WM, d2/mt7990_wm_2_e0008000.s): e000e1ee..e000e210: `lui a3,0x83080; addi a3,0x14; slli a0,a0,0x14; add a3,a3,a0`
  then `sw 0x0103ffff` and `sw 0` = a per-band reset pulse at 0x83080014 + band<<20. The testmode TXFD functions
  (d2/mt7990_wm_tm_2_e0008000.s e00837a0.., e00839ea..) also OR a band offset of `lui 0x100` (= 0x100000) into 0x8308bxxx.
- With the user's band 2 at 0x83280000, everything below is BN0 + 0x200000.

## 2. Candidates (ranked)

### #1 (high confidence that it is the right register, medium that it fixes EHT): CR_BAND_TXFD_7 = BN+0xB010
B/bn1_phytx_ctrl.h:226 `BN1_PHYTX_CTRL_CR_BAND_TXFD_7_ADDR (BASE + 0xB010)`; fields at lines 1162-1173:
| bits | name | mask |
|---|---|---|
| [20] | CR_BAND_TXFD_SET_SCSEED | 0x00100000 |
| [18:12] | CR_BAND_TXFD_SCSEED (7 bit) | 0x0007F000 |
| [10] | CR_BAND_TXFD_CSCRM_DIS (probably "CCK scrambler disable", next to CCKPREAMBLE; not for OFDM) | 0x00000400 |
| [9] | CR_BAND_TXFD_CCKPREAMBLE | 0x00000200 |
| [31:28] | undocumented. Vendor sets it to 1 in continuous-TX mode (see below) | |
Addresses: band0 **0x8308B010**, band1 0x8318B010, band2 **0x8328B010**.
Note that the header offsets are NOT TXFD_n*4: TXFD_1=B000, TXFD_4=B004, TXFD_5=B008, TXFD_6=B00C, TXFD_7=B010, TXFD_8=B014, TXFD_11=B020, TXFD_12=B024 (lines 222-229).
How vendor code uses it: never for the seed. The only B010 writes in any image are mt7996/mt7992 WM continuous-TX setup: d2/mt7996_wm_8_e0031800.s e0040a54..e0040a7a
(`lw B010; bfoz [27:0]; or 0x10000000; sw`), together with B024 MODE[6:4]=1 (e0040a58..e0040a6c). The 2026 mt7990 WM and wm_tm images never touch B010 at all
(scan3 over 8308b004..8308b01c found only one B004 store). No mt_wifi/mt76/hqa code or string references SCSEED (grep across all trees and mt_wifi.ko strings).
The field name says "set scrambler seed", and it sits next to the CCK preamble/scrambler controls inside the TX frame-data (TXFD = scrambler/encoder) block.
It is almost certainly a debug override: SET_SCSEED=1 makes the scrambler use SCSEED instead of the per-PPDU (pseudo-random/incrementing) seed. [inference]

### #2 (medium): pulse CR_BAND_TXFD_LOGRST between PPDUs = BN+0x14 bit 17 (band2 0x83280014)
B/bn0_phyrx_ctrl.h:24 RST_CTRL at BN+0x0014; :558 TXFD_LOGRST mask 0x00020000; :552 TXFD_CSRRST 0x10000000.
The mt7915 header (rk/.../mt7915_coda/wf_phyrx_ctrl.h:947,958) documents `CR_BAND0_TXFD_LOGRST[17] 1: Reset` and `CR_BAND0_TXFD_CSRRST[28] 1: Reset (Scrambler)`.
The vendor pulses BN+0x14 = 0x0103ffff then 0 (bits 0..17 and 24, which includes TXFD_LOGRST but NOT CSRRST): mt7990_wm_2 e000e20e/e000e210, e001bc10, e001bdd0, e002bab0
(the testmode image has the same at e000f0b8, e001cc72, ...). If the seed is a free-running LFSR/counter, a TXFD-only logic reset (write 0x00020000, then 0) while the band is idle
should restart it from its reset value, so every PPDU after a pulse gets the same seed. Side effects: it also resets the TXFD pipeline; never pulse it mid-PPDU.

### #3 (low/medium): pulse CR_BAND_TXFD_CSRRST = BN+0x14 bit 28
"Reset (Scrambler)" in mt7915. No vendor image ever writes it. It probably resets the TXFD CSR/scrambler state and may also clear TXFD_x configuration
(so rewrite B000/B004/B010/B024 afterwards). Try only if #1 and #2 fail.

### Not the scrambler (don't confuse): CR_BAND_TXFD_4 = BN+0xB004
FRM_RAND_INIT[31], FRM_MPD[29:28], FRM_RANDSEED[27:20] (8 bit), FRM_STBC, FRM_EXTLTF, FRM_HT_LENGTH (B/bn1_phytx_ctrl.h:1108-1128).
This is the internal random-payload generator of the PHY's continuous-TX ("TXFD mode") frame generator (vendor writes B004=0x30000000 everywhere:
mt7996_wm_8 e0038816, mt7992_wm_7 e003aeee, mt7990 wm_tm e0083b7e via `lui 0x30000`). It matters only if you transmit with the PHY-generated payload (TXFD mode B024[6:4]=1).
In that case RAND_INIT=1 with a fixed RANDSEED presumably makes the payload repeat. It does not set the scrambler.
B020 = TXFD_11 "RSVD" [31:0] (vendor sets 0x00100000 in continuous TX). B024 = TXFD_12: MODE[6:4], CCKSTART[3], CCKSTOP[2], OFDMSTART[1], OFDMSTOP[0].

## 3. 7-bit vs 11-bit (EHT)
- The MTK field is 7 bits (header revision 2021-08, a Wi-Fi 7 chip). The RX side (mt_dmac.h RXV "ScrambleSeed:3") is legacy and unrelated.
- IEEE 802.11be: as I recall it, an EHT PPDU's data field uses an 11-bit scrambler (S(x)=x^11+x^9+1), and SERVICE bits 0..10 carry the init.
  Non-HT/HT/VHT/HE use the 7-bit x^7+x^4+1. **I could not check the standard text here, so treat this as unverified.** It contradicts re/ehtA/report.md section 4, which assumed 7 bits.
- Check from a capture with the existing seed_recovery tooling: does the data keystream repeat every 127 bits (7-bit) or every 2047 bits (11-bit)?
  You can also try both LFSRs on the first 11 descrambled SERVICE bits. If EHT is 11-bit, SCSEED[18:12] might feed only part of the state.
  Possible extra seed bits would be the undocumented TXFD_7 bits [11], [19] or [27:21]; see the writability probe in step 5 below.

## 4. Minimal sequence to try (band 2; band idle; RMW so the undocumented bits are kept)
```
R0 = rd(0x8328B010)                      # 1. read and log it (expect SET_SCSEED=0). Also log 0x8308B010/0x8318B010 for comparison
seed = 0x5D                              #    any NON-zero value (an all-zero LFSR leaves the data unscrambled or stuck)
v = (R0 & ~0x0017F000) | (seed << 12)
wr(0x8328B010, v)                        # 2. seed value first
wr(0x8328B010, v | 0x00100000)           # 3. then SET_SCSEED=1 and leave it set  -> expected 0x0015D000 | (R0 & ~0x0017F000)
send N identical EHT PPDUs; recover the per-PPDU seed (first 7 or 11 SERVICE keystream bits); expect the same value every time.
```
If the seed still changes:
 4. Treat SET_SCSEED as a load strobe instead of an override: before EVERY PPDU write v|0x00100000, then v (pulse), then send.
 5. Writability probe (idle, then restore R0): write R0 | (1<<b) for b in {11,19,21..27} one at a time, read back, note which bits stick. Also confirm [20] and [18:12] read back.
 6. Fallback #2: before each PPDU: wr(0x83280014, rd|0x00020000); wr(0x83280014, rd & ~0x00020000)   (TXFD_LOGRST pulse; vendor style is a whole word then 0, but keep the other bits).
 7. Fallback #3: the same with bit 28 (0x10000000, TXFD_CSRRST), then rewrite B010 (step 2-3), B000/B004/B024 if they changed.
Check: if the seed now matches across PPDUs but the field also changes non-EHT frames, that is expected. Test a HE SU or VHT PPDU too, because 7-bit is certain there.
Restore: wr(0x8328B010, R0).

## 5. Searched with nothing found
mt76 upstream and MTK patches (only PATCH_SEC_ENC_TYPE_SCRAMBLE = firmware-download crypto), mt_wifi testmode/ATE/HQA (no scrambler command; the "TxfdMode" in mt_wifi.ko is
the RF_TEST TX-continuous mode), gen4m coda (no PHY headers), mt7990_coda/mt7992_coda (MAC only, no PHY), tmac headers (only "CTS_DYNBW BW in scramble seed" = non-HT BW signalling),
WF_TX_DESCRIPTOR (no seed field), 2026 mt7990 ROM patch (no PHY refs).
