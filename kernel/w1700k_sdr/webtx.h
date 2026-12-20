// SPDX-License-Identifier: GPL-2.0-only
/*
 * The transmitter of w1700k-web: what keys a chain, and the modulators that turn the page's
 * microphone (or its I/Q) into the samples the firmware's player plays.
 *
 * The chain (firmware/stream/txp.h): our WM plays 8-bit complex samples into a chain's TX
 * LO-leakage words at TX_RATE; the chain's own mixer puts them on its LO. So the transmitted
 * signal is the band's LO plus the complex baseband here: a constant is a carrier on the LO, a
 * complex tone at f a carrier at LO + f. The receiver and the transmitter of a band share the
 * synthesizer, so what goes out is exactly where the page's spectrum says.
 *
 * The page sends audio at TX_AUDIO_RATE (16-bit mono) or I/Q at TX_RATE (16-bit pairs); a
 * modulator here makes complex baseband at TX_AUDIO_RATE (SSB, AM, FM), brings it up to
 * TX_RATE, or makes it at TX_RATE (CW, tones, I/Q), shifts it by the offset, scales it and
 * quantizes it.
 *
 * Nothing here touches the radio: webtx_recipe() lists the register writes that key a chain,
 * and web.c runs them through the control mailbox and restores what they changed.
 */
#ifndef W1700K_SDR_WEBTX_H
#define W1700K_SDR_WEBTX_H

#include <math.h>
#include <stdint.h>
#include <string.h>

#include "webdsp.h"

/* The player's mailbox (include/hw/mt7996/probe_page.h MT7996_PROBE_TXP_*). */
#define TXP_BASE 0x0090fe90U
#define TXP_CTL (TXP_BASE + 0x00)
#define TXP_RUN_MAGIC 0x4c505854U
#define TXP_PERIOD (TXP_BASE + 0x04)
#define TXP_ADDR_I (TXP_BASE + 0x08)
#define TXP_ADDR_Q (TXP_BASE + 0x0c)
#define TXP_WR (TXP_BASE + 0x10)
#define TXP_RD (TXP_BASE + 0x14)
#define TXP_UNDERRUNS (TXP_BASE + 0x18)
#define TXP_STATE (TXP_BASE + 0x1c)
#define TXP_ST_REFUSED 3U
#define TXP_ZERO (TXP_BASE + 0x20)
#define TXP_SUBSHIFT (TXP_BASE + 0x24)
#define TXP_LATE (TXP_BASE + 0x28)
#define TXP_WORDS (TXP_BASE + 0x2c)
#define TXP_WORDS_READ 12U
#define TXP_LOOP (TXP_BASE + 0x30)
#define TXP_RING 0x0090b900U
#define TXP_RING_SAMPLES 2944U
#define TXP_UNLOCK 0x0090f39cU		/* MT7996_PROBE_OWN_WM_UNLOCK */
#define TXP_UNLOCK_TX 0x4e555854U	/* 'TXUN': the guard's transmit refusals lifted, nothing else */

#define TX_RATE 48000U
#define TX_AUDIO_RATE 16000U
#define TX_UP (TX_RATE / TX_AUDIO_RATE)
#define TX_CORE_HZ 720000000U
/* The transmit stream (probe_page.h MT7996_PROBE_TXS_*, firmware/stream/txs.h) and DSP core 0's
 * player of it (firmware/dsp/occ_layout.h OCC_BENCH_STREAM). */
#define TXS_CTL 0x0090fed0U
#define TXS_RUN 0x54535854U		/* 'TXST' */
#define TXS_STATE 0x0090fed4U
#define TXS_DST 0x0090fed8U
#define TXS_SLOTS 0x0090fedcU
#define TXS_SLOT_BYTES 0x0090fee0U
#define TXS_FILLED 0x0090fee4U
#define TXS_PLAYED_AT 0x0090fee8U
#define TXS_FILLED_AT 0x0090feecU
#define TXS_DST2 0x0090fef8U
#define TXS_SLOTS2 0x0090fefcU
#define TXS_SLOT 4096U			/* a host packet (the WM ring's largest) a slot */
/* 16 slots, 64 KiB: 4 ms at 8 MS/s, over the 2.4 ms the host's packets now and then take
 * [measured], 10 in the DSP core's DTCM and 6 in its ITCM (occ_layout.h OCC_TXS_RING*) */
#define TXS_NSLOTS1 10U
#define TXS_NSLOTS2 6U
#define TXS_NSLOTS (TXS_NSLOTS1 + TXS_NSLOTS2)
#define DSP_HZ 640000000.0		/* the DSP cores' clock */
#define DSP_ENABLE 0x81020010U		/* hw/mt7996/dsp.h: bit b, core b enabled */
#define DSP_RESET 0x81020014U		/* bit b, core b held in reset */
#define DSP0 0x86200000U		/* core 0's DTCM, MCU view */
#define DSP0_ITCM 0x86000000U		/* and its ITCM */
#define DSP_OWN_DTCM 0x00200000U	/* the core's own address of its DTCM (its ITCM at 0) */
#define DSP_MAGIC 0x3143434fU		/* 'OCC1' at its offset 0 */
#define DSP_STATE 0x04U			/* 1 while it serves */
#define DSP_REQ 0x40U
#define DSP_FLAGS 0x44U
#define DSP_DONE 0x60U
#define DSP_B_ADDR 0x70U
#define DSP_B_ADDR2 0x74U
#define DSP_B_COUNT 0x78U
#define DSP_B_MODE 0x7cU
#define DSP_B_VALUE2 0x84U
#define DSP_B_STREAM 4U
#define DSP_B_STREAM_BANKED 5U		/* OCC_BENCH_STREAM_BANKED: a write and a half a sample */
#define DSP_TXS_SEL 0x14U		/* its 8 selector words */
#define DSP_TXS_BANK 0x34U		/* its banks' I word addresses */
#define TXS_BANKED_MAX 11.86e6		/* 54 cycles a sample: three 56 ns writes for two samples [measured] */
#define DSP_B_STREAM_PATTERN 7U		/* OCC_BENCH_STREAM_PATTERN: a write a sample, into BN +0xfc08 */
#define TXS_PATTERN_MAX 16.01e6		/* 40 cycles a sample: 0 late at 16 MS/s, late from 16.8 [measured] */
#define DSP_TXS_FILLED 0xa0U
#define DSP_TXS_PLAYED 0xa4U
#define DSP_TXS_STOP 0xa8U
#define DSP_TXS_UNDER 0xacU
#define DSP_TXS_SLOTS 0xb0U
#define DSP_TXS_SLOT_BYTES 0xb4U
#define DSP_TXS_ZERO 0xb8U
#define DSP_TXS_ADDR 0xc0U		/* the slots' own addresses, 16 words */
#define DSP_TXS_RING 0x5000U		/* in the DTCM */
#define DSP_TXS_RING2 0x8000U		/* in the ITCM */
#define OCC_ONOFF 0x0090b000U		/* the occupancy's on word: the stream needs it off (its ring is
					 * the occupancy's report and snapshot) */
