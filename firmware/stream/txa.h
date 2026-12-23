/* SPDX-License-Identifier: MIT */
/*
 * The frame stream: keeps one station's queue in the MAC filled, so that long A-MPDUs follow each
 * other without end. The frames lie in the host's transmit memory (driver TX_MEM), one in each
 * 4 KiB slot; the MAC fetches them over PCIe itself. This only gives each its PLE page (a 32-byte
 * TXD and a MAC TXP pointing at the slot) and queues it: ~100 000 frames a second at EHT-320 MCS13.
 *
 * Sequence numbers run LEAD, LEAD + 1 .. LEAD + PER - 1 in every PPDU. The MAC sends only frames
 * whose number is within its block-ack window, which starts at 0 and which nothing moves (no
 * block-ack ever comes): numbers that run on stop it after ~768 frames, numbers that come round
 * again below ~768 do not [measured]. LEAD should be 1 or more: with number 0 in it, a PPDU of 470
 * frames costs the MAC 0.75 ms more [measured].
 *
 * Every other PPDU's frames carry another TID (0, then QUEUE's): the MAC does not aggregate across
 * TIDs, so a PPDU always starts at its first frame. Without it, one PPDU cut short (the MAC falls
 * back to 20 MHz when it takes the other channels for busy) shifts all that follow [measured].
 *
 * With TXA_QUEUE_AMSDU in QUEUE a frame is an A-MSDU MPDU of four 802.3 buffers in four slots one
 * after the other, up to 16 222 bytes in all (LENS counts them; txa_piece() bytes in each of the
 * first three, the rest in the last): four times fewer MPDUs, and the MAC's pause between PPDUs goes
 * by their number, ~2 us each. The PSE's quotas must be raised and filled first, or the MAC hangs
 * (the host's: 0x820c8110, 8124, 8134 = 0x1fff0090, then a few ordinary A-MPDUs) [measured].
 *
 * A step does one frame at most: it takes the page asked for in the step before, fills it, queues
 * it, and asks for the next. It runs only while the guard's transmit refusals are lifted, and
 * queues FRAMES frames at most. Opening and closing the transmitter (ARB_SCR) is the host's.
 */
#ifndef STREAM_TXA_H
#define STREAM_TXA_H

#include "hw/mt7996/mcu_periph.h"
#include "hw/mt7996/probe_page.h"
#include "txs.h"			/* txs_rd, txs_wr, txs_lifted */

#define TXA_PLE			0x820c0000u
#define TXA_EN_QUEUE_0		(TXA_PLE + 0x320u)	/* [31] go, [30:24] queue, [11:0] station */
#define TXA_EN_QUEUE_1		(TXA_PLE + 0x324u)	/* first [27:16] and last FID */
#define TXA_ALLOCATE_0		(TXA_PLE + 0x350u)	/* [31] go, [27:24] TID (as the TXD's, or no aggregation), 16 words (one page) */
#define TXA_ALLOCATE_1		(TXA_PLE + 0x354u)	/* the FID; [31] busy */
#define TXA_ALLOCATE_2		(TXA_PLE + 0x358u)	/* [31] aggregate, the MAC's bytes */
#define TXA_FREE		(TXA_PLE + 0x3a0u)	/* [11:0] free pages */
#define TXA_LOOK		3600u	/* 720 MHz cycles between two looks at a full queue */
#define TXA_AMSDU_MAX		16222u	/* with its headers and FCS 16 256 bytes, 127 delimiter units of 128 */
#define TXA_CHUNKS		64u	/* of 1024 slots: the driver's TX_MEM */
#define TXA_PAGE(fid)		(0xa0000000u | (fid) << 15)

struct txa {
	uint32_t on, poll, frames, slots, per, len, len_last, lead, lead_len, wcid, queue, keep;
	uint32_t n, slot, idx, asked, low, full, pace, last, tid, odd;
	uint32_t dma[TXA_CHUNKS];
	uint32_t amsdu;		/* slots a frame: 4, or 0 for one plain frame a slot */
};

/* The bytes of each of an A-MSDU's first three buffers, a multiple of 4. */
static inline uint32_t txa_piece(uint32_t len)
{
	return len >> 4 << 2;
}

static inline uint32_t txa_slot(const struct txa *a, uint32_t slot)
{
	return a->dma[slot >> 10] + ((slot & 1023u) << 12);
}

