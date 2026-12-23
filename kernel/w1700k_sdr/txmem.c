// SPDX-License-Identifier: GPL-2.0-only
/*
 * w1700k-txmem DEVICE [FILE [OFFSET]]
 *
 * Copies FILE to OFFSET of the driver's transmit memory (TX_MEM; without a FILE only the chunks'
 * bus addresses) and answers one JSON line: {"at":"txmem","ok":true,"errno":"","dma":["0x..",..]},
 * the bus address of each 4 MiB chunk.
 */
#include "client.h"

int main(int argc, char **argv)
{
	static unsigned char buf[1U << 16];
	struct w1700k_sdr_tx_mem req;
	uint32_t at = 0, i;
	int fd, rc = 0, err = 0;
	size_t n;
	FILE *f = NULL;

	if (argc < 2 || argc > 4 || (argc == 4 && client_u32(argv[3], &at))) {
		fprintf(stderr, "usage: %s DEVICE [FILE [OFFSET]]\n", argv[0]);
		return 2;
	}
	if (argc > 2) {
		f = strcmp(argv[2], "-") ? fopen(argv[2], "rb") : stdin;
		if (!f) {
			perror(argv[2]);
			return 1;
		}
	}
	fd = client_open(argv[1], O_RDWR, W1700K_SDR_CAP_TX_MEM);
	if (fd < 0)
		return 1;
	if (at % sizeof(buf)) {
		fprintf(stderr, "OFFSET must be a multiple of %zu\n", sizeof(buf));
		return 2;
	}
	while (f && !rc && (n = fread(buf, 1, sizeof(buf), f))) {
		memset(&req, 0, sizeof(req));
		req.data = (uintptr_t)buf;
		req.offset = at;
		req.bytes = (uint32_t)n;
		rc = ioctl(fd, W1700K_SDR_TX_MEM, &req);
		err = errno;
		at += (uint32_t)n;
	}
	printf("{\"at\":\"txmem\",\"ok\":%s,\"errno\":\"%s\",\"dma\":[", rc ? "false" : "true",
	       rc ? strerror(err) : "");
	/* a chunk asked about is a chunk allocated: only those in use, and the first four */
	n = (at + W1700K_SDR_TX_MEM_CHUNK - 1) / W1700K_SDR_TX_MEM_CHUNK;
	for (i = 0; i < (n > 4 ? n : 4); i++) {
		memset(&req, 0, sizeof(req));
		req.offset = i * W1700K_SDR_TX_MEM_CHUNK;
		if (ioctl(fd, W1700K_SDR_TX_MEM, &req))
			rc = 1;
		printf("%s\"%#llx\"", i ? "," : "", (unsigned long long)req.dma);
	}
	printf("]}\n");
	close(fd);
	return rc ? 1 : 0;
}