#define TX_SUBSHIFT 2U			/* four linear steps a sample in the firmware */

/* ---- keying: the writes ---- */

/* One write: A-die register (adie) or MMIO word; only the bits of mask change. A delay is
 * kind 'd' with the microseconds in value. */
struct webtx_write {
	char kind;		/* 'a' A-die, 'm' MMIO, 'd' delay */
	uint32_t addr, mask, value;
};

static inline uint32_t webtx_areg(int die, int k, unsigned index)
{
	return (uint32_t)die << 16 | (uint32_t)k << 12 | index;
}

static inline uint32_t webtx_rfintf(int band, int chain, uint32_t off)
{
	return 0x83000000U + ((uint32_t)band << 20) + ((uint32_t)chain << 16) + 0x7000U + off;
}

static inline uint32_t webtx_bn(int band, uint32_t off)
{
	return 0x83000000U + ((uint32_t)band << 20) + 0x80000U + off;
}

static inline uint32_t webtx_wfcomm(int band, uint32_t off)
{
	return 0x83000000U + ((uint32_t)band << 20) + 0xa0000U + off;
}

static inline uint32_t webtx_chain(int band, int chain, uint32_t off)
{
	return 0x83000000U + ((uint32_t)band << 20) + ((uint32_t)chain << 16) + off;
}

/*
 * The MT7976 (band 0) transmitter of one chain, as tools/txbench worked it out [measured]:
 *   the chain's A-die bank forced to its TX state through standby and the transient state the
 *   vendor's sequence passes (CHAIN_OVR, CHAIN_EN);
 *   the PA gain manual, at pa (A-die 0x200, RFINTF 0x250) and the digital TX gain (BN 0xfd38);
 *   the band's test-signal generator configured as the DPD power sweep and started with the
 *   word that brings the TX datapath up with the generator's own output silent (0x41000000);
 *   every TX LO-leakage word zero (the player writes them from then on).
 * Returns the number of writes (at most max).
 */
static inline unsigned webtx_recipe(int band, int chain, unsigned pa, struct webtx_write *w, unsigned max)
{
	static const uint32_t chain_word[4] = { 0, 1, 3, 9 };
	unsigned n = 0, o;

#define WTX(k, a, m, v) do { if (n < max) { w[n].kind = (k); w[n].addr = (a); w[n].mask = (m); w[n].value = (v); } n++; } while (0)
	WTX('a', webtx_areg(band, chain, 0x011), 0xffffffffU, 0x80000000U);
	WTX('a', webtx_areg(band, chain, 0x010), 0xffffffffU, 0x000023c1U);
	WTX('d', 0, 0, 50);
	WTX('a', webtx_areg(band, chain, 0x010), 0xffffffffU, 0x01fa23c5U);
	WTX('d', 0, 0, 50);
	WTX('a', webtx_areg(band, chain, 0x010), 0xffffffffU, 0x01f823c5U);
	WTX('d', 0, 0, 50);
	WTX('a', webtx_areg(band, chain, 0x200), 1U << 16 | 0x7fU, 1U << 16 | (pa & 0x7fU));
	WTX('m', webtx_rfintf(band, chain, 0x250), 0x0ff00000U, 1U << 27 | (pa & 0x7fU) << 20);
	WTX('m', webtx_bn(band, 0xfd38), 0x13ffU, 0x1000U | 0x3d0U);
	for (o = 0; o < 0x50; o += 4) {
		uint32_t v = 0;

		switch (o) {
		case 0x00: v = 0x012c4000U + chain_word[chain & 3]; break;
		case 0x04: v = 0x7f; break;
		case 0x0c: v = 0x401; break;
		case 0x10: v = 0x0020006cU; break;
		case 0x14: v = 0x00020f00U; break;
		case 0x38: v = 7; break;
		case 0x40: v = 0x40d; break;
		case 0x44: v = 2; break;
		}
		WTX('m', webtx_bn(band, 0xa008 + o), 0xffffffffU, v);
	}
	WTX('m', webtx_bn(band, 0xb000), 0xcc000000U, 0xcc000000U);
	WTX('m', webtx_bn(band, 0x1000), 0xf0000000U, 0x80000000U);
	WTX('m', webtx_bn(band, 0xa004), 0xffffffffU, 0x41000000U);
	for (o = 0; o < 8; o++)
		WTX('m', webtx_rfintf(band, chain, 0x660 + 4 * o), 0xffffffffU, 0);
	for (o = 0; o < 8; o++)
		WTX('m', webtx_rfintf(band, chain, 0x680 + 4 * o), 0xffffffffU, 0);
#undef WTX
	return n;
}

/*
 * Power: the PA gain codes that step the output by about 2 dB, 0 dB the most, measured on a
 * neighbouring chain's receiver with a tone from the player [measured: tools/txbench pa_map on the
 * MT7976 at 2400 MHz; on the MT7977s (bands 1 and 2) at 5760 MHz, the mean of the two, which agree
 * within 1.5 dB]. On both the low three bits are ~2 dB steps (x7/x6 and x1/x0 alike), bits 5:3 a
 * coarser stage, bit 6 nothing; the MT7977 takes more steps of the 0x38 stage. Below a table's end
 * the rest is taken digitally.
 */
struct webtx_pa_step { double db; uint8_t pa; };
static const struct webtx_pa_step webtx_power_7976[] = {
	{ 0, 0x3e }, { -2, 0x3d }, { -4, 0x3c }, { -6, 0x36 }, { -8, 0x35 }, { -10, 0x34 }, { -12, 0x2e },
	{ -14, 0x2d }, { -16, 0x2c }, { -18, 0x2b }, { -20, 0x2a }, { -22, 0x29 }, { -24, 0x28 },
};
static const struct webtx_pa_step webtx_power_7977[] = {
	{ 0, 0x3e }, { -1.9, 0x3d }, { -3.7, 0x3c }, { -5.9, 0x3b }, { -7.8, 0x3a }, { -9.7, 0x39 },
	{ -12.9, 0x32 }, { -14.8, 0x31 }, { -16.1, 0x2c }, { -18.2, 0x2b }, { -20.0, 0x2a }, { -21.7, 0x28 },
};
#define WEBTX_POWER_MIN_DB -60.0

/* The PA code for power_db on a band (0 the most, down to WEBTX_POWER_MIN_DB) and the digital gain
 * that makes up the rest (linear, <= 1): the weakest step at or above the power. */
