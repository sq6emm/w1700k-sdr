// SPDX-License-Identifier: GPL-2.0-only
/*
 * w1700k-mcu DEVICE --serve
 * w1700k-mcu DEVICE --drain MS
 *
 * For a firmware that is not ours (the stock WM): --serve reads lines "HEX [TIMEOUT_MS [SEQ]]" on
 * stdin, each one MCU command packet (TXD, header, body) in hex; it is queued on the WM command
 * ring through MCU_MSG and the events up to the one carrying SEQ (default: the packet's byte 0x27)
 * are answered as one JSON line:
 * {"at":"mcu","ok":true,"errno":"","result":0,"matched":1,"dropped":0,"events":["hex",...]}
 * --drain collects whatever events arrive within MS without sending.
 */
#include "client.h"

#define LINE_MAX_BYTES (2 * W1700K_SDR_MCU_MSG_MAX + 64)

static unsigned char events[W1700K_SDR_MCU_MSG_EVENTS_MAX];

static int hexval(int c)
{
	if (c >= '0' && c <= '9')
		return c - '0';
	if (c >= 'a' && c <= 'f')
		return c - 'a' + 10;
	if (c >= 'A' && c <= 'F')
		return c - 'A' + 10;
	return -1;
}

static void answer(int rc, const struct w1700k_sdr_mcu_msg *req)
{
	uint32_t at = 0, k;

	printf("{\"at\":\"mcu\",\"ok\":%s,\"errno\":\"%s\",\"result\":%" PRId32 ",\"matched\":%" PRIu32
	       ",\"dropped\":%" PRIu32 ",\"tx_queued\":%" PRIu32 ",\"rx1_room\":%" PRIu32 ",\"events\":[",
	       rc ? "false" : "true", rc ? strerror(errno) : "", req->result, req->matched, req->dropped,
	       req->tx_queued, req->rx1_room);
	for (k = 0; k < req->n_events && at + 4 <= req->events_bytes; k++) {
		uint32_t n, i;

		uint32_t ring;

		memcpy(&n, events + at, 4);
		ring = n >> 28;
		n &= 0x0fffffff;
		if (at + 4 + n > req->events_bytes)
			break;
		printf("%s\"%" PRIu32 ":", k ? "," : "", ring);
		for (i = 0; i < n; i++)
			printf("%02x", events[at + 4 + i]);
		printf("\"");
		at += 4 + ((n + 3) & ~3u);
	}
	printf("]}\n");
	fflush(stdout);
}

static int run(int fd, const unsigned char *cmd, uint32_t bytes, uint32_t flags, uint32_t timeout_ms,
	       uint32_t seq)
{
	struct w1700k_sdr_mcu_msg req;
	int rc;

	memset(&req, 0, sizeof(req));
	req.cmd = (uintptr_t)cmd;
	req.cmd_bytes = bytes;
	req.events = (uintptr_t)events;
	req.events_cap = sizeof(events);
	req.timeout_ms = timeout_ms;
	req.flags = flags;
	req.seq = seq;
	rc = ioctl(fd, W1700K_SDR_MCU_MSG, &req);
	answer(rc, &req);
	return rc;
}

int main(int argc, char **argv)
{
	static char line[LINE_MAX_BYTES];
	static unsigned char cmd[W1700K_SDR_MCU_MSG_MAX];
	uint32_t ms = 0;
	int fd;

	if (argc < 3 || (strcmp(argv[2], "--serve") && strcmp(argv[2], "--drain")) ||
	    (!strcmp(argv[2], "--drain") && (argc != 4 || client_u32(argv[3], &ms) || !ms || ms > 30000)) ||
	    (!strcmp(argv[2], "--serve") && argc != 3)) {
		fprintf(stderr, "usage: %s DEVICE --serve\n       %s DEVICE --drain MS\n", argv[0], argv[0]);
		return 2;
	}
	fd = client_open(argv[1], O_RDWR, W1700K_SDR_CAP_MCU_MSG);
	if (fd < 0)
		return 1;
	if (!strcmp(argv[2], "--drain")) {
		int rc = run(fd, NULL, 0, W1700K_SDR_MCU_MSG_RX_ONLY, ms, 0);

		close(fd);
		return rc ? 1 : 0;
	}
	while (fgets(line, sizeof(line), stdin)) {
		uint32_t n = 0, timeout_ms = 3000, seq;
		char *p = line;
		int hi, lo;

		while ((hi = hexval((unsigned char)p[0])) >= 0 && (lo = hexval((unsigned char)p[1])) >= 0 &&
		       n < sizeof(cmd)) {
			cmd[n++] = (unsigned char)(hi << 4 | lo);
			p += 2;
		}
		seq = n > 0x27 ? cmd[0x27] : 0;
		if (sscanf(p, "%" SCNu32 " %" SCNu32, &timeout_ms, &seq) < 1)
			timeout_ms = 3000;
		if (n < W1700K_SDR_MCU_MSG_MIN || !timeout_ms || timeout_ms > 30000 || seq > 255) {
			struct w1700k_sdr_mcu_msg bad;

			memset(&bad, 0, sizeof(bad));
			bad.result = -EINVAL;
			errno = EINVAL;
			answer(-1, &bad);
			continue;
		}
		run(fd, cmd, n, 0, timeout_ms, seq);
	}
	close(fd);
	return 0;
}
