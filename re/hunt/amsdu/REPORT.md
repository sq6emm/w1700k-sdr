# Shorter pause between EHT-320 PPDUs: A-MSDU MPDUs of up to 16 KB (2026-12-22)

**Verdict: works.** 380 symbols MCS13: pause ~1000 us (stream) / 769 us (retry + short ODTR) -> **202 us**, own symbols on air **95.3 %** (83 % / 86.3 %).
The pause follows the MPDU count (115 instead of 470), not bytes or MSDUs. Contents decoded from the receiver, byte for byte. Not in the stream feeder yet.

## Pause [measured, WM 1 MHz clock, TXD_END -> next TXV; 10 PPDUs a case; no MAC/PHY error]
| symbols | MPDUs (largest) | mode | pause | own symbols / period |
|---|---|---|---|---|
| 380 | 470 (3968 B) | retry, ODTR short | 769 us | 86.3 % |
| 380 | 164 (11.4 KB, within the 802.11 limit) | retry, short | 283 | 93.9 % |
| 392 | 169 (11.4 KB) | retry, short | 283-292 | 94.1 % |
| **380** | **115 (16 252 B with FCS)** | **retry, short** | **202** | **95.3 %** |
| 380 | 115 | fresh PPDUs from the queue, short | 261 | 94.3 % |
| 380 | 115 | retry / queue, ODTR default | 238 / 297 | 94.7 / 93.7 % |
| 80 | 99 / 35 / 25 | retry, short (99: gap/cases.log) | 175 / 76 / 58 | - / 89.3 / 90.7 % |
Fit: ~18 us + 1.6 us an MPDU, + ~0.5 us an MPDU if not retried. Receiver (band 1, 40 MS/s, 1 us bins): off 204-206 us, on 5217-5219 us, six captures;
5 s: 924 PPDUs, period 5423.3 us, 95.29 % (r8.log). "short" = 0x830e40cc = 0x00020004.
Baseline with the queue at 380 symbols was not repeated here (~1000 us is the README's number).

## Why frames above 4095 B hung: the PSE page quotas, not the length limit
Our firmware leaves PSE at reset values. Raise the MINIMUM quota, [12:0]; the reservation only fills when traffic runs, so send a few ordinary A-MPDUs before
the first big frame. Tried without that traffic, the same values still hung (this misled e6, e9, e10, e11).
- 0x820c8110 (HIF0), 0x820c8124 (LMAC0), 0x820c8134 (MDP) = 0x1fff0090 (0x90 pages; 1024 in all). Check: 0x820c8150, 8164, 8174 read 0x90.
  Raising PLE, PLE1, LMAC2, MDP2 instead does NOT help. Which of the three is needed was not separated.
- Also set, need not proved: 0x820c00bc = 0x08000800, 0x820c00ac = 0xffffffff (both stock values).
- MediaTek's description says to set quotas before the PSE reset is released; live writes worked in every run here.

## Descriptor (one PLE page of 16 words an MPDU, 2..4 buffers)
- DW0 = 8<<25 | (sum of buffer lengths + 32); DW1 = 0x04002003 | TID<<21 (802.3 format, header length 0, bit 20 = 0: no LLC/SNAP added)
- DW2 0x28; DW3 = 0xc0000820 | SN<<16 (one attempt) or 0xc000f820 (unlimited); DW4 1; DW5 0; **DW6 = 0x0e | n<<4** (n MSDUs; bit 1 "AMSDU_CAP_UTXB" is essential:
  without it MDP_TDP + MACTX hang); DW7 0x1fff0000
- DW8/9: MSDU ids 0xff01, 0xff02, .. (16 bits each); DW10 buf0, DW11 len0 | len1<<16, DW12 buf1, DW13 buf2, DW14 len2 | len3<<16, DW15 buf3.
  **Bit 15 set in EVERY length** (last buffer of its MSDU). Host memory: bit 14 = 0.
- ALLOCATE_2 = 0x80000000 | (MPDU without FCS + 4). UWTBL DW8 [11:0] = 0x9ec was set in all runs (need not proved).
- The PLE's own packing engine (0x820c1000) is on, but does not act on frames queued through the CPU port (its counters stay 0). Not needed: we write the packed page.
- 5..8 buffers: second TXP group from DW16, 24 words allocated, DW7 bit 30: 80 symbols, 8 buffers, 10 KB MPDUs went out at the right length (contents not decoded).
  Useless above 16 383 B: the planned length wraps at 14 bits (PSDU 80 858 instead of 391 998).

## Payload to air [measured: MCS3, all code words decoded, 100 % of the bytes as predicted, all FCS good; MCS13: -17..-19.7 dB error against the prediction in 40 symbols]
One MPDU, pieces p1..pn of 802.3 buffer bytes, each a multiple of 4, each <= 4092:

    delimiter 4 B | header 26 B | piece 1 | piece 2 | .. | piece n | FCS 4 B
    header = 88 0a 00 00 | 00 11 22 0f 02 f3 | 00 x 12 | SN<<4 (LE16) | 80+TID 00

- **Every buffer byte goes out in order, in place, except bytes 12-13 of each buffer: the MAC writes the big-endian (piece length - 14) there.** Bytes 0..11 (DA, SA) are free (tested random).
- Header: address 1 from the station table, addresses 2, 3 zero (own-address registers not set by our firmware), byte 1 = FromDS + Retry, QoS bit 7 = A-MSDU.
  Captured in retry mode with TID 0 only; TID in the QoS byte and Retry on fresh PPDUs are inferred.
- Delimiter: EOF 0, 14-bit length with FCS, as before. Fixed: 34 + 2n bytes an MPDU, i.e. 42 of 16 256 (0.26 %), against 34 of 3968 (0.86 %).
- A piece not a multiple of 4 gets zero padding, and the MPDU then loses as many bytes at its end: do not use.
- Subframe = 128 f bytes, f <= 127; pieces sum to 128 f - 34. f = 127: 16 222 = 4052 + 4052 + 4052 + 4066 decoded. Last MPDU smaller, so the PSDU is (39200 NS - 16)/8.

## Cheaper pass: nothing found (r3, s1, s2, s3.log, lwscan.json; 80 symbols, ODTR short, 1 us resolution)
118 settings: LWTBL DW7 BA_WIN_SIZE 0..f (4 not measured: lost connection), DW31 NEGOTIATED_WINSIZE 1..7, MPDU_SIZE 0..3, CASCAD, ALL_ACK, and single bits:
DW2: 0,12,13,15,21,22,23,26,27,28,29; DW3: 4,5,6,7,24,25,27,28,29,31; DW4: 26,31; DW5: 0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,26,27,28,29; DW6: 0,1,2,3,4,5,6,12,13,14,15; DW8: 0,5,10,15,20,31; AGG 38: 0,1,13,7; AGG 44: 0,6,7,16,26,27; AGG 30: 0,1; AGG 68: 0,1; AGG 3c: 0,1; AGG 50: 0,1; AGG 64: 15; AGG 14: 3; PLE 60: 2,3,4,6; PLE 90: 6,7; PLE e8: 0; PLE b0: 20; DW9: 14.
All 227-228 us except: BA_WIN_SIZE = f (no aggregation, single frames), DW2 bit 28 (PPDU cut to 63 698 B), AGG 0x44 bit 6 ALWAYS_RLS_QUE (267 us, worse).
The A-MSDU case itself was not scanned, only the old 99-frame PPDU. LWTBL DW10-27 and DW34-39 (rates, counters) were left out on purpose.
Every bit not listed above (rest of AGG, TMAC, PLE, LWTBL) is NOT covered at 1 us; lwscan.py groups `bits agg aggall tmac ple`, ~9 s a bit.

## Next
1. Feeder `firmware/stream/txa.h`: per MPDU 4 slots, the page above, plan length from the host; set quotas and send warm-up frames at start. Expected 94.3 % endless.
   95.3 % needs the retry loop with the payload rewritten in TX_MEM.
2. Encoder: `layout()` in rx/model/eht_stream.py with the header above and the 2 length bytes a piece. No free-address trick needed: DA/SA are ordinary free bytes.
3. MPDU count falls with rate: a lower MCS shortens the pause in proportion (about 1.6 us per 16 KB).

## Files
amrun.py (NS:PIECES[@F]:retry|queue[:tout]; QN, QT, CAP=1), amcap.py + amdec.py + dec.sh (capture, decode), amlib.py, lwscan.py, lk.sh (lock, reload, TX closed at the end). e*.py/log: the search.
Slip: two captures were first saved in the repo's tools directory and got staged by someone; files moved out by me, the coordinator was told; they are no longer in the index.
