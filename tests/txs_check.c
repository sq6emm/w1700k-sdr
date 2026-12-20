// SPDX-License-Identifier: MIT
/* The transmit stream (firmware/stream/txs.h) on the host, for tests/test_firmware_txs.py: its
 * steps run against a model of the probe page's stream block and descriptors, MCU_DMA0's RX ring 1,
 * the DSP cores' enable and reset words, the unlock word and the player's two counters in a DSP
 * core's DTCM. Any other address the stream reaches ends the run.
 *
 *   txs_check [unlock=NONE|TXUN|UNLK] [enable=HEX] [reset=HEX] [dst=ADDR] [slots=N] [dst2=ADDR]
 *             [slots2=N] [bytes=N] EVENT...
 *
 * Events, in order: step=N (N calls of txs_step), land=N (the DMA takes up to N packets, each into
 * the descriptor at its index, if the WM gave it: DIDX short of CIDX), short (the next packet
 * lands short), play=N (the player plays up to N slots, no more than have landed), stop (CTL
 * cleared). Lines:
 *   state S                 the stream's state word written
 *   ring BASE CNT DIDX0     RX1 moved
 *   buf K ADDR              descriptor K's buffer, as the ring starts
 *   land K ADDR             a packet into descriptor K's buffer
 *   blocked                 the DMA had no descriptor for a packet
 *   end STATE FILLED PLAYED CIDX DIDX SHORT
 * A packet into a descriptor still holding one (DDONE set) is an overrun: exit 9.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint32_t model_rd(uint32_t a);
static void model_wr(uint32_t a, uint32_t v);
#define txs_rd(a) model_rd(a)
#define txs_wr(a, v) model_wr(a, v)
#define txs_fence() ((void)0)

#include "txs.h"

#define FILLED_AT 0x862000a0u	/* firmware/dsp/occ_layout.h OCC_TXS_FILLED, core 0 */
#define PLAYED_AT 0x862000a4u

static uint32_t block[(MT7996_PROBE_TXS_END - MT7996_PROBE_TXS_BASE) / 4];
static uint32_t desc[MT7996_PROBE_TXS_SLOTS_MAX * 4];
static uint32_t rx1_base, rx1_cnt = 4, rx1_cidx = 1, rx1_didx = 2, unlock, enable = 1, reset;
static uint32_t dsp_filled, dsp_played;

static uint32_t *blockw(uint32_t a)
{
	if (a >= MT7996_PROBE_TXS_BASE && a < MT7996_PROBE_TXS_END && !(a & 3))
		return &block[(a - MT7996_PROBE_TXS_BASE) / 4];
	if (a >= MT7996_PROBE_TXS_DESC && a < MT7996_PROBE_TXS_DESC + sizeof(desc) && !(a & 3))
		return &desc[(a - MT7996_PROBE_TXS_DESC) / 4];
	return NULL;
}

static uint32_t model_rd(uint32_t a)
{
	uint32_t *w = blockw(a);

	if (w)
		return *w;
	switch (a) {
	case TXS_RX1_CNT: return rx1_cnt;
	case TXS_RX1_CIDX: return rx1_cidx;
	case TXS_RX1_DIDX: return rx1_didx;
	case TXS_GLO: return 0;
	case TXS_DSP_ENABLE: return enable;
	case TXS_DSP_RESET: return reset;
	case MT7996_PROBE_OWN_WM_UNLOCK: return unlock;
	case FILLED_AT: return dsp_filled;
	case PLAYED_AT: return dsp_played;
	}
	printf("stray read %#x\n", (unsigned int)a);
	exit(8);
}

static void model_wr(uint32_t a, uint32_t v)
{
	uint32_t *w = blockw(a);

	if (w) {
		*w = v;
		if (a == MT7996_PROBE_TXS_STATE)
			printf("state %u\n", (unsigned int)v);
		return;
	}
	switch (a) {
	case TXS_RX1_BASE: rx1_base = v; return;
	case TXS_RX1_CNT: rx1_cnt = v; return;
	case TXS_RX1_CIDX: rx1_cidx = v; return;
	case TXS_RST_DRX:
		if (v & 2u)
			rx1_didx = 0;
		return;
	case FILLED_AT: dsp_filled = v; return;
	case PLAYED_AT: dsp_played = v; return;
	}
	printf("stray write %#x = %#x\n", (unsigned int)a, (unsigned int)v);
	exit(8);
}

static void land(int is_short, uint32_t bytes)
{
	uint32_t k = rx1_didx, *d;

	if (rx1_base != MT7996_PROBE_TXS_DESC || rx1_didx == rx1_cidx) {
		printf("blocked\n");
		return;
	}
	d = &desc[k * 4];
	if (d[1] & MT7996_MCU_TXD_DDONE) {
		printf("overrun into descriptor %u\n", (unsigned int)k);
		exit(9);
	}
	d[1] = MT7996_MCU_TXD_DDONE | MT7996_MCU_TXD_LS0 | (is_short ? bytes / 2 : bytes) << 16;
	printf("land %u %#x\n", (unsigned int)k, (unsigned int)d[0]);
	rx1_didx = (rx1_didx + 1) % rx1_cnt;
}

