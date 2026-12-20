// SPDX-License-Identifier: MIT
/* The transmit sample player (firmware/stream/txp.h) on the host, for tests/test_firmware_txp.py:
 * its steps run against a model of the probe page's player block, its ring and the unlock word,
 * and of the chain's TX LO-leakage words. Every write to a TX LO-leakage word is a line; any other
 * address the player reaches ends the run.
 *
 *   txp_check [unlock=NONE|TXUN|UNLK] [ai=ADDR] [aq=ADDR] [words=N] [sub=S] [period=P] [zero=HEX] [loop=N]
 *             [rd=N] [samples=N] [steps=N] [stop@STEP] [feed@STEP=N] [late@STEP=CYCLES]
 *
 * The ring holds sample k as I = k, Q = -k (wrapping as bytes); WR starts at rd + samples. A step
 * is one call 100 cycles after the last. Lines:
 *   w T ADDR V      at cycle T, V written to TX LO-leakage word ADDR
 *   state S         the player's state word written
 *   end STATE RD UNDERRUNS LATE CTL
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint32_t model_rd(uint32_t a);
static uint16_t model_rd16(uint32_t a);
static void model_wr(uint32_t a, uint32_t v);
static uint32_t now_;
#define txp_rd(a) model_rd(a)
#define txp_rd16(a) model_rd16(a)
#define txp_wr(a, v) model_wr(a, v)
#define txp_now() (now_)

#include "txp.h"

static uint32_t block[(MT7996_PROBE_TXP_END - MT7996_PROBE_TXP_BASE) / 4];
static uint16_t ring[MT7996_PROBE_TXP_RING_SAMPLES];
static uint32_t unlock;

static int txlo(uint32_t a)
{
	uint32_t off = a & 0xffffu;

	return (a >> 24) == 0x83u && off >= 0x7660u && off <= 0x769cu;
}

static uint32_t model_rd(uint32_t a)
{
	if (a >= MT7996_PROBE_TXP_BASE && a < MT7996_PROBE_TXP_END)
		return block[(a - MT7996_PROBE_TXP_BASE) / 4];
	if (a == MT7996_PROBE_OWN_WM_UNLOCK)
		return unlock;
	printf("stray read %#x\n", (unsigned int)a);
	exit(8);
}

static uint16_t model_rd16(uint32_t a)
{
	uint32_t off = a - MT7996_PROBE_TXP_RING;

	if (off < MT7996_PROBE_TXP_RING_BYTES && !(off & 1))
		return ring[off / 2];
	printf("stray read16 %#x\n", (unsigned int)a);
	exit(8);
}

static void model_wr(uint32_t a, uint32_t v)
{
	if (a >= MT7996_PROBE_TXP_BASE && a < MT7996_PROBE_TXP_END) {
		block[(a - MT7996_PROBE_TXP_BASE) / 4] = v;
		if (a == MT7996_PROBE_TXP_STATE)
			printf("state %u\n", (unsigned int)v);
		return;
	}
	if (txlo(a)) {
		printf("w %u %#x %#x\n", (unsigned int)now_, (unsigned int)a, (unsigned int)v);
		return;
	}
	printf("stray write %#x\n", (unsigned int)a);
	exit(8);
}

#define B(off) block[((off) - MT7996_PROBE_TXP_BASE) / 4]

int main(int argc, char **argv)
{
	uint32_t steps = 1000, samples = 16, rd = 0, stop_at = ~0u, feed_at = ~0u, feed = 0, late_at = ~0u, late = 0, k;
	struct txp t;
	int i;

	unlock = MT7996_PROBE_OWN_WM_UNLOCK_TX_MAGIC;
	B(MT7996_PROBE_TXP_ADDR_I) = 0x83017660u;
	B(MT7996_PROBE_TXP_ADDR_Q) = 0x83017680u;
	B(MT7996_PROBE_TXP_WORDS) = 1;
	B(MT7996_PROBE_TXP_SUBSHIFT) = 2;
	B(MT7996_PROBE_TXP_PERIOD) = 4000;
	for (i = 1; i < argc; i++) {
		char *v = strchr(argv[i], '=');
		uint32_t n = v ? (uint32_t)strtoul(v + 1, NULL, 0) : 0;

		if (!strncmp(argv[i], "unlock=", 7))
			unlock = !strcmp(v + 1, "TXUN") ? MT7996_PROBE_OWN_WM_UNLOCK_TX_MAGIC
				 : !strcmp(v + 1, "UNLK") ? MT7996_PROBE_OWN_WM_UNLOCK_MAGIC : 0;
		else if (!strncmp(argv[i], "ai=", 3))
			B(MT7996_PROBE_TXP_ADDR_I) = n;
		else if (!strncmp(argv[i], "aq=", 3))
			B(MT7996_PROBE_TXP_ADDR_Q) = n;
		else if (!strncmp(argv[i], "words=", 6))
			B(MT7996_PROBE_TXP_WORDS) = n;
		else if (!strncmp(argv[i], "sub=", 4))
			B(MT7996_PROBE_TXP_SUBSHIFT) = n;
		else if (!strncmp(argv[i], "period=", 7))
			B(MT7996_PROBE_TXP_PERIOD) = n;
		else if (!strncmp(argv[i], "loop=", 5))
			B(MT7996_PROBE_TXP_LOOP) = n;
		else if (!strncmp(argv[i], "zero=", 5))
			B(MT7996_PROBE_TXP_ZERO) = n;
		else if (!strncmp(argv[i], "rd=", 3))
			rd = n;
		else if (!strncmp(argv[i], "samples=", 8))
			samples = n;
		else if (!strncmp(argv[i], "steps=", 6))
			steps = n;
		else if (!strncmp(argv[i], "stop@", 5))
			stop_at = (uint32_t)strtoul(argv[i] + 5, NULL, 0);
		else if (!strncmp(argv[i], "feed@", 5)) {
			feed_at = (uint32_t)strtoul(argv[i] + 5, NULL, 0);
			feed = n;
		} else if (!strncmp(argv[i], "late@", 5)) {
			late_at = (uint32_t)strtoul(argv[i] + 5, NULL, 0);
			late = n;
		} else {
			fprintf(stderr, "unknown argument %s\n", argv[i]);
			return 2;
		}
	}
	for (k = 0; k < MT7996_PROBE_TXP_RING_SAMPLES; k++)
		ring[k] = (uint16_t)((uint8_t)k | (uint16_t)(uint8_t)(-(int)k) << 8);
	B(MT7996_PROBE_TXP_RD) = rd;
	B(MT7996_PROBE_TXP_WR) = rd + samples;
	B(MT7996_PROBE_TXP_CTL) = MT7996_PROBE_TXP_RUN_MAGIC;
	txp_init(&t);
	now_ = 1000;
	for (k = 0; k < steps; k++) {
		if (k == stop_at)
			B(MT7996_PROBE_TXP_CTL) = 0;
		if (k == feed_at)
			B(MT7996_PROBE_TXP_WR) += feed;
		now_ += k == late_at ? late : 100;
		txp_step(&t);
	}
	printf("end %u %u %u %u %#x\n", (unsigned int)B(MT7996_PROBE_TXP_STATE), (unsigned int)B(MT7996_PROBE_TXP_RD),
	       (unsigned int)B(MT7996_PROBE_TXP_UNDERRUNS), (unsigned int)B(MT7996_PROBE_TXP_LATE),
	       (unsigned int)B(MT7996_PROBE_TXP_CTL));
	return 0;
}
