/* SPDX-License-Identifier: MIT */
/*
 * The transmit sample player: complex baseband samples from a ring the host fills, played into a
 * chain's TX LO-leakage words at a steady rate.
 *
 * A chain's TX LO-leakage words (hw/mt7996/probe_page.h MT7996_PROBE_TXP_*, phy.h
 * MT7996_PHY_TXLO_I/Q) add a signed 8-bit value to the I and to the Q of the transmit baseband,
 * one byte of one word for each TX gain step: a DC offset the vendor calibration uses to null the
 * carrier. Played at audio rates they are an 8-bit I/Q DAC whose output is upconverted by the
 * chain's own mixer: a carrier at the LO for a constant (CW), and any modulation the host puts
 * into the samples (SSB, AM, FM, data). [measured: tools/txbench, a carrier 46 dB above the
 * receiver's floor on a neighbouring chain at full scale; I and Q 90 degrees apart and linear]
 *
 * The player runs inside the control slice (ctl.h ctl_step), which a stream's producer calls
 * millions of times a second and our WM's idle loop calls when no stream runs, so it costs the
 * producer's own loop nothing. Between samples it is one cycle-counter read; at a sample it reads
 * the host's write index and one ring half-word and writes the two words.
 *
 * Samples are 16-bit: I in the low byte, Q in the high byte, each signed. Between two samples the
 * player steps linearly through 2^SUBSHIFT sub-steps (interpolation, so the images at multiples
 * of the sample rate fall off as sinc^2 rather than sinc).
 *
 * The words it writes are refused unless they are TX LO-leakage words of a chain
 * (txp_addr_ok), and the player runs only while the guard's transmit refusals are lifted (the
 * TX unlock or the full one): it can put nothing anywhere else. When the host falls behind
 * (the ring runs dry) or stops it, it writes the host's ZERO pair (the calibrated carrier null),
 * so a stalled host leaves the chain keyed but quiet; keying and unkeying the chain is the
 * host's (kernel/w1700k_sdr/webtx.h).
 */
#ifndef STREAM_TXP_H
#define STREAM_TXP_H

#include "hw/mt7996/mcu_periph.h"
#include "hw/mt7996/probe_page.h"

/* What the player reaches, through these so tests/txp_check.c can run it against a model. */
#ifndef txp_rd
#define txp_rd(a) R32(a)
#define txp_rd16(a) R16(a)
#define txp_wr(a, v) (R32(a) = (v))
#define txp_now() rdcycle()
#endif

struct txp {
	uint32_t on, poll, period, step, next, rd, ai, aq;
	uint32_t subshift, sub, starved, words, loop;
	int32_t ti, tq;			/* the sample being stepped to */
	int32_t i0, q0, di, dq;		/* the step's start and increment, << 16 */
};

/* A chain's TX LO-leakage word: 0x83000000 | band << 20 | chain << 16 | 0x7660..0x769c. */
static inline int txp_addr_ok(uint32_t a)
{
	uint32_t off = a & 0xffffu;

	return (a >> 24) == 0x83u && ((a >> 20) & 0xfu) <= 2u && ((a >> 16) & 0xfu) <= 3u &&
	       off >= 0x7660u && off <= 0x769cu && !(off & 3u);
}

/* The guard's transmit refusals are lifted (ctl.h ctl_lifted): the TX unlock or the full one. */
static inline int txp_lifted(void)
{
	uint32_t u = txp_rd(MT7996_PROBE_OWN_WM_UNLOCK);

	return u == MT7996_PROBE_OWN_WM_UNLOCK_MAGIC || u == MT7996_PROBE_OWN_WM_UNLOCK_TX_MAGIC;
}

/* The same value into every byte of WORDS consecutive words from each address: the byte that
 * counts is the one of the TX gain step the chain is at, which the hardware picks. */
static inline void txp_put(const struct txp *t, int32_t i, int32_t q)
{
	uint32_t vi = (uint32_t)(uint8_t)(int8_t)i * 0x01010101u, vq = (uint32_t)(uint8_t)(int8_t)q * 0x01010101u;
	uint32_t k;

	for (k = 0; k < t->words; k++) {
		txp_wr(t->ai + 4u * k, vi);
		txp_wr(t->aq + 4u * k, vq);
	}
}

static inline void txp_put_zero(const struct txp *t)
{
	uint32_t z = txp_rd(MT7996_PROBE_TXP_ZERO);

	txp_put(t, (int8_t)(z & 0xffu), (int8_t)((z >> 8) & 0xffu));
}

static inline void txp_init(struct txp *t)
{
	t->on = t->poll = t->period = t->step = t->next = t->rd = t->ai = t->aq = 0;
	t->subshift = t->sub = t->starved = t->words = t->loop = 0;
	t->ti = t->tq = t->i0 = t->q0 = t->di = t->dq = 0;
}

static inline void txp_stop(struct txp *t, uint32_t state)
{
	txp_put_zero(t);
	t->on = 0;
	txp_wr(MT7996_PROBE_TXP_STATE, state);
}

