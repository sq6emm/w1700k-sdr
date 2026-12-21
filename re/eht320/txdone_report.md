# txdone: why our band-2 ALTX frames never complete or free, and what to write

This was static research only. Nothing touched the unit (192.168.12.83). Only grep and python3 were run on the remote; no containers were needed.

Tags:
- [coda]: vendor register headers. `mt7990_coda` is the mt_wifi copy. The gen4m `coda/mt7990` copy keeps the field descriptions.
- [drv]: vendor driver source or mt76.
- [rom]: WM ROM, listing `macE/wm_rom_00800000.s`.
- [wm] / [tm]: stock sunp WM `~/work/w1700k-stock/sunp/wm_2_e0091c00.s` / TM `tm_2_e008d000.s`, file addresses.
- [inf]: inference.

Short paths used below:
- V = notebook `src/air6/package/mtk/mt7990-wifi/src/wifi/`
- G = notebook `src/noth/connectivity/wlan/core/gen4m/include/chips/coda/mt7990/`
- M = notebook `src/mt76/`

## 0. Headline

1. **The unicast frame retries forever because REM_TX_COUNT = 31 means "unlimited".**
   - The vendor has `MT_TX_RETRY_UNLIMIT 0x1f` and `MT_TX_LONG_RETRY 0x0f` (V wlan_hwifi/chips/mac.h:42-44). gen4m has `TX_DESC_TX_COUNT_NO_LIMIT 31` and `TX_DESC_TX_COUNT_NO_ATTEMPT 0` (gen4m include/nic/nic_tx.h:383-386).
   - The vendor uses REM = 0x0f for ACKed frames and REM = 1 for test mode (`fTX_bNoRetry`, "for testmode usage", V wlan_hwifi/chips/bmac_connac.c:611-621). mt76 uses `tx_count = 15` (M mt7996/mac.c:938, 989).
   - TX_COUNT is the count of attempts already made and should start at 0.
   - Our DW3 0xc000ffc0 has REM = 31 and TX_COUNT = 31. [drv, high]
2. **Your later experiments probably never reached the air.** The first frame with no retry limit never leaves the head of the FIFO ALTX queue, and FREEPG never recovers, so every frame enqueued afterwards waits behind it.
   - "Changing NO_ACK, BA_DISABLE, REM/TX_COUNT made no difference" is what that head-of-line block would produce. [inf, high]
   - Every experiment must start from an empty PLE. Reload the WM, or flush (section 4) and check that FL_QUE_CTRL shows PKT_NUM = 0.
3. **The TXD does not encode what the brief says.**
   - DW0 0x1200041c decodes to Q_IDX = 9 (= AC21, WMM set 2, AC1) and PKT_FT = **0 (CT, cut-through)**. It is not SF: PKT_FT is [24:23], and SF would be bit 23 = 0x00800000 (M mt76_connac3_mac.h:221-224; coda `WF_TX_DESCRIPTOR_PKT_FT_MASK 0x01800000`).
   - DW7 0x1fff0000 sets reserved bit 28 (mt76: DROP_BY_SDO) and **HM = 1** ("MAC TXP follows": the 802.11 header is then read as a TXP). It also sets **CTXD = 1 with CTXD_CNT = 15** (cascaded TXDs) and reserved bits [21:16]. Sources: V mt_wifi/include/chip/mt7990_coda/WF_TX_DESCRIPTOR_BESRA_c_header.h:197-217, M mt76_connac3_mac.h:295-305. The vendor writes DW7 = TXD_LEN 0 (bmac_connac.c, "dw7").
   - This is a CT frame with a garbage TXP and a cascade count. The PLE release function makes a host report (TX-free) only for CT TXDs: HOST_REPORT_NUM, G wf_ple_top.h: "RSL_TXD_NUM … include the no host report (not CT) TXD packets".
   - So the release of our broadcast frame most likely tries to build a host report from garbage tokens toward the HIF report queue, and stalls. That matches "sent once, then nothing else". [coda + inf, medium-high]