static inline unsigned webtx_power_split(int band, double db, double *digital)
{
	const struct webtx_pa_step *t = band ? webtx_power_7977 : webtx_power_7976;
	unsigned n = band ? sizeof(webtx_power_7977) / sizeof(t[0]) : sizeof(webtx_power_7976) / sizeof(t[0]);
	unsigned i, best = 0;

	if (db > 0)
		db = 0;
	if (db < WEBTX_POWER_MIN_DB)
		db = WEBTX_POWER_MIN_DB;
	for (i = 0; i < n; i++)
		if (t[i].db >= db - 1e-9)
			best = i;
	*digital = pow(10.0, (db - t[best].db) / 20.0);
	return t[best].pa;
}

/* ---- the modulators ---- */

enum { WEBTX_CW, WEBTX_USB, WEBTX_LSB, WEBTX_AM, WEBTX_FM, WEBTX_TONE, WEBTX_TWOTONE, WEBTX_IQ, WEBTX_HELL, WEBTX_MODES };
static const char *const webtx_mode_names[WEBTX_MODES] = { "cw", "usb", "lsb", "am", "fm", "tone", "twotone", "iq",
							   "hell" };

static inline int webtx_mode_of(const char *name)
{
	int i;

	for (i = 0; i < WEBTX_MODES; i++)
		if (!strcmp(name, webtx_mode_names[i]))
			return i;
	return -1;
}

static inline int webtx_wants_audio(int mode)
{
	return mode == WEBTX_USB || mode == WEBTX_LSB || mode == WEBTX_AM || mode == WEBTX_FM;
}

#define WEBTX_SSB_TAPS 255U
#define WEBTX_LP_TAPS 127U
#define WEBTX_UP_TAPS 96U		/* at TX_RATE: 32 a phase */
#define WEBTX_AUDIO_FIFO 32768U		/* samples at TX_AUDIO_RATE: 2 s */
#define WEBTX_IQ_FIFO 65536U		/* pairs at TX_RATE: 1.4 s */
#define WEBTX_PREBUFFER_MS 120.0
#define WEBTX_FIFO_MAX_MS 500.0
#define WEBTX_SLACK_MS 40.0

/* HELL (webtx_hell_*): text drawn on a waterfall. Each column of the text's pixels is a tone,
 * the columns side by side across the width (I/Q: both sides of the signal's centre), each row of
 * pixels a slice of time; on a waterfall that scrolls down the text stands upright. */
#define WEBTX_HELL_TEXT_MAX 256U
#define WEBTX_HELL_LINE_MAX 32U				/* characters a line */
#define WEBTX_HELL_COLS_MAX (6U * WEBTX_HELL_LINE_MAX)	/* 5 columns a glyph and 1 between */
#define WEBTX_HELL_ROWS 9U				/* 7 a glyph and 2 between the lines */
#define WEBTX_HELL_LINES_MAX 32U

struct webtx {
	/* what the page set */
	int mode;
	double offset_hz;	/* the signal's place relative to the LO */
	double digital;		/* the digital part of the power, linear */
	double mic_gain;	/* linear */
	double fm_dev;		/* Hz */
	double tone_hz;
	int cw_down;		/* the key, or a tune carrier */
	int zero_i, zero_q;	/* the carrier null, added to every sample */
	int forced, force_i, force_q;	/* while the chain is checked: these raw values alone */
	int dither;		/* +-1 LSB triangular dither before the 8-bit rounding */
	double iq_gain_db, iq_phase_deg;	/* the I/Q balance correction (webtx_set_iq) */
	float iq_ai, iq_aq, iq_c, iq_s;
	/* the keyer: CW from text, as key-down (+) and key-up (-) runs of samples */
	int32_t cw_seq[2048];
	unsigned cw_n, cw_pos;
	int32_t cw_left;
	int cw_repeat;
	/* HELL: the text, its layout and the place in it (webtx_hell_start) */
	char hell_text[WEBTX_HELL_TEXT_MAX + 1];
	double hell_width, hell_row_ms;
	unsigned hell_chars, hell_rate;
	int hell_repeat, hell_flip, hell_done;
	unsigned hell_ncols, hell_nlines, hell_rows_total, hell_rows_sent;
	char hell_lines[WEBTX_HELL_LINES_MAX][WEBTX_HELL_LINE_MAX + 1];
	uint32_t hell_pos, hell_row_len, hell_edge;
	uint8_t hell_cur[WEBTX_HELL_COLS_MAX], hell_prev[WEBTX_HELL_COLS_MAX];
	float hell_or[WEBTX_HELL_COLS_MAX], hell_oi[WEBTX_HELL_COLS_MAX];	/* each column's tone, now */
	float hell_sr[WEBTX_HELL_COLS_MAX], hell_si[WEBTX_HELL_COLS_MAX];	/* its step a sample */
	float hell_g[WEBTX_HELL_COLS_MAX];	/* its amplitude, the player's roll-off made up */
	/* the page's input */
	float audio[WEBTX_AUDIO_FIFO];
	uint32_t a_wr, a_rd;
	int a_primed;
	double a_frac, a_fill, a_ratio;	/* the reader's place between two samples; the fill, smoothed; its rate */
	int16_t iq[2 * WEBTX_IQ_FIFO];
	uint32_t q_wr, q_rd;
	int q_primed;
	/* state */
	float ssb[2 * WEBTX_SSB_TAPS];		/* complex taps, the USB band 300..2800 Hz */
	float lp[WEBTX_LP_TAPS];		/* 3 kHz low-pass, real */
	float up[WEBTX_UP_TAPS];		/* the interpolator's low-pass at TX_RATE, gain TX_UP */
	float hist[2 * WEBTX_SSB_TAPS];		/* audio history (doubled: no wrap) */
	unsigned hpos;
	float bb[2][2 * WEBTX_UP_TAPS];		/* complex baseband at TX_AUDIO_RATE, history (doubled) */
	unsigned bpos;
	float out[2 * TX_UP];			/* the last upsampled group, I/Q pairs */
	unsigned out_left;
	double fm_phase, nco, tone_phase[2], env;
	uint32_t rng;
	/* measures */
	float peak, audio_peak;
	uint32_t audio_short, iq_short;
};