/* A new sample is due: take it from the ring, or the null when there is none. */
static inline void txp_next(struct txp *t)
{
	uint32_t wr = txp_rd(MT7996_PROBE_TXP_WR), h;
	int32_t i, q;

	if (t->loop) {		/* a test signal: the ring's first `loop` samples, round and round */
		h = txp_rd16(MT7996_PROBE_TXP_RING + 2u * (t->rd % t->loop));
		t->rd++;
		txp_wr(MT7996_PROBE_TXP_RD, t->rd);
	} else if (wr == t->rd) {
		if (!t->starved) {
			t->starved = 1;
			txp_wr(MT7996_PROBE_TXP_UNDERRUNS, txp_rd(MT7996_PROBE_TXP_UNDERRUNS) + 1u);
			txp_wr(MT7996_PROBE_TXP_STATE, MT7996_PROBE_TXP_ST_STARVED);
		}
		h = txp_rd(MT7996_PROBE_TXP_ZERO);
	} else {
		if (t->starved) {
			t->starved = 0;
			txp_wr(MT7996_PROBE_TXP_STATE, MT7996_PROBE_TXP_ST_RUNNING);
		}
		h = txp_rd16(MT7996_PROBE_TXP_RING + 2u * (t->rd % MT7996_PROBE_TXP_RING_SAMPLES));
		t->rd++;
		txp_wr(MT7996_PROBE_TXP_RD, t->rd);
	}
	i = (int8_t)(h & 0xffu);
	q = (int8_t)((h >> 8) & 0xffu);
	/* from the sample before to this one, in 2^subshift steps */
	t->i0 = t->ti * 65536;
	t->q0 = t->tq * 65536;
	t->di = (i - t->ti) * (65536 >> t->subshift);
	t->dq = (q - t->tq) * (65536 >> t->subshift);
	t->ti = i;
	t->tq = q;
	t->sub = 0;
}

static inline void txp_start(struct txp *t)
{
	uint32_t period = txp_rd(MT7996_PROBE_TXP_PERIOD), shift = txp_rd(MT7996_PROBE_TXP_SUBSHIFT);

	t->ai = txp_rd(MT7996_PROBE_TXP_ADDR_I);
	t->aq = txp_rd(MT7996_PROBE_TXP_ADDR_Q);
	t->words = txp_rd(MT7996_PROBE_TXP_WORDS);
	t->loop = txp_rd(MT7996_PROBE_TXP_LOOP);
	if (t->words < 1u || t->words > 8u || t->loop > MT7996_PROBE_TXP_RING_SAMPLES || !txp_addr_ok(t->ai) || !txp_addr_ok(t->aq) ||
	    !txp_addr_ok(t->ai + 4u * (t->words - 1u)) || !txp_addr_ok(t->aq + 4u * (t->words - 1u)) || shift > 4u ||
	    period < (MT7996_PROBE_TXP_MIN_PERIOD << shift) || !txp_lifted()) {
		txp_wr(MT7996_PROBE_TXP_CTL, 0);
		txp_wr(MT7996_PROBE_TXP_STATE, MT7996_PROBE_TXP_ST_REFUSED);
		return;
	}
	t->period = period;
	t->subshift = shift;
	t->step = period >> shift;
	t->rd = txp_rd(MT7996_PROBE_TXP_RD);
	t->starved = 0;
	t->ti = t->tq = 0;
	t->i0 = t->q0 = t->di = t->dq = 0;
	t->sub = 1u << shift;		/* the first step takes a sample */
	t->on = 1;
	txp_wr(MT7996_PROBE_TXP_STATE, MT7996_PROBE_TXP_ST_RUNNING);
	t->next = txp_now();
}

static inline void txp_step(struct txp *t)
{
	uint32_t now;

	if (!t->on) {
		if (++t->poll & 255u)
			return;
		if (txp_rd(MT7996_PROBE_TXP_CTL) == MT7996_PROBE_TXP_RUN_MAGIC)
			txp_start(t);
		return;
	}
	now = txp_now();
	if ((int32_t)(now - t->next) < 0)
		return;
	if (txp_rd(MT7996_PROBE_TXP_CTL) != MT7996_PROBE_TXP_RUN_MAGIC) {
		txp_stop(t, MT7996_PROBE_TXP_ST_OFF);
		return;
	}
	if (t->sub >= (1u << t->subshift))
		txp_next(t);
	t->sub++;
	txp_put(t, (t->i0 + t->di * (int32_t)t->sub + 0x8000) >> 16,
		(t->q0 + t->dq * (int32_t)t->sub + 0x8000) >> 16);
	t->next += t->step;
	if ((int32_t)(now - t->next) > (int32_t)t->period * 4) {	/* held up: count it and go on from now */
		txp_wr(MT7996_PROBE_TXP_LATE, txp_rd(MT7996_PROBE_TXP_LATE) + 1u);
		t->next = now + t->step;
	}
}

#endif