4. **The PLE's per-FID metadata does not match the TXD.** A CPU-allocated FID gets its "relay buffer" record from ALLOCATE_0/2 (G wf_ple_top.h ALLOCATE_0/2, RL_BUF_CTRL_1..3):
   - TGID (must equal DW1[13:12]);
   - SRC (must equal DW6[31:30]);
   - TID (must equal DW1[24:21]);
   - PKT_FT (must equal DW0[24:23]);
   - TXBYTE_COUNT (must equal DW0[15:0]);
   - TXCNT and QID.

   We write ALLOCATE_0 TGID = 0 (TXD TGID = 2), PKT_FT = 3 (TXD 0) and TXBYTE = 0 (TXD 0x41c). Make them match. [coda, medium]

## 1. Q1: what an SF CPU-port frame needs to complete and be released

Path, from the coda [coda] and from the ROM free routine (macE §2, ROM 0x822bf0) [rom]:
1. The LMAC transmits the head of the PLE queue, finishes it (ACK, no-ACK, retry limit reached, or flush), and hands the FID back to the PLE.
2. The PLE enqueues the FID to the release target for its class:
   - band-2 function queue (ALTX/BMC/PSMP): RELEASE_CTRL_4 NOR_BN2_RLS (PID 3 / QID 0x7f in our dump). The coda note says: "only support BN2 FuncQ. BN2 AC Queue would follow NOR_RLS".
   - dropped frames: RELEASE_CTRL_0 DROP_RLS, PID 3 / QID 0x7d = RLS3.
   - beacons: BCN2_RLS.
3. PID 3 is the PLE control port, with queues RLS 0x7f, RLS2 0x7e, RLS3 0x7d and RLS4 0x7c (V mt_wifi/chip/mt7990/mt7990_dbg.c:24-50).
   - **QID 0x7f "RLS Q" is the hardware free queue.** The ROM frees a FID by enqueueing it there (sub-type 1) [rom].
   - For SF/FW frames the hardware returns the pages to the free list. No firmware draining is needed.
   - For CT frames it first builds a host report. The PSE packet carries the MSDU_IDs and goes to the HOST_REPORT0..2 target picked by TXD.SRC: SRC0 → HOST_REPORT0 SRC0_RPT; SRC3 = "CPU host report" → HOST_REPORT2 SRC3_RPT; WM-CPU MSDU IDs → WMCPU_RPT.
   - In stock, those reports reach the WM/WA through MCU-DMA rings named "TxFreeDone to WM" and "TxFreeDone to WA" (string table near tm_3 0xe0147d3a). The WM has an IRQ "WH_PROJ_INT_IRQ_WF_TXFREEDONE_TO_WM_CODE".
   - Our firmware arms none of that, so **avoid CT (PKT_FT 0) entirely.**
4. "QID 0x1f": in the older 2-band enum, 0x1f was `ENUM_UMAC_LMAC_PLE_TX_Q_RELEASE` ("only for hw free queue", V wlan_hwifi/tools/mt7990_coda/mt7990_dbg.h:106). PLE_FUNC_CTRL_0 DIS_STA_RLS_TO_1F [6] is the release target used for frames of a *disabled STA*.
   - On this 3-band PLE, PID 2 / QID 0x1f is "PSMP Q2". The release queues are PID 3 / 0x7c..0x7f.
   - Bit 6 matters only with the DIS_STA map. It is not our problem (you already found that copying stock changed nothing).
5. Stock never writes RELEASE_CTRL_x or HOST_REPORTx. A scan3 of 0x820c0000..0x820c00ff over sunp wm_2, tm_2, wm_8 and the ROM shows only:
   - 0x060 |= 0x400000;
   - 0x06c / 0x070;
   - 0x088;
   - 0x0b0 / 0x0b8 / 0x0bc;
   - the INT masks 0x080 / 0x084 / 0x08c;
   - GC resets.

   The defaults are what stock runs with. Your release config is not the problem [wm/tm/rom].
6. TX status (TXD DW5 TXS2M b9 / TXS2H b10) is **not** needed for release. Leave them at 0, because a TXS to MCU goes to the "TxRPT to WM" ring, which nobody drains.

Counters and status that tell where it stops [coda, G wf_ple_top.h]. Read them before and after each enqueue:

