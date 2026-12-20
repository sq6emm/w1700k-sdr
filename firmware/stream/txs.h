/* SPDX-License-Identifier: MIT */
/*
 * The transmit stream: the host's bytes straight into a DSP core's DTCM, for a player there
 * (firmware/dsp/occ.c OCC_BENCH_STREAM) that writes them into a chain's TX LO-leakage words at up
 * to ~8 MS/s, far beyond what the WM's own player (txp.h) can be fed through the mailbox.
 *
 * The path: the host's WM command ring (WFDMA0 TX 17), which after the download carries nothing,
 * lands in MCU_DMA0 RX ring 1 [measured: 18 download commands, RX1's index at 18 mod 4]. Started,
 * this takes RX1 over: up to 16 descriptors of its own (in the probe page) whose buffers are the
 * slots of a ring in the DSP core's memory, SLOTS of them at DST and SLOTS2 at DST2 (the web
 * server: 10 in the DTCM, 6 in the ITCM), so the packets land there with no copy [measured: 4 KiB
 * packets into DSP0's DTCM and ITCM]. It counts the slots that land (FILLED, also written into the
 * DTCM for the player), and hands a slot back to the DMA once the player says it has played it
 * (its count at PLAYED_AT). A slot not handed back is the flow control: the DMA stops, and the
 * host's driver, which queues a packet only while RX1 has a free descriptor for it (one queued
 * at a full RX1 stalls all of MCU_DMA0, the receiver's TX0 included [measured]), waits.
 *
 * Moving the ring: none of it left to the DMA, the new base and count, the ring's pointer reset,
 * then the slots given. Moved while the DMA may still take descriptors, it puts packets into the
 * buffers of descriptors it fetched ahead [measured].
 *
 * It starts only while the guard's transmit refusals are lifted, and only into the DTCM of a DSP
 * core that is enabled and out of reset (touching a core's memory while it is held in reset hangs
 * the bus). [ours] Host model: tests/txs_check.c.
 */
#ifndef STREAM_TXS_H
#define STREAM_TXS_H

#include "hw/mt7996/mcu_dma.h"
#include "hw/mt7996/mcu_periph.h"
#include "hw/mt7996/probe_page.h"

#ifndef txs_rd
#define txs_rd(a) R32(a)
#define txs_wr(a, v) (R32(a) = (v))
#define txs_fence() asm volatile("fence rw, rw" ::: "memory")
#endif

#define TXS_RX1_BASE	MT7996_MCU_DMA_RX_BASE(MT7996_MCU_DMA0_BASE, 1)
#define TXS_RX1_CNT	MT7996_MCU_DMA_RX_CNT(MT7996_MCU_DMA0_BASE, 1)
#define TXS_RX1_CIDX	MT7996_MCU_DMA_RX_CIDX(MT7996_MCU_DMA0_BASE, 1)
#define TXS_RX1_DIDX	MT7996_MCU_DMA_RX_DIDX(MT7996_MCU_DMA0_BASE, 1)
#define TXS_GLO		MT7996_MCU_DMA_GLO_CFG(MT7996_MCU_DMA0_BASE)
#define TXS_RST_DRX	MT7996_MCU_DMA_RST_DRX_PTR(MT7996_MCU_DMA0_BASE)
#define TXS_DSP_ENABLE	0x81020010u	/* hw/mt7996/dsp.h: bit b, core b enabled */
#define TXS_DSP_RESET	0x81020014u	/* bit b, core b held in reset */
#define TXS_CTRL(bytes)	(MT7996_MCU_TXD_LS0 | (uint32_t)(bytes) << 16)	/* an empty RX descriptor */

struct txs {
	uint32_t on, poll, slots, bytes, dst, filled, handed, fidx, hidx, short_, played_at, filled_at;
	uint32_t n1, dst2;		/* slots at dst; the rest at dst2 */
};

static inline void txs_init(struct txs *s)
{
	s->on = s->poll = 0;
}

/* addr .. addr + len inside the DTCM, or with itcm the ITCM, of a DSP core that runs (MCU view,
 * hw/mt7996/dsp.h: core b's ITCM at 0x86000000 + b << 22, its DTCM 2 MiB above). */
static inline int txs_tcm_ok(uint32_t addr, uint32_t len, int itcm)
{
	uint32_t b = (addr - 0x86000000u) >> 22, base = 0x86000000u + (b << 22);

	if (addr < 0x86000000u || b > 2u || addr + len < addr)
		return 0;
	if (!(addr >= base + 0x200000u && addr + len <= base + 0x210000u) &&
	    !(itcm && addr + len <= base + 0x10000u))
		return 0;
	return (txs_rd(TXS_DSP_ENABLE) >> b & 1u) && !(txs_rd(TXS_DSP_RESET) >> b & 1u);
}

static inline int txs_dtcm_ok(uint32_t addr, uint32_t len)
{
	return txs_tcm_ok(addr, len, 0);
}

static inline int txs_lifted(void)
{
	uint32_t u = txs_rd(MT7996_PROBE_OWN_WM_UNLOCK);

	return u == MT7996_PROBE_OWN_WM_UNLOCK_TX_MAGIC || u == MT7996_PROBE_OWN_WM_UNLOCK_MAGIC;
}