static inline void webtx_init(struct webtx *t)
{
	unsigned i;
	float lp[WEBTX_SSB_TAPS];
	double mid = (WEBTX_SSB_TAPS - 1) / 2.0, centre = 1550.0 / TX_AUDIO_RATE;

	memset(t, 0, sizeof(*t));
	t->mode = WEBTX_USB;
	t->digital = 1;
	t->mic_gain = 1;
	t->fm_dev = 2500;
	t->tone_hz = 1000;
	t->rng = 0x12345678U;
	/* USB: a 1250 Hz low-pass moved up to 1550 Hz, so 300..2800 Hz of the positive side alone */
	webdsp_lowpass(lp, WEBTX_SSB_TAPS, 1250.0 / TX_AUDIO_RATE, 7.0);
	/* the taps meet the history oldest first (webtx_audio_step): a correlation, so the band is
	 * moved by e^-j to come out at +centre */
	for (i = 0; i < WEBTX_SSB_TAPS; i++) {
		double a = -2 * WEBDSP_PI * centre * (i - mid);

		t->ssb[2 * i] = (float)(lp[i] * cos(a));
		t->ssb[2 * i + 1] = (float)(lp[i] * sin(a));
	}
	webdsp_lowpass(t->lp, WEBTX_LP_TAPS, 3000.0 / TX_AUDIO_RATE, 7.0);
	webdsp_lowpass(t->up, WEBTX_UP_TAPS, 7000.0 / TX_RATE, 6.0);
	for (i = 0; i < WEBTX_UP_TAPS; i++)
		t->up[i] *= (float)TX_UP;
	t->iq_ai = t->iq_aq = t->iq_c = 1;	/* no I/Q correction (webtx_set_iq) */
	t->hell_width = 40000;
	t->hell_row_ms = 120;
	t->hell_chars = 12;
	t->hell_rate = 96000;
}

/* The player's rate for a mode, and its interpolation steps (2^n a sample): the wide modes at
 * hell_rate, the rest at TX_RATE; always 192k steps a second, the firmware's load of today. */
static inline unsigned webtx_rate(const struct webtx *t)
{
	return t->mode == WEBTX_HELL ? t->hell_rate : TX_RATE;
}

static inline unsigned webtx_subshift(const struct webtx *t)
{
	unsigned r = webtx_rate(t);

	return r >= 192000 ? 0 : r >= 96000 ? 1 : TX_SUBSHIFT;
}

/* The page's audio, 16-bit mono at TX_AUDIO_RATE. */
static inline void webtx_audio_push(struct webtx *t, const int16_t *s, unsigned n)
{
	unsigned i;

	for (i = 0; i < n; i++) {
		float v = s[i] / 32768.0f;

		if (fabsf(v) > t->audio_peak)
			t->audio_peak = fabsf(v);
		t->audio[t->a_wr++ % WEBTX_AUDIO_FIFO] = v;
	}
	if (t->a_wr - t->a_rd > WEBTX_FIFO_MAX_MS * TX_AUDIO_RATE / 1000)	/* the page runs fast: catch up */
		t->a_rd = t->a_wr - (uint32_t)(WEBTX_PREBUFFER_MS * TX_AUDIO_RATE / 1000);
}

/* The I/Q balance correction, for a chain whose Q path is off in gain or phase: the Q sent is
 * (Q cos p + I sin p) times g, I and Q scaled so neither exceeds full scale. gain_db and phase_deg
 * are the chain's error with the sign that cancels it; 0, 0 sends what was made. */
static inline void webtx_set_iq(struct webtx *t, double gain_db, double phase_deg)
{
	double g = pow(10, gain_db / 20), p = phase_deg * WEBDSP_PI / 180;

	t->iq_gain_db = gain_db;
	t->iq_phase_deg = phase_deg;
	t->iq_ai = (float)(g >= 1 ? 1 / g : 1);
	t->iq_aq = (float)(g >= 1 ? 1 : g);
	t->iq_c = (float)cos(p);
	t->iq_s = (float)sin(p);
	if (fabs(p) > 1e-9) {		/* |Q cos p + I sin p| reaches 1 / cos(p/2)... keep the whole under 1 */
		float k = (float)(1 / (fabs(cos(p)) + fabs(sin(p))));

		t->iq_ai *= k;
		t->iq_aq *= k;
	}
}

/* The page's I/Q, 16-bit I, Q pairs at TX_RATE. */
static inline void webtx_iq_push(struct webtx *t, const int16_t *s, unsigned pairs)
{
	unsigned i;

	for (i = 0; i < pairs; i++) {
		uint32_t at = t->q_wr++ % WEBTX_IQ_FIFO;

		t->iq[2 * at] = s[2 * i];
		t->iq[2 * at + 1] = s[2 * i + 1];
	}
	if (t->q_wr - t->q_rd > WEBTX_FIFO_MAX_MS * TX_RATE / 1000)
		t->q_rd = t->q_wr - (uint32_t)(WEBTX_PREBUFFER_MS * TX_RATE / 1000);
}

static inline void webtx_flush(struct webtx *t)
{
	t->a_rd = t->a_wr;
	t->q_rd = t->q_wr;
	t->a_primed = t->q_primed = 0;
	t->out_left = 0;
	t->env = 0;
}

/* The next audio sample (0 while the FIFO fills, or once it ran dry until it has filled again). */
static inline float webtx_audio_next(struct webtx *t)
{
	const double target = WEBTX_PREBUFFER_MS * TX_AUDIO_RATE / 1000;
	uint32_t have = t->a_wr - t->a_rd;
	float a, b;

	if (!t->a_primed) {
		if (have < target)
			return 0;
		t->a_primed = 1;
		t->a_frac = 0;
		t->a_fill = have;
	}
	if (have < 2) {
		t->a_primed = 0;
		t->audio_short++;
		return 0;
	}
	/* The page's audio clock is not the radio's: once the FIFO's fill (smoothed over ~125 ms)
	 * strays more than WEBTX_SLACK_MS from the target, the reader's rate follows it, within 2 % (a
	 * slow pitch change of at most 34 cents; a sound card is within 0.02 %, headless Chromium on a
	 * busy host drifts past 1 %), so a page running a little slow or fast neither
	 * drains the FIFO nor fills it. Inside the slack the rate is exact. */
	t->a_fill += (have - t->a_fill) * (1.0 / 2000);
	{
		double err = t->a_fill - target, slack = WEBTX_SLACK_MS * TX_AUDIO_RATE / 1000;

		err = err > slack ? err - slack : err < -slack ? err + slack : 0;
		t->a_ratio = 1 + 0.03 * err / target;
		t->a_ratio = t->a_ratio > 1.02 ? 1.02 : t->a_ratio < 0.98 ? 0.98 : t->a_ratio;
	}
	a = t->audio[t->a_rd % WEBTX_AUDIO_FIFO];
	b = t->audio[(t->a_rd + 1) % WEBTX_AUDIO_FIFO];
	a += (b - a) * (float)t->a_frac;
	t->a_frac += t->a_ratio;
	while (t->a_frac >= 1) {
		t->a_frac -= 1;
		t->a_rd++;
	}
	return a;
}