| reg | addr | meaning |
|---|---|---|
| CPU_ENQ_PKT_NUM | 0x820c0404 [15:0] | +1 per CPU enqueue to LMAC (proves the enqueue was accepted) |
| HOST_REPORT_NUM | 0x820c040c | [15:0] RSL_TXD_NUM = TXDs processed by the release function (CT and non-CT); [31:16] host reports made |
| RLS_MSDU_PKT_NUM | 0x820c0408 | [15:0] TXDs with a host report, [31:16] MSDU_IDs reported |
| QUEUE_EMPTY | 0x820c0360 | b12 ALTX_2, **b31 RLS, b30 RLS2, b29 RLS3, b28 RLS4** (1 = empty) |
| FL_QUE_CTRL_0 | 0x820c03e0 | ALTX2: write **0x9c220000** (QID 0x1c, TGID 2, PID 2, WLAN 0); RLS: **0xff030000**; RLS3: **0xfd030000**. Read 0x3e8 (HEAD [12:0] / TAIL [28:16]) and 0x3ec (PKT_NUM). Also try WLAN 0xfff (0x9c220fff) to see which address holds the frames |
| INT_N9_ERR_STS | 0x820c0304 | b2 Q_CMD_ERR_P2, b6 DOUBLE_RLS_ERR, b12 DATA_OPER_ERR_P2, b17 LMAC_HANG_ERR (W1C) |
| INT_N9_ERR_STS_1 | 0x820c0308 | b20 BN2_MACTX_HANG_ERR, b21 BN2_TXCMD_HANG_ERR |

How to read them:
- ALTX2 non-empty and RSL_TXD_NUM unchanged: the LMAC never handed the FID back. This is the unlimited-retry case, or the MAC is waiting on something.
- RSL_TXD_NUM up but pages not back, or RLS / RLS3 non-empty: the release function is stuck. This is the CT host-report case.

## 2. Q2: retry limit

- The data/management MPDU retry limit is **TXD DW3 REM_TX_COUNT [15:11]**. 31 = unlimited, and TX_COUNT [10:6] = attempts already made, starting at 0 [drv, high].
- The vendor's other knobs:
  - DW2 REMAINING_TX_TIME [25:16] (lifetime), used only with `ApplyRetryLimit` (bmac_connac.c:605-606). 0 = none.
  - NO_ACK (DW3 b0) + REM 0x1f for no-ACK frames: a single attempt, because no ACK is expected.
- Not the source:
  - AGG MRCR (band 2: 0x830e2050) sets only the RTS-fail limit [11:7], the BAR count [15:12] and RTY_MODE [1:0] (the mt7915 coda documents these).
  - The LWTBL has only counters (DW19 DATA/MGNT_RETRY_CNT, DW9 MPDU_FAIL_CNT). It has no limit field.
- The PLE keeps its own 5-bit TXCNT per FID, set from ALLOCATE_2 CPU_TXD_TXCNT [30:26]. Write it equal to DW3 TX_COUNT, i.e. 0 [coda].
- How stock bounds it:
  - The vendor ATE sets REM = 1 (bmac_connac.c:613-616).
  - On mt799x the stock test mode makes its PPDUs in firmware (macA §0.1) through the MURU/TXCMD test engine (`testEngTxFrames`, "TXP FreeCnt", tm_3 strings). It does not use an ALTX stream.

## 3. Q3: queue numbering

- TXD Q_IDX is the LMAC queue enum: 0x00..0x0f = WMM set × 4 + AC; 0x10 ALTX0, 0x11 BMC0, 0x12 BCN0, 0x13 PSMP0 (M mt76_connac3_mac.h:11-18). **The band comes from TXD TGID, not from Q_IDX.**
  - Vendor: `q_idx = MT_LMAC_ALTX0` for all bands, with TGID = band_idx and DIS_MAT for ALTX..BCN (V wlan_hwifi/chips/bmac_connac.c:518-541, 713-715).
  - mt76 does the same (M mt7996/mac.c:957-981).
  - So **Q_IDX 9 is AC21 (WMM set 2, AC1 = BE), not ALTX.** For band-2 ALTX the TXD needs Q_IDX = 0x10 with TGID = 2.
