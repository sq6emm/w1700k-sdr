// SPDX-License-Identifier: GPL-2.0-only
/*
 * w1700k-mactx DEVICE FILE [REPEAT]
 * w1700k-mactx DEVICE --reap
 *
 * Queues the frame in FILE (the 76-byte TXD + TXP template, then the 802.11 frame) REPEAT times
 * (default 1, at most 64) on band 2's data ring through MAC_TX, or only reaps; answers one JSON
 * line: {"at":"mactx","ok":true,"errno":"","result":0,"queued":0,"completed":1,"dma_index":1}
 */
#include "client.h"

int main(int argc, char **argv)
{
	static unsigned char buf[W1700K_SDR_MAC_TX_TXWI + W1700K_SDR_MAC_TX_FRAME_MAX + 1];
	struct w1700k_sdr_mac_tx req;
	uint32_t repeat = 1;
	size_t n = 0;
	FILE *f;
	int fd, rc;

	if (argc < 3 || (strcmp(argv[2], "--reap") && argc > 4) ||
	    (argc == 4 && client_u32(argv[3], &repeat))) {
		fprintf(stderr, "usage: %s DEVICE FILE [REPEAT]\n       %s DEVICE --reap\n",
			argv[0], argv[0]);
		return 2;
	}
	memset(&req, 0, sizeof(req));
	if (strcmp(argv[2], "--reap")) {
		f = fopen(argv[2], "rb");
		if (!f) {
			perror(argv[2]);
			return 1;
		}
		n = fread(buf, 1, sizeof(buf), f);
		fclose(f);
		req.data = (uintptr_t)buf;
		req.bytes = (uint32_t)n;
		req.repeat = repeat;
	}
	fd = client_open(argv[1], O_RDWR, W1700K_SDR_CAP_MAC_TX);
	if (fd < 0)
		return 1;
	rc = ioctl(fd, W1700K_SDR_MAC_TX, &req);
	printf("{\"at\":\"mactx\",\"ok\":%s,\"errno\":\"%s\",\"result\":%" PRId32 ",\"queued\":%" PRIu32
	       ",\"completed\":%" PRIu32 ",\"dma_index\":%" PRIu32 "}\n", rc ? "false" : "true",
	       rc ? strerror(errno) : "", req.result, req.queued, req.completed, req.dma_index);
	close(fd);
	return rc ? 1 : 0;
}