/* One complex baseband sample at TX_AUDIO_RATE from one audio sample. */
static inline void webtx_audio_step(struct webtx *t, float *bi, float *bq)
{
	float x = webtx_audio_next(t) * (float)t->mic_gain, i = 0, q = 0, l = 0;
	const float *h;
	unsigned k;

	if (x > 1)
		x = 1;
	if (x < -1)
		x = -1;
	t->hist[t->hpos] = t->hist[t->hpos + WEBTX_SSB_TAPS] = x;
	t->hpos = (t->hpos + 1) % WEBTX_SSB_TAPS;
	h = t->hist + t->hpos;		/* oldest first */
	switch (t->mode) {
	case WEBTX_USB:
	case WEBTX_LSB:
		for (k = 0; k < WEBTX_SSB_TAPS; k++) {
			i += t->ssb[2 * k] * h[k];
			q += t->ssb[2 * k + 1] * h[k];
		}
		i *= 2;
		q *= t->mode == WEBTX_LSB ? -2 : 2;
		break;
	case WEBTX_AM:
	case WEBTX_FM:
		for (k = 0; k < WEBTX_LP_TAPS; k++)
			l += t->lp[k] * h[WEBTX_SSB_TAPS - WEBTX_LP_TAPS + k];
		if (t->mode == WEBTX_AM) {
			i = 0.5f + 0.45f * l;
		} else {
			t->fm_phase += 2 * WEBDSP_PI * t->fm_dev * l / TX_AUDIO_RATE;
			if (t->fm_phase > WEBDSP_PI)
				t->fm_phase -= 2 * WEBDSP_PI;
			if (t->fm_phase < -WEBDSP_PI)
				t->fm_phase += 2 * WEBDSP_PI;
			i = (float)cos(t->fm_phase);
			q = (float)sin(t->fm_phase);
		}
		break;
	}
	*bi = i;
	*bq = q;
}

/* The next TX_UP samples at TX_RATE from one at TX_AUDIO_RATE (zeros stuffed, then filtered). */
static inline void webtx_upsample(struct webtx *t)
{
	float bi, bq;
	unsigned p, k;

	webtx_audio_step(t, &bi, &bq);
	t->bb[0][t->bpos] = t->bb[0][t->bpos + WEBTX_UP_TAPS / TX_UP] = bi;
	t->bb[1][t->bpos] = t->bb[1][t->bpos + WEBTX_UP_TAPS / TX_UP] = bq;
	t->bpos = (t->bpos + 1) % (WEBTX_UP_TAPS / TX_UP);
	for (p = 0; p < TX_UP; p++) {
		float si = 0, sq = 0;
		const float *hi = t->bb[0] + t->bpos, *hq = t->bb[1] + t->bpos;

		/* polyphase: phase p uses taps p, p + TX_UP, ...; the newest sample takes the first */
		for (k = 0; k < WEBTX_UP_TAPS / TX_UP; k++) {
			float c = t->up[p + TX_UP * (WEBTX_UP_TAPS / TX_UP - 1 - k)];

			si += c * hi[k];
			sq += c * hq[k];
		}
		t->out[2 * p] = si;
		t->out[2 * p + 1] = sq;
	}
	t->out_left = TX_UP;
}

static inline float webtx_dither(struct webtx *t)
{
	uint32_t a, b;

	t->rng = t->rng * 1664525U + 1013904223U;
	a = t->rng >> 16;
	t->rng = t->rng * 1664525U + 1013904223U;
	b = t->rng >> 16;
	return ((float)a + (float)b) / 65536.0f - 1.0f;	/* triangular, +-1 LSB */
}

/* Morse for the keyer: '.' and '-' a character, from ' ' (0x20) to 'Z'. */
static const char *const webtx_morse[] = {
	[' ' - ' '] = " ", ['!' - ' '] = "-.-.--", ['"' - ' '] = ".-..-.", ['\'' - ' '] = ".----.", ['(' - ' '] = "-.--.",
	[')' - ' '] = "-.--.-", ['+' - ' '] = ".-.-.", [',' - ' '] = "--..--", ['-' - ' '] = "-....-", ['.' - ' '] = ".-.-.-",
	['/' - ' '] = "-..-.", ['0' - ' '] = "-----", ['1' - ' '] = ".----", ['2' - ' '] = "..---", ['3' - ' '] = "...--",
	['4' - ' '] = "....-", ['5' - ' '] = ".....", ['6' - ' '] = "-....", ['7' - ' '] = "--...", ['8' - ' '] = "---..",
	['9' - ' '] = "----.", [':' - ' '] = "---...", ['=' - ' '] = "-...-", ['?' - ' '] = "..--..", ['@' - ' '] = ".--.-.",
	['A' - ' '] = ".-", ['B' - ' '] = "-...", ['C' - ' '] = "-.-.", ['D' - ' '] = "-..", ['E' - ' '] = ".", ['F' - ' '] = "..-.",
	['G' - ' '] = "--.", ['H' - ' '] = "....", ['I' - ' '] = "..", ['J' - ' '] = ".---", ['K' - ' '] = "-.-", ['L' - ' '] = ".-..",
	['M' - ' '] = "--", ['N' - ' '] = "-.", ['O' - ' '] = "---", ['P' - ' '] = ".--.", ['Q' - ' '] = "--.-", ['R' - ' '] = ".-.",
	['S' - ' '] = "...", ['T' - ' '] = "-", ['U' - ' '] = "..-", ['V' - ' '] = "...-", ['W' - ' '] = ".--", ['X' - ' '] = "-..-",
	['Y' - ' '] = "-.--", ['Z' - ' '] = "--..",
};

/* Text for the keyer at wpm (PARIS: a dot is 1.2 / wpm s); repeat: again after a word space,
 * until the text is replaced or cleared. Characters without Morse are left out. 0, or -1 when it
 * does not fit. */
static inline int webtx_cw_text(struct webtx *t, const char *text, double wpm, int repeat)
{
	int32_t dot = (int32_t)lrint(1.2 / (wpm < 5 ? 5 : wpm > 60 ? 60 : wpm) * TX_RATE), gap = 0;
	unsigned n = 0;

	static __thread int32_t seq[sizeof(t->cw_seq) / sizeof(t->cw_seq[0])];	/* the keyer's own goes on until this fits */

#define CWP(v) do { if (n >= sizeof(seq) / sizeof(seq[0])) return -1; seq[n++] = (v); } while (0)
	for (; *text; text++) {
		int c = (unsigned char)*text;
		const char *m;

		if (c >= 'a' && c <= 'z')
			c -= 'a' - 'A';
		if (c < ' ' || c > 'Z' || !(m = webtx_morse[c - ' ']))
			continue;
		if (*m == ' ') {
			gap += 4 * dot;		/* with the 3 after a character: 7 */
			continue;
		}
		for (; *m; m++) {
			if (gap)
				CWP(-gap);
			CWP((*m == '-' ? 3 : 1) * dot);
			gap = dot;
		}
		gap = 3 * dot;
	}
	CWP(-(gap > 7 * dot ? gap : 7 * dot));
#undef CWP
	memcpy(t->cw_seq, seq, n * sizeof(seq[0]));
	t->cw_n = n;
	t->cw_pos = 0;
	t->cw_left = 0;
	t->cw_repeat = repeat;
	return 0;
}