- The PLE queue address (PID 2, QID 0x1c, TGID 2) = "ALTX Q2". Band-2 BMC/BCN/PSMP are 0x1d/0x1e/0x1f; NAF 0x18, NBCN 0x19, FIXFID 0x1a (V mt_wifi/chip/mt7990/mt7990_dbg.c:24-50; M mt7996/debugfs.c:587). Its empty bit is QUEUE_EMPTY b12.
  - So the PLE enqueue to 0x1c is right. The TXD Q_IDX (9) disagrees with the queue the frame sits in, and the LMAC uses TXD Q_IDX for EDCA/ARB/release accounting [inf].
- Is ALTX right for a stream? Yes, for single non-aggregated MPDUs at a fixed rate:
  - ALTX is a FIFO "always TX" queue (ARB TQSM0 ALTX0_START0..4; AALCR4 ALTX agg limit).
  - Its cost is head-of-line blocking: one unreleased frame stops everything behind it.
  - For broadcast test frames the BMC queue (PLE QID 0x1d, TGID 2; TQSM0 BMC0_START bits 8..11, which you already set at bit 8) is the natural alternative.
  - Per-STA AC queues (PID 2, QID = AC, WLAN = wcid) go through the DRR/TXCMD scheduler and need much more set-up. Avoid them.

## 4. Q4: flushing a stuck queue

1. **LMAC queue flush (ARB)** [coda; semantics from the documented mt7915 coda]:
   - TQFM0 = BN+0x3210 → **band 2 = 0x830e3210** (mt7990_coda bn0_wf_arb_top.h:124). The ALTX0_FLUSH0..4 bits are [4:0] (BMC [11:8], BCN [19:16], PSMP [28:24]).
   - The bits are W1S: "Stop the queue … the current transmitting packet will be aborted and will not retry … Read: 1 under flush, cleared by HW".
   - After a flush, re-arm with TQSM0 0x830e3160 ("Once stop or flush or trap happened, FW should set START again").
   - The flushed frames are released on the DROP path (RELEASE_CTRL_0 DROP_RLS = RLS3 0x7d) [inf].
2. **PLE dequeue to the free queue** (ROM HAL, macE §2/§4) [rom + coda]. Do this after the LMAC no longer owns the head: TX disabled and flushed first.
   - Find the head: FL_QUE_CTRL_0 = 0x9c220000, then HEAD/TAIL/NUM from 0x3e8/0x3ec.
   - For each FID, or as one range:
     - C_DE_QUEUE_1 0x820c0334 = TAIL<<16 | HEAD;
     - C_DE_QUEUE_2 0x820c0338 = **0x7f00c000** (re-enqueue destination PID 3, QID 0x7f);
     - C_DE_QUEUE_4 0x820c0340 = 0x1fff;
     - C_DE_QUEUE_0 0x820c0330 = **0x9c93a000 | wlan** (EXEC, SRC QID 0x1c, ENQ_VLD, ENQ_SUB 1, DEQ_SUB 3 = range, PID 2, TGID 2). For one FID use DEQ_SUB 2: **0x9c92a000**, with HEAD = TAIL = fid.
     - Poll C_DE_QUEUE_3 0x820c033c: BUSY b31 = 0, ERROR b30 = 0, and HEAD/TAIL must echo the range.
   - Your earlier attempt (DEQ_SUB 0, WLAN 0xfff, while TX was on) probably failed for one of two reasons: the head FID was owned by MACTX in the middle of a retry, or the wlan field did not match the queue address. Use the WLAN value under which FL_QUE_CTRL showed the packets.
3. **WTBL drop** [coda, low]: LWTBL DW31 DROP = bit 24 (WF_LWTBL_BESRA_c_header.h:1359). For wcid 3: WDUCR 0x820d4370 = 0, then RMW 0x820d837c |= 0x01000000 (window from macC §1). Untested whether ALTX/DIS_MAT frames honour it.
4. **Stock flush** [tm]: `txmFlushQueueToDiscard` / "Flush TX Q[0x%x] BN[%u] OWN_MAC[%u] timeout" (tm_2 e00d1f14..e00d20e4) go through the HAL function pointers *(0x0220e074) and *(0x0220e080), with IDs 0x0301_0020/0x30/0x31/0x32 + band<<16, the queue index and a timeout of 1000.
   - This is an ARB flush with polling [inf]. It is not decoded further.