static inline void txs_start(struct txs *s)
{
	uint32_t k, n, n2;

	s->n1 = txs_rd(MT7996_PROBE_TXS_SLOTS);
	n2 = txs_rd(MT7996_PROBE_TXS_SLOTS2);
	s->slots = s->n1 + n2;
	s->bytes = txs_rd(MT7996_PROBE_TXS_SLOT_BYTES);
	s->dst = txs_rd(MT7996_PROBE_TXS_DST);
	s->dst2 = txs_rd(MT7996_PROBE_TXS_DST2);
	s->played_at = txs_rd(MT7996_PROBE_TXS_PLAYED_AT);
	s->filled_at = txs_rd(MT7996_PROBE_TXS_FILLED_AT);
	if (s->n1 > MT7996_PROBE_TXS_SLOTS_MAX || n2 > MT7996_PROBE_TXS_SLOTS_MAX || s->slots < 2u ||
	    s->slots > MT7996_PROBE_TXS_SLOTS_MAX || s->bytes < 16u || s->bytes > 16368u ||
	    s->bytes % 16u || !txs_lifted() || !txs_tcm_ok(s->dst, s->n1 * s->bytes, 1) ||
	    (n2 && !txs_tcm_ok(s->dst2, n2 * s->bytes, 1)) ||
	    !txs_dtcm_ok(s->played_at & ~3u, 4) || !txs_dtcm_ok(s->filled_at & ~3u, 4)) {
		txs_wr(MT7996_PROBE_TXS_CTL, 0);
		txs_wr(MT7996_PROBE_TXS_STATE, MT7996_PROBE_TXS_ST_REFUSED);
		return;
	}
	s->played_at &= ~3u;
	s->filled_at &= ~3u;
	for (k = 0; k < s->slots; k++) {
		uint32_t d = MT7996_PROBE_TXS_DESC + 16u * k;

		txs_wr(d + MT7996_MCU_TXD_W0_BUF0, k < s->n1 ? s->dst + k * s->bytes : s->dst2 + (k - s->n1) * s->bytes);
		txs_wr(d + MT7996_MCU_TXD_W2_BUF1, 0);
		txs_wr(d + MT7996_MCU_TXD_W3_INFO, 0);
		txs_wr(d + MT7996_MCU_TXD_W1_CTRL, TXS_CTRL(s->bytes));
	}
	s->filled = s->handed = s->fidx = s->hidx = s->short_ = 0;
	txs_wr(s->filled_at, 0);
	txs_wr(s->played_at, 0);
	txs_wr(MT7996_PROBE_TXS_FILLED, 0);
	txs_wr(MT7996_PROBE_TXS_SHORT, 0);
	txs_fence();
	/* The ring moved with nothing in it the DMA may take (CIDX = DIDX), then its pointer reset.
	 * Not by pausing the RX DMA (GLO_CFG RX_DMA_EN): that stalls TX0, the receiver's stream, for
	 * good [measured]. */
	txs_wr(TXS_RX1_CIDX, txs_rd(TXS_RX1_DIDX));
	for (n = 0; n < 1000u && (txs_rd(TXS_GLO) & MT7996_MCU_DMA_GLO_RX_DMA_BUSY); n++)
		;
	txs_wr(TXS_RX1_BASE, MT7996_PROBE_TXS_DESC);
	txs_wr(TXS_RX1_CNT, s->slots);
	txs_wr(TXS_RST_DRX, 1u << 1);
	txs_wr(TXS_RX1_CIDX, 0);
	txs_wr(MT7996_PROBE_TXS_DIDX0, txs_rd(TXS_RX1_DIDX));	/* 0 when the reset took */
	txs_wr(TXS_RX1_CIDX, s->slots - 1u);	/* all but one slot the DMA's */
	s->on = 1;
	txs_wr(MT7996_PROBE_TXS_STATE, MT7996_PROBE_TXS_ST_RUNNING);
}

/* Stopped: no slot is given to the DMA any more (the host's pushes then wait). */
static inline void txs_stop(struct txs *s)
{
	txs_wr(TXS_RX1_CIDX, txs_rd(TXS_RX1_DIDX));
	s->on = 0;
	txs_wr(MT7996_PROBE_TXS_STATE, MT7996_PROBE_TXS_ST_OFF);
}

static inline void txs_step(struct txs *s)
{
	uint32_t d, ctrl, played;

	if (!s->on) {
		if (++s->poll & 255u)
			return;
		if (txs_rd(MT7996_PROBE_TXS_CTL) == MT7996_PROBE_TXS_RUN_MAGIC)
			txs_start(s);
		return;
	}
	if (!(++s->poll & 63u) && txs_rd(MT7996_PROBE_TXS_CTL) != MT7996_PROBE_TXS_RUN_MAGIC) {
		txs_stop(s);
		return;
	}

	/* the slots that landed, in order */
	for (;;) {
		d = MT7996_PROBE_TXS_DESC + 16u * s->fidx;
		ctrl = txs_rd(d + MT7996_MCU_TXD_W1_CTRL);
		if (!(ctrl & MT7996_MCU_TXD_DDONE) || s->filled - s->handed >= s->slots - 1u)
			break;
		if (((ctrl & MT7996_MCU_TXD_SDL0) >> 16) != s->bytes)
			txs_wr(MT7996_PROBE_TXS_SHORT, ++s->short_);
		s->filled++;
		if (++s->fidx == s->slots)
			s->fidx = 0;
		txs_wr(s->filled_at, s->filled);
		txs_wr(MT7996_PROBE_TXS_FILLED, s->filled);
	}
	/* the slots played: emptied and handed back */
	played = txs_rd(s->played_at);
	while ((int32_t)(played - s->handed) > 0 && s->handed != s->filled) {
		txs_wr(MT7996_PROBE_TXS_DESC + 16u * s->hidx + MT7996_MCU_TXD_W1_CTRL, TXS_CTRL(s->bytes));
		txs_fence();
		txs_wr(TXS_RX1_CIDX, s->hidx);
		s->handed++;
		if (++s->hidx == s->slots)
			s->hidx = 0;
	}
}

#endif /* STREAM_TXS_H */