static inline void webtx_cw_stop(struct webtx *t)
{
	t->cw_n = 0;
	t->cw_down = 0;
}

/* The keyer's key for the next sample, when it has text. */
static inline void webtx_cw_tick(struct webtx *t)
{
	if (!t->cw_n)
		return;
	while (!t->cw_left) {
		if (t->cw_pos >= t->cw_n) {
			if (!t->cw_repeat) {
				webtx_cw_stop(t);
				return;
			}
			t->cw_pos = 0;
		}
		t->cw_left = t->cw_seq[t->cw_pos++];
	}
	if (t->cw_left > 0) {
		t->cw_down = 1;
		t->cw_left--;
	} else {
		t->cw_down = 0;
		t->cw_left++;
	}
}

/* ---- HELL ---- */

/* 5x7 glyphs, ' ' to 'Z', a byte a column (left first), bit 0 the top row. */
static const uint8_t webtx_font[59][5] = {
	{ 0x00, 0x00, 0x00, 0x00, 0x00 }, { 0x00, 0x00, 0x5f, 0x00, 0x00 }, { 0x00, 0x07, 0x00, 0x07, 0x00 },
	{ 0x14, 0x7f, 0x14, 0x7f, 0x14 }, { 0x24, 0x2a, 0x7f, 0x2a, 0x12 }, { 0x23, 0x13, 0x08, 0x64, 0x62 },
	{ 0x36, 0x49, 0x55, 0x22, 0x50 }, { 0x00, 0x05, 0x03, 0x00, 0x00 }, { 0x00, 0x1c, 0x22, 0x41, 0x00 },
	{ 0x00, 0x41, 0x22, 0x1c, 0x00 }, { 0x08, 0x2a, 0x1c, 0x2a, 0x08 }, { 0x08, 0x08, 0x3e, 0x08, 0x08 },
	{ 0x00, 0x50, 0x30, 0x00, 0x00 }, { 0x08, 0x08, 0x08, 0x08, 0x08 }, { 0x00, 0x60, 0x60, 0x00, 0x00 },
	{ 0x20, 0x10, 0x08, 0x04, 0x02 }, { 0x3e, 0x51, 0x49, 0x45, 0x3e }, { 0x00, 0x42, 0x7f, 0x40, 0x00 },
	{ 0x42, 0x61, 0x51, 0x49, 0x46 }, { 0x21, 0x41, 0x45, 0x4b, 0x31 }, { 0x18, 0x14, 0x12, 0x7f, 0x10 },
	{ 0x27, 0x45, 0x45, 0x45, 0x39 }, { 0x3c, 0x4a, 0x49, 0x49, 0x30 }, { 0x01, 0x71, 0x09, 0x05, 0x03 },
	{ 0x36, 0x49, 0x49, 0x49, 0x36 }, { 0x06, 0x49, 0x49, 0x29, 0x1e }, { 0x00, 0x36, 0x36, 0x00, 0x00 },
	{ 0x00, 0x56, 0x36, 0x00, 0x00 }, { 0x08, 0x14, 0x22, 0x41, 0x00 }, { 0x14, 0x14, 0x14, 0x14, 0x14 },
	{ 0x00, 0x41, 0x22, 0x14, 0x08 }, { 0x02, 0x01, 0x51, 0x09, 0x06 }, { 0x32, 0x49, 0x79, 0x41, 0x3e },
	{ 0x7e, 0x11, 0x11, 0x11, 0x7e }, { 0x7f, 0x49, 0x49, 0x49, 0x36 }, { 0x3e, 0x41, 0x41, 0x41, 0x22 },
	{ 0x7f, 0x41, 0x41, 0x22, 0x1c }, { 0x7f, 0x49, 0x49, 0x49, 0x41 }, { 0x7f, 0x09, 0x09, 0x01, 0x01 },
	{ 0x3e, 0x41, 0x41, 0x51, 0x32 }, { 0x7f, 0x08, 0x08, 0x08, 0x7f }, { 0x00, 0x41, 0x7f, 0x41, 0x00 },
	{ 0x20, 0x40, 0x41, 0x3f, 0x01 }, { 0x7f, 0x08, 0x14, 0x22, 0x41 }, { 0x7f, 0x40, 0x40, 0x40, 0x40 },
	{ 0x7f, 0x02, 0x04, 0x02, 0x7f }, { 0x7f, 0x04, 0x08, 0x10, 0x7f }, { 0x3e, 0x41, 0x41, 0x41, 0x3e },
	{ 0x7f, 0x09, 0x09, 0x09, 0x06 }, { 0x3e, 0x41, 0x51, 0x21, 0x5e }, { 0x7f, 0x09, 0x19, 0x29, 0x46 },
	{ 0x46, 0x49, 0x49, 0x49, 0x31 }, { 0x01, 0x01, 0x7f, 0x01, 0x01 }, { 0x3f, 0x40, 0x40, 0x40, 0x3f },
	{ 0x1f, 0x20, 0x40, 0x20, 0x1f }, { 0x7f, 0x20, 0x18, 0x20, 0x7f }, { 0x63, 0x14, 0x08, 0x14, 0x63 },
	{ 0x03, 0x04, 0x78, 0x04, 0x03 }, { 0x61, 0x51, 0x49, 0x45, 0x43 },
};

/* Column c (0 left) of character ch: its 7 pixels, bit 0 the top; small letters as capitals,
 * anything without a glyph as '?'. */
static inline uint8_t webtx_glyph_column(char ch, unsigned c)
{
	int k = ch >= 'a' && ch <= 'z' ? ch - 32 : ch;

	if (k < ' ' || k > 'Z')
		k = '?';
	return c < 5 ? webtx_font[k - ' '][c] : 0;
}

/* Pixel (row r, column x) of a line, its text centred in ncols columns: 1 lit. */
static inline int webtx_hell_pixel(const char *line, unsigned ncols, unsigned r, unsigned x)
{
	unsigned n = (unsigned)strlen(line), used = n ? 6 * n - 1 : 0, left = (ncols - used) / 2, k;

	if (r >= 7 || x < left || x >= left + used)
		return 0;
	k = (x - left) / 6;
	return (webtx_glyph_column(line[k], (x - left) % 6) >> r) & 1;
}