5. Last resort [rom]: the PLE/PSE logic reset that the ROM init does, GC 0x820c0000 bit 1 set then clear (ROM 0x833966..0x83398c, the same for PSE 0x820c8000).
   - It wipes every queue, and the init that follows (quotas etc., macE §3/§5) must be redone. Use it only with all ports idle.

## 5. Q5: band-2 MIB enable (stock)

The stock WM init loops over bands 0..2 [wm e00a6b30..e00a6b60]:
- It memcpys 12 bytes from DLM 0x022182b4 = wm_5 bin offset 0x890c (using the macI DLM shift 0x0220f9a8). The words are **{0x7fffffff, 0x00000000, 0x07feffff}**.
- It calls e00c4898(&s, 1, band) → ROM API *(0x0081ad80) = ROM 0x8269ae(s[0], -, 1, band), then *(0x0081ad84) = ROM 0x8269da(s[2], band).
- Then e00d00e2(1, 1, band) → *(0x0081ad88) = ROM 0x8269f2(1, 1, band).
- The TM does the same (tm_2 e00c7288..e00c72b0).

The ROM band helper 0x826996 adds 0x10000 for band 1 and **0x1000000 for band 2**. So the band-2 MIB is at 0x830ed000.

Register effect for band 2 [rom; fields from G bn0_wf_mib_top.h]:
1. M0SCR0 **0x830ed000 = 0x7fffffff**: all time/idle/ED enables; MIB_COUNTER_RD_CONTROL b31 = 0.
2. A ROM set-field call: ID (0x22+band)<<16 = 0x240000, value 0. The ID is not resolved [gap].
3. M0SCR1 **0x830ed004 = 0x07feffff**: TXDUR b8, RXDUR b9, TX_TIME b20, … all except b16 NON_ED.
4. A ROM set-field call: ID 0x2201e0 + band<<16 = 0x2401e0, value 0 [gap].
5. MMCR **0x830ed0f0 |= 1** (RESET: "Reset all counter in memory, MIB clears this bit when it is finished"). Then poll bit 0 until it reads 0, up to 1000 reads.
   - Without this the memory-based counters (offset ≥ 0x400) are never initialised. That is the likely reason nothing counts on our firmware [inf].

## 6. Ranked experiments

Before every experiment, start from an empty PLE: reload the WM, or run B1 + B2, and require FL_QUE_CTRL(ALTX2) PKT_NUM = 0 and FREEPG back to its boot value.

### (a) Send each frame once and get it released

| # | write | why | conf |
|---|---|---|---|
| A1 | DW3 = **0xc0000800** (REM_TX_COUNT 1, TX_COUNT 0; keep SN/PN valid). For no-ACK use 0xc0000801 | 31 = unlimited retries (vendor mac.h:42) | high |
| A2 | DW0 = **0x2080041c** (Q_IDX 0x10 ALTX0, PKT_FT 1 SF, 1052 B). Alternative **0x2180041c** (PKT_FT 3 = FW, the stock format for frames the firmware enqueues: vendor beacons, mt76 inband-disc) | Q_IDX 9 = AC21 and PKT_FT 0 = CT (host-report path) | high (decode) / med (effect) |
| A3 | DW7 = **0x00000000** | clears HM/CTXD/CTXD_CNT 15/bit 28 | high (decode) / med (effect) |
| A4 | ALLOCATE_2 0x820c0358 = **0x0100041c** (PKT_FT 1, TXBYTE 0x41c, TXCNT 0; 0x0300041c with A2-alt) then ALLOCATE_0 0x820c0350 = **0xa0000000 \| ceil(1052/4)=0x107** → 0xa0000107 (TGID 2, TID 0, SRC 0, QID 0) | relay-buffer metadata must match the TXD (coda ALLOCATE_0/2) | medium |
| A5 | DW5 = 0x00008000 (FL); keep DW6 = 0x1c (DIS_MAT, DAS, MSDU_CNT 1) | the vendor sets FL/DIS_MAT for forced-link/ALTX | low-med |
| A6 | Check after each send: CPU_ENQ_PKT_NUM +1, RSL_TXD_NUM (0x820c040c[15:0]) +1, QUEUE_EMPTY b12 → 1 and b28..31 = 1, FREEPG restored, INT_N9_ERR_STS(_1) clean | localises the stop point | — |
| A7 | If it is still stuck with RLS/RLS3 non-empty or HOST_REPORT_NUM rising: HOST_REPORT0 **0x820c0090 \|= 0x2** (DIS_HOST_RPT) | proves the host-report stall | medium (diagnostic) |