static inline void txa_init(struct txa *a)
{
	a->on = a->poll = 0;
	txs_wr(MT7996_PROBE_TXA_CTL, 0);
}

static void __attribute__((noinline, unused)) txa_start(struct txa *a)
{
	uint32_t v, k;

	a->frames = txs_rd(MT7996_PROBE_TXA_FRAMES);
	a->slots = txs_rd(MT7996_PROBE_TXA_SLOTS);
	a->per = txs_rd(MT7996_PROBE_TXA_PER);
	v = txs_rd(MT7996_PROBE_TXA_LENS);
	a->len = v & 0xffffu;
	a->len_last = v >> 16;
	v = txs_rd(MT7996_PROBE_TXA_LEAD);
	a->lead = v & 0xffffu;
	a->lead_len = v >> 16;
	v = txs_rd(MT7996_PROBE_TXA_QUEUE);
	a->wcid = v & 0xfffu;
	a->queue = v >> 16 & 0x7fu;
	a->tid = v >> 24 & 7u;
	a->amsdu = v & MT7996_PROBE_TXA_QUEUE_AMSDU ? 4u : 0u;
	a->keep = txs_rd(MT7996_PROBE_TXA_KEEP);
	if (!txs_lifted() || !a->per || a->per > 512u || !a->slots || a->slots > TXA_CHUNKS << 10 ||
	    a->slots % (a->amsdu ? 4u * a->per : a->per) || a->lead > 128u ||
	    (a->amsdu && a->lead) || a->len < 32u || a->len_last < 32u ||
	    a->len > (a->amsdu ? TXA_AMSDU_MAX : 4060u) ||
	    a->len_last > (a->amsdu ? TXA_AMSDU_MAX : 4060u) ||
	    (a->amsdu && (a->len < 256u || a->len_last < 256u)) ||
	    (a->lead && (a->lead_len < 32u || a->lead_len > 4060u))) {
		txs_wr(MT7996_PROBE_TXA_CTL, 0);
		txs_wr(MT7996_PROBE_TXA_STATE, MT7996_PROBE_TXA_ST_REFUSED);
		return;
	}
	for (k = 0; k << 10 < a->slots; k++)
		a->dma[k] = txs_rd(a->slots > 4096u ? MT7996_PROBE_TXA_TABLE(k) : MT7996_PROBE_TXA_DMA(k));
	a->n = a->slot = a->idx = a->asked = a->low = a->full = 0;
	a->odd = a->lead != 0u;	/* the first PPDU apart from the lead-in */
	a->pace = txs_rd(MT7996_PROBE_TXA_PACE);
	a->last = rdcycle() - a->pace;
	txs_wr(MT7996_PROBE_TXA_QUEUED, 0);
	txs_wr(MT7996_PROBE_TXA_LOW, 0);
	a->on = 1;
	txs_wr(MT7996_PROBE_TXA_STATE, MT7996_PROBE_TXA_ST_RUNNING);
}

static inline void txa_end(struct txa *a, uint32_t state)
{
	a->on = 0;
	txs_wr(MT7996_PROBE_TXA_CTL, 0);
	txs_wr(MT7996_PROBE_TXA_STATE, state);
}