/* The pixels of the n-th row sent: on a waterfall that scrolls down the first row sent ends
 * lowest, so the last line goes first, its bottom row first (flip: the other way, for one that
 * scrolls up). */
static inline void webtx_hell_row(struct webtx *t, unsigned n, uint8_t *row)
{
	unsigned line = n / WEBTX_HELL_ROWS, r = n % WEBTX_HELL_ROWS, x;

	if (!t->hell_flip) {
		line = t->hell_nlines - 1 - line;
		r = WEBTX_HELL_ROWS - 1 - r;
	}
	for (x = 0; x < t->hell_ncols; x++)
		row[x] = (uint8_t)webtx_hell_pixel(t->hell_lines[line], t->hell_ncols, r, x);
}

/* Lay the text out (lines of hell_chars, broken at spaces where it can, '|' a line break) and
 * start it from the top: 0, or -1 for one that does not fit. */
static inline int webtx_hell_start(struct webtx *t)
{
	const char *p = t->hell_text;
	unsigned rate = t->hell_rate, x, n, most = 1;
	double df, mid;

	t->hell_nlines = 0;
	while (*p) {
		unsigned len = 0, cut = 0;

		while (*p == ' ')
			p++;
		if (!*p)
			break;
		while (p[len] && p[len] != '|' && len < t->hell_chars)
			len++;
		cut = len;
		if (p[len] && p[len] != '|' && p[len] != ' ')	/* broken mid-word: back to a space */
			for (n = len; n > 0; n--)
				if (p[n - 1] == ' ') {
					cut = n - 1;
					break;
				}
		if (t->hell_nlines == WEBTX_HELL_LINES_MAX)
			return -1;
		memcpy(t->hell_lines[t->hell_nlines], p, cut);
		t->hell_lines[t->hell_nlines][cut] = 0;
		t->hell_nlines++;
		p += cut ? cut : len;
		if (*p == '|')
			p++;
	}
	if (!t->hell_nlines)
		return -1;
	t->hell_ncols = 6 * t->hell_chars - 1;
	t->hell_rows_total = t->hell_nlines * WEBTX_HELL_ROWS;
	t->hell_rows_sent = 0;
	t->hell_row_len = (uint32_t)lrint(t->hell_row_ms * rate / 1000);
	t->hell_edge = t->hell_row_len / 6;		/* raised-cosine edges: a sixth of a row */
	t->hell_pos = 0;
	t->hell_done = 0;
	memset(t->hell_prev, 0, sizeof(t->hell_prev));
	webtx_hell_row(t, 0, t->hell_cur);
	/* the most columns lit at once sets every tone's amplitude: no row overloads the DAC */
	for (n = 0; n < t->hell_rows_total; n++) {
		uint8_t row[WEBTX_HELL_COLS_MAX];
		unsigned lit = 0;

		webtx_hell_row(t, n, row);
		for (x = 0; x < t->hell_ncols; x++)
			lit += row[x];
		if (lit > most)
			most = lit;
	}
	df = t->hell_width / t->hell_ncols;
	mid = (t->hell_ncols - 1) / 2.0;
	for (x = 0; x < t->hell_ncols; x++) {
		double f = (x - mid) * df, w = 2 * WEBDSP_PI * f / rate, ph = WEBDSP_PI * x * x / t->hell_ncols;
		double u = WEBDSP_PI * f / rate, sinc = fabs(u) < 1e-9 ? 1 : sin(u) / u;
		double droop = webtx_subshift(t) ? sinc * sinc : sinc;	/* linear steps: sinc^2; held: sinc */

		/* Schroeder's phases (quadratic in the column) keep the sum's peaks low */
		t->hell_or[x] = (float)cos(ph);
		t->hell_oi[x] = (float)sin(ph);
		t->hell_sr[x] = (float)cos(w);
		t->hell_si[x] = (float)sin(w);
		t->hell_g[x] = (float)(1.0 / (2.3 * sqrt((double)most)) / droop);
	}
	return 0;
}

/* The next HELL sample. */
static inline void webtx_hell_sample(struct webtx *t, float *i, float *q)
{
	float si = 0, sq = 0, up = 1, down = 0;
	unsigned x;

	if (t->hell_done || !t->hell_ncols) {
		*i = *q = 0;
		return;
	}
	if (t->hell_pos < t->hell_edge) {	/* from the row before to this one */
		up = (float)(0.5 - 0.5 * cos(WEBDSP_PI * (t->hell_pos + 0.5) / t->hell_edge));
		down = 1 - up;
	}
	for (x = 0; x < t->hell_ncols; x++) {
		float a = t->hell_cur[x] * up + t->hell_prev[x] * down, r = t->hell_or[x], m = t->hell_oi[x];

		if (a > 0) {
			si += a * t->hell_g[x] * r;
			sq += a * t->hell_g[x] * m;
		}
		t->hell_or[x] = r * t->hell_sr[x] - m * t->hell_si[x];
		t->hell_oi[x] = r * t->hell_si[x] + m * t->hell_sr[x];
	}
	*i = si;
	*q = sq;
	if (++t->hell_pos < t->hell_row_len)
		return;
	t->hell_pos = 0;
	for (x = 0; x < t->hell_ncols; x++) {	/* the tones' magnitudes back to 1 now and then */
		float g = 1 / sqrtf(t->hell_or[x] * t->hell_or[x] + t->hell_oi[x] * t->hell_oi[x]);

		t->hell_or[x] *= g;
		t->hell_oi[x] *= g;
	}
	memcpy(t->hell_prev, t->hell_cur, sizeof(t->hell_cur));
	if (++t->hell_rows_sent < t->hell_rows_total) {
		webtx_hell_row(t, t->hell_rows_sent, t->hell_cur);
	} else if (t->hell_repeat) {
		t->hell_rows_sent = 0;
		webtx_hell_row(t, 0, t->hell_cur);
	} else if (t->hell_rows_sent == t->hell_rows_total) {
		memset(t->hell_cur, 0, sizeof(t->hell_cur));	/* one row more: the last one fades out */
	} else {
		t->hell_done = 1;
	}
}

/* n samples at the player's rate (webtx_rate) into out (I in the low byte, Q in the high), as the
 * player takes them. */