int main(int argc, char **argv)
{
	struct txs s;
	uint32_t bytes = 4096, n, k, was_base = 0;
	int i, is_short = 0;

	block[(MT7996_PROBE_TXS_CTL - MT7996_PROBE_TXS_BASE) / 4] = MT7996_PROBE_TXS_RUN_MAGIC;
	block[(MT7996_PROBE_TXS_DST - MT7996_PROBE_TXS_BASE) / 4] = 0x86205000u;
	block[(MT7996_PROBE_TXS_SLOTS - MT7996_PROBE_TXS_BASE) / 4] = 10;
	block[(MT7996_PROBE_TXS_DST2 - MT7996_PROBE_TXS_BASE) / 4] = 0x86008000u;
	block[(MT7996_PROBE_TXS_SLOTS2 - MT7996_PROBE_TXS_BASE) / 4] = 6;
	block[(MT7996_PROBE_TXS_PLAYED_AT - MT7996_PROBE_TXS_BASE) / 4] = PLAYED_AT;
	block[(MT7996_PROBE_TXS_FILLED_AT - MT7996_PROBE_TXS_BASE) / 4] = FILLED_AT;
	unlock = MT7996_PROBE_OWN_WM_UNLOCK_TX_MAGIC;
	for (i = 1; i < argc && strchr(argv[i], '=') && strncmp(argv[i], "step=", 5) && strncmp(argv[i], "land=", 5) &&
		    strncmp(argv[i], "play=", 5); i++) {
		const char *v = strchr(argv[i], '=') + 1;
		uint32_t x = (uint32_t)strtoul(v, NULL, 0);

		if (!strncmp(argv[i], "unlock=", 7))
			unlock = !strcmp(v, "TXUN") ? MT7996_PROBE_OWN_WM_UNLOCK_TX_MAGIC
				 : !strcmp(v, "UNLK") ? MT7996_PROBE_OWN_WM_UNLOCK_MAGIC : 0;
		else if (!strncmp(argv[i], "enable=", 7))
			enable = (uint32_t)strtoul(v, NULL, 16);
		else if (!strncmp(argv[i], "reset=", 6))
			reset = (uint32_t)strtoul(v, NULL, 16);
		else if (!strncmp(argv[i], "dst=", 4))
			block[(MT7996_PROBE_TXS_DST - MT7996_PROBE_TXS_BASE) / 4] = x;
		else if (!strncmp(argv[i], "slots=", 6))
			block[(MT7996_PROBE_TXS_SLOTS - MT7996_PROBE_TXS_BASE) / 4] = x;
		else if (!strncmp(argv[i], "dst2=", 5))
			block[(MT7996_PROBE_TXS_DST2 - MT7996_PROBE_TXS_BASE) / 4] = x;
		else if (!strncmp(argv[i], "slots2=", 7))
			block[(MT7996_PROBE_TXS_SLOTS2 - MT7996_PROBE_TXS_BASE) / 4] = x;
		else if (!strncmp(argv[i], "bytes=", 6))
			bytes = x;
	}
	block[(MT7996_PROBE_TXS_SLOT_BYTES - MT7996_PROBE_TXS_BASE) / 4] = bytes;
	txs_init(&s);
	for (; i < argc; i++) {
		const char *v = strchr(argv[i], '=');

		n = v ? (uint32_t)strtoul(v + 1, NULL, 0) : 0;
		if (!strncmp(argv[i], "step=", 5))
			for (k = 0; k < n; k++) {
				txs_step(&s);
				if (rx1_base == MT7996_PROBE_TXS_DESC && !was_base) {
					was_base = 1;
					printf("ring %#x %u %u\n", (unsigned int)rx1_base, (unsigned int)rx1_cnt,
					       (unsigned int)block[(MT7996_PROBE_TXS_DIDX0 - MT7996_PROBE_TXS_BASE) / 4]);
					for (uint32_t j = 0; j < rx1_cnt; j++)
						printf("buf %u %#x\n", (unsigned int)j, (unsigned int)desc[j * 4]);
				}
			}
		else if (!strncmp(argv[i], "land=", 5))
			for (k = 0; k < n; k++) {
				land(is_short, bytes);
				is_short = 0;
			}
		else if (!strcmp(argv[i], "short"))
			is_short = 1;
		else if (!strncmp(argv[i], "play=", 5))
			for (k = 0; k < n && dsp_played != dsp_filled; k++)
				dsp_played++;
		else if (!strcmp(argv[i], "stop"))
			block[(MT7996_PROBE_TXS_CTL - MT7996_PROBE_TXS_BASE) / 4] = 0;
		else {
			fprintf(stderr, "what is %s\n", argv[i]);
			return 2;
		}
	}
	printf("end %u %u %u %u %u %u\n", (unsigned int)block[(MT7996_PROBE_TXS_STATE - MT7996_PROBE_TXS_BASE) / 4],
	       (unsigned int)block[(MT7996_PROBE_TXS_FILLED - MT7996_PROBE_TXS_BASE) / 4], (unsigned int)dsp_played,
	       (unsigned int)rx1_cidx, (unsigned int)rx1_didx,
	       (unsigned int)block[(MT7996_PROBE_TXS_SHORT - MT7996_PROBE_TXS_BASE) / 4]);
	return 0;
}
