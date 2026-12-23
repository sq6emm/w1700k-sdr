/* SPDX-License-Identifier: MIT */
/* Host model of firmware/stream/txa.h: the PLE pages it writes, plain and A-MSDU. Prints a line a frame. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
static uint32_t ctl[64], ple[256], page[4096][16], now, nfid = 1, unlock;
static uint32_t rd(uint32_t a);
static void wr(uint32_t a, uint32_t v);
#include "hw/mt7996/mcu_map.h"
#define txs_rd(a) rd(a)
#define txs_wr(a, v) wr(a, v)
#define txs_fence() ((void)0)
#define rdcycle() (now += 100)
#define R32(a) (*(volatile uint32_t *)(uintptr_t)(a))
#include "stream/txa.h"
static uint32_t rd(uint32_t a)
{
	if (a >= MT7996_PROBE_TXA_BASE && a < MT7996_PROBE_TXA_END) return ctl[(a - MT7996_PROBE_TXA_BASE) / 4];
	if (a == MT7996_PROBE_OWN_WM_UNLOCK) return unlock;
	if (a == TXA_FREE) return 2000;
	if (a >= MT7996_PROBE_TXA_TABLE(0) && a < MT7996_PROBE_TXA_TABLE(TXA_CHUNKS))
		return 0xc0000000u + ((a - MT7996_PROBE_TXA_TABLE(0)) / 4 << 22);
	if (a == TXA_ALLOCATE_1) return nfid;
	if (a >= TXA_PLE && a < TXA_PLE + 0x400) return ple[(a - TXA_PLE) / 4] & 0x7fffffffu;
	fprintf(stderr, "read %08x\n", a); exit(1);
}
static void wr(uint32_t a, uint32_t v)
{
	if (a >= MT7996_PROBE_TXA_BASE && a < MT7996_PROBE_TXA_END) { ctl[(a - MT7996_PROBE_TXA_BASE) / 4] = v; return; }
	if (a >= TXA_PLE && a < TXA_PLE + 0x400) {
		ple[(a - TXA_PLE) / 4] = v;
		if (a == TXA_EN_QUEUE_0) {
			int k;
			printf("%08x %08x", ple[0x350 / 4], ple[0x358 / 4]);
			for (k = 0; k < 16; k++) printf(" %08x", page[nfid][k]);
			printf("\n"); nfid++;
		}
		return;
	}
	if (a >> 28 == 0xa) { page[a >> 15 & 0x1fff][a >> 2 & 15] = v; return; }
	fprintf(stderr, "write %08x\n", a); exit(1);
}
int main(int c, char **v)
{
	static struct txa a;
	int i;

	unlock = MT7996_PROBE_OWN_WM_UNLOCK_TX_MAGIC;
	txa_init(&a);
	for (i = 1; i < c && i < 17; i++) ctl[i + 1] = strtoul(v[i], 0, 0);
	ctl[0] = MT7996_PROBE_TXA_RUN_MAGIC;
	for (i = 0; i < 100000; i++) txa_step(&a);
	printf("state %u queued %u\n", ctl[1], ctl[9]);
	return 0;
}