Also check (A8, low): a 1052-byte frame spans 9 × 128-B pages. The 0xa0000000|fid<<15 window being linear across the page chain is unproven (macE gap). Read the frame back, or follow PL_QUE_CTRL_0 0x820c03f4, or first test with a frame of ≤ 96 B (one page).

### (b) Flush the stuck queue

| # | sequence | conf |
|---|---|---|
| B1 | ARB_SCR 0x830e3000 \|= 0x100 (TX off); TQFM0 **0x830e3210 = 0x1f**; poll until (rd & 0x1f) == 0; TQSM0 0x830e3160 = 0x11f; TX on. Watch QUEUE_EMPTY b12 / b29 and FREEPG | medium |
| B2 | With TX off, after B1: FL_QUE_CTRL_0 = 0x9c220000 (and 0x9c220fff); dequeue the range into RLS: C_DE_QUEUE_1 = tail<<16\|head, C_DE_QUEUE_2 = 0x7f00c000, C_DE_QUEUE_4 = 0x1fff, C_DE_QUEUE_0 = 0x9c93a000\|wlan; poll 0x820c033c | medium |
| B3 | Two-step alternative: C_DE_QUEUE_0 = 0x80028000-style dequeue without ENQ_VLD (0x9c02a000\|wlan with C_DE_QUEUE_1 = fid<<16\|fid), then free: C_EN_QUEUE_1 = 0x1fff0000\|fid, C_EN_QUEUE_0 = **0xff01c000** (ROM 0x822bf0) | medium |
| B4 | LWTBL wcid 3 DW31 DROP: WDUCR 0x820d4370 = 0; 0x820d837c \|= 0x01000000 | low |
| B5 | PLE logic reset GC 0x820c0000 b1 pulse (then redo PLE init) | low (destructive) |

### (c) Band-2 MIB counting

| # | sequence | conf |
|---|---|---|
| C1 | 0x830ed000 = 0x7fffffff; 0x830ed004 = 0x07feffff; 0x830ed0f0 \|= 1, poll b0 == 0 | medium-high (stock values; the two ROM set-field calls are not reproduced) |
| C2 | Exact stock: call the ROM API from the WM: `(*(fn*)0x0081ad80)(0x7fffffff, 0, 1, 2); (*(fn*)0x0081ad84)(0x07feffff, 2); (*(fn*)0x0081ad88)(1, 1, 2);` These use gp-relative ROM pointers, so they need the ROM's gp, as the existing ROM-helper calls do | medium |
| C3 | If TX-frame counters still stay 0: read and then set PLE RELEASE_CTRL_3 0x820c00a8 MIB_TYPE_EN [14:12] = 7 (data/ctrl/mgmt; stock never writes it, so compare with a stock read first) | low |

## 7. Gaps

- The unit's actual RSL_TXD_NUM, HOST_REPORT_NUM and RLS-queue state are not known. A6 decides between "the LMAC never released it" and "the release is stuck".
- Whether the hardware takes the retry count from TXD DW3 or from the relay TXCNT. Set both.
- The meaning of the two ROM set-field IDs in the MIB init (0x24_0000, 0x24_01e0). The decode of the HAL flush IDs 0x0301_00xx.
- Whether RLS3 (DROP target, 0x7d) is freed by hardware like 0x7f. Watch QUEUE_EMPTY b29 after B1.