static inline void webtx_generate(struct webtx *t, uint16_t *out, unsigned n)
{
	double step = 2 * WEBDSP_PI * t->offset_hz / webtx_rate(t), ramp = 1.0 / (0.005 * TX_RATE);
	float scale = (float)(127.0 * t->digital);
	unsigned s;

	for (s = 0; s < n; s++) {
		float i = 0, q = 0, ri, rq, c, sn;
		int vi, vq;

		if (t->forced) {
			out[s] = (uint16_t)((uint8_t)(int8_t)t->force_i | (uint16_t)(uint8_t)(int8_t)t->force_q << 8);
			continue;
		}
		switch (t->mode) {
		case WEBTX_CW:
			webtx_cw_tick(t);
			/* a raised-cosine edge of 5 ms each way: no key clicks */
			if (t->cw_down && t->env < 1)
				t->env = t->env + ramp > 1 ? 1 : t->env + ramp;
			else if (!t->cw_down && t->env > 0)
				t->env = t->env - ramp < 0 ? 0 : t->env - ramp;
			i = (float)(0.5 - 0.5 * cos(WEBDSP_PI * t->env));
			break;
		case WEBTX_TONE:
		case WEBTX_TWOTONE:
			if (t->mode == WEBTX_TONE) {
				i = (float)cos(t->tone_phase[0]);
				q = (float)sin(t->tone_phase[0]);
				t->tone_phase[0] += 2 * WEBDSP_PI * t->tone_hz / TX_RATE;
			} else {
				i = (float)(0.5 * (cos(t->tone_phase[0]) + cos(t->tone_phase[1])));
				q = (float)(0.5 * (sin(t->tone_phase[0]) + sin(t->tone_phase[1])));
				t->tone_phase[0] += 2 * WEBDSP_PI * 700.0 / TX_RATE;
				t->tone_phase[1] += 2 * WEBDSP_PI * 1900.0 / TX_RATE;
			}
			t->tone_phase[0] = fmod(t->tone_phase[0], 2 * WEBDSP_PI);
			t->tone_phase[1] = fmod(t->tone_phase[1], 2 * WEBDSP_PI);
			break;
		case WEBTX_HELL:
			webtx_hell_sample(t, &i, &q);
			break;
		case WEBTX_IQ: {
			uint32_t have = t->q_wr - t->q_rd;

			if (!t->q_primed && have >= WEBTX_PREBUFFER_MS * TX_RATE / 1000)
				t->q_primed = 1;
			if (t->q_primed && !have) {
				t->q_primed = 0;
				t->iq_short++;
			}
			if (t->q_primed) {
				uint32_t at = t->q_rd++ % WEBTX_IQ_FIFO;

				i = t->iq[2 * at] / 32768.0f;
				q = t->iq[2 * at + 1] / 32768.0f;
			}
			break;
		}
		default:
			if (!t->out_left)
				webtx_upsample(t);
			i = t->out[2 * (TX_UP - t->out_left)];
			q = t->out[2 * (TX_UP - t->out_left) + 1];
			t->out_left--;
			break;
		}
		/* to the offset */
		c = (float)cos(t->nco);
		sn = (float)sin(t->nco);
		ri = i * c - q * sn;
		rq = i * sn + q * c;
		t->nco += step;
		if (t->nco > WEBDSP_PI)
			t->nco -= 2 * WEBDSP_PI;
		if (t->nco < -WEBDSP_PI)
			t->nco += 2 * WEBDSP_PI;
		if (fabsf(ri) > t->peak)
			t->peak = fabsf(ri);
		if (fabsf(rq) > t->peak)
			t->peak = fabsf(rq);
		{
			float qq = rq * t->iq_c + ri * t->iq_s;

			ri *= t->iq_ai;
			rq = qq * t->iq_aq;
		}
		vi = (int)lrintf(ri * scale + (t->dither ? webtx_dither(t) : 0.0f)) + t->zero_i;
		vq = (int)lrintf(rq * scale + (t->dither ? webtx_dither(t) : 0.0f)) + t->zero_q;
		vi = vi > 127 ? 127 : vi < -128 ? -128 : vi;
		vq = vq > 127 ? 127 : vq < -128 ? -128 : vq;
		out[s] = (uint16_t)((uint8_t)(int8_t)vi | (uint16_t)(uint8_t)(int8_t)vq << 8);
	}
}

/* Where a transmission in t's mode at offset may put energy, Hz from the LO: lo..hi. Always the LO
 * itself (the check's constants go out there, and the null's residue stays there), then the mode's
 * width around the offset: SSB 0-3 kHz to its side, AM +-3 kHz, FM Carson's +-(deviation + 3 kHz),
 * the tones +-100 Hz, CW +-250 Hz (its 5 ms edges), I/Q anything within +-24 kHz, HELL its width
 * and 300 Hz (its rows' edges) to each side. */
static inline void webtx_span(const struct webtx *t, double offset, double *lo, double *hi)
{
	double a = offset, b = offset;

	switch (t->mode) {
	case WEBTX_USB: b = offset + 3000; break;
	case WEBTX_LSB: a = offset - 3000; break;
	case WEBTX_AM: a = offset - 3000; b = offset + 3000; break;
	case WEBTX_FM: a = offset - t->fm_dev - 3000; b = offset + t->fm_dev + 3000; break;
	case WEBTX_TONE: a = b = offset + t->tone_hz; a -= 100; b += 100; break;
	case WEBTX_TWOTONE: a = offset + 600; b = offset + 2000; break;
	case WEBTX_IQ: a = offset - TX_RATE / 2.0; b = offset + TX_RATE / 2.0; break;
	case WEBTX_HELL: a = offset - t->hell_width / 2 - 300; b = offset + t->hell_width / 2 + 300; break;
	default: a = offset - 250; b = offset + 250; break;
	}
	*lo = a < 0 ? a : 0;
	*hi = b > 0 ? b : 0;
}

/* The page's rule for where it may transmit: /etc/w1700k/transmit, a "LOW_HZ HIGH_HZ" range a
 * line ('#' a comment). No file: no transmitter. 0 allowed, 1 outside every range, -1 no file. */
#define WEBTX_RULES "/etc/w1700k/transmit"
static inline int webtx_allowed(const char *path, double low, double high, char *ranges, size_t len)
{
	FILE *f = fopen(path, "r");
	char line[160];
	int ok = 1;
	size_t used = 0;

	if (ranges && len)
		ranges[0] = 0;
	if (!f)
		return -1;
	while (fgets(line, sizeof(line), f)) {
		double a, b;
		char *hash = strchr(line, '#');

		if (!strchr(line, '\n') && !feof(f)) {	/* longer than a rule: the rest of it is dropped */
			int c;

			while ((c = fgetc(f)) != EOF && c != '\n')
				;
			continue;
		}
		if (hash)
			*hash = 0;
		if (sscanf(line, "%lf %lf", &a, &b) != 2 || !(a < b))
			continue;
		if (low >= a && high <= b)
			ok = 0;
		if (ranges && used + 48 < len)
			used += (size_t)snprintf(ranges + used, len - used, "%s[%.0f,%.0f]", used ? "," : "", a, b);
	}
	fclose(f);
	return ok;
}

#endif