static void __attribute__((noinline, unused)) txa_run(struct txa *a)
{
	uint32_t fid, page, len, sn, at, v, q;

	if (!(++a->poll & 255u)) {
		if (txs_rd(MT7996_PROBE_TXA_CTL) != MT7996_PROBE_TXA_RUN_MAGIC || !txs_lifted()) {
			if (!a->asked) {	/* a page asked for is used first, or it is lost */
				txa_end(a, MT7996_PROBE_TXA_ST_OFF);
				return;
			}
		}
		a->frames = txs_rd(MT7996_PROBE_TXA_FRAMES);
		a->pace = txs_rd(MT7996_PROBE_TXA_PACE);
	}
	if (a->n < a->lead)
		len = a->lead_len;
	else
		len = a->idx + 1u == a->per ? a->len_last : a->len;
	if (!a->asked) {
		if ((int32_t)(rdcycle() - a->last) < (int32_t)a->pace)
			return;
		if (a->n >= a->frames) {
			txa_end(a, MT7996_PROBE_TXA_ST_DONE);
			return;
		}
		v = txs_rd(TXA_FREE) & 0xfffu;
		if (v <= a->keep) {
			a->full = 1;
			a->last = rdcycle() + TXA_LOOK - a->pace;	/* looked at again in 5 us: the MAC needs the PLE too */
			return;
		}
		if (a->full && v > a->low)
			txs_wr(MT7996_PROBE_TXA_LOW, a->low = v);
		txs_wr(TXA_ALLOCATE_2, 0x80000000u | (len + (a->amsdu ? 30u : 4u)));
		txs_wr(TXA_ALLOCATE_0, 0xa0000010u | (a->odd ? a->tid << 24 : 0u));
		txs_wr(TXA_ALLOCATE_1, 0x80000000u);
		a->asked = 1;
		return;
	}
	fid = txs_rd(TXA_ALLOCATE_1);
	if (fid >> 31)
		return;
	fid &= 0x1fffu;
	if (fid == 0x1fffu) {
		txa_end(a, MT7996_PROBE_TXA_ST_NO_PAGE);
		return;
	}
	if (txs_rd(TXA_EN_QUEUE_0) >> 31)	/* the frame before is still being queued */
		return;
	if (a->n < a->lead) {
		at = a->dma[0];
		sn = a->n;
	} else {
		at = txa_slot(a, a->slot);
		sn = (a->amsdu ? 1u : a->lead) + a->idx;
	}
	page = TXA_PAGE(fid);
	txs_wr(page + 0x00u, a->queue << 25 | (len + 32u));
	txs_wr(page + 0x08u, 0x28u);
	txs_wr(page + 0x10u, 1u);
	txs_wr(page + 0x14u, 0u);
	txs_wr(page + 0x1cu, 0x1fff0000u);
	txs_wr(page + 0x20u, a->amsdu ? 0xff02ff01u : 0xff01u);
	txs_wr(page + 0x28u, at);
	v = a->odd ? a->tid << 21 : 0u;
	if (a->amsdu) {			/* four buffers, each the last of its MSDU */
		q = txa_piece(len);
		txs_wr(page + 0x04u, 0x04002000u | a->wcid | v);	/* 802.3 */
		txs_wr(page + 0x0cu, 0xc0000820u | sn << 16);
		txs_wr(page + 0x18u, 0x4eu);	/* [9:4] MSDUs, bit 1: or MACTX hangs */
		txs_wr(page + 0x24u, 0xff04ff03u);
		txs_wr(page + 0x2cu, 0x80008000u | q << 16 | q);
		txs_wr(page + 0x30u, txa_slot(a, a->slot + 1u));
		txs_wr(page + 0x34u, txa_slot(a, a->slot + 2u));
		txs_wr(page + 0x38u, 0x80008000u | (len - 3u * q) << 16 | q);
		txs_wr(page + 0x3cu, txa_slot(a, a->slot + 3u));
	} else {
		txs_wr(page + 0x04u, 0x040da000u | a->wcid | v);
		txs_wr(page + 0x0cu, 0xc0000800u | sn << 16);	/* our number, one attempt */
		txs_wr(page + 0x18u, 0x1cu);
		txs_wr(page + 0x24u, 0u);
		txs_wr(page + 0x2cu, 0x8000u | len);	/* the only buffer, in the host's memory */
	}
	txs_fence();
	txs_wr(TXA_EN_QUEUE_1, fid << 16 | fid);
	txs_wr(TXA_EN_QUEUE_0, 0x8001a000u | a->queue << 24 | a->wcid);
	a->asked = 0;
	a->last = rdcycle();
	if (a->n >= a->lead) {
		if (++a->idx == a->per) {
			a->idx = 0;
			a->odd ^= 1u;
		}
		a->slot += a->amsdu ? a->amsdu : 1u;
		if (a->slot >= a->slots)
			a->slot = 0;
	}
	txs_wr(MT7996_PROBE_TXA_QUEUED, ++a->n);
}

static inline void txa_step(struct txa *a)
{
	if (a->on) {
		txa_run(a);
		return;
	}
	if (++a->poll & 255u)
		return;
	if (txs_rd(MT7996_PROBE_TXA_CTL) == MT7996_PROBE_TXA_RUN_MAGIC)
		txa_start(a);
}

#endif /* STREAM_TXA_H */
