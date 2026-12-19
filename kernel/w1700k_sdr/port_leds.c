// SPDX-License-Identifier: MIT
/*
 * w1700k-port-leds: the LEDs of the unit's two 1 GbE ports, lan3 and lan4.
 *
 *   w1700k-port-leds [--chip DEV] [--interval MS] [--dry-run] [--ticks N]
 *
 * Each port has a green and a yellow LED, on plain GPIO lines that light when low: lan3 green
 * 9 and yellow 10, lan4 green 27 and yellow 28 (OpenWrt's an7581-w1700k-ubi.dts, and
 * docs/boards/xr1710g.md for the W1700K and W1700K2). Our device tree gives them to nobody,
 * so without this they stay dark. Every MS milliseconds (default 100) this reads each port's
 * state from sysfs and shows it:
 *
 *   green   lit while the port has a link; out for one interval in two while packets move
 *   yellow  lit while the port has a link (the cable is in and the far end answers)
 *
 * Only on a board the loader named a W1700K (/chosen/w1700k,board): the XR1710G has its port
 * LEDs on other lines (GPIO 9, 10, 27, 28 are not known there), and a line whose use is not
 * known is not driven. Elsewhere it says so and exits 0. rcS starts it once, in the background.
 * On SIGTERM or SIGINT the LEDs are put out and the lines let go.
 *
 * --dry-run opens no GPIO chip and prints each tick's states instead; --ticks N stops after N
 * ticks. The tests use both, with the board's name and the network's sysfs directory compiled
 * in from elsewhere (-DBOARD_NAME=..., -DNET_DIR=...).
 */
#define _DEFAULT_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

#include <linux/gpio.h>

#ifndef BOARD_NAME
#define BOARD_NAME "/proc/device-tree/chosen/w1700k,board"
#endif
#ifndef NET_DIR
#define NET_DIR "/sys/class/net"
#endif

struct port {
	const char *name;
	unsigned int green, yellow;	/* GPIO lines */
	unsigned long long packets;	/* rx + tx at the last tick */
	int known;			/* packets has been read once */
};

static struct port ports[] = {
	{ "lan3", 9, 10, 0, 0 },
	{ "lan4", 27, 28, 0, 0 },
};
#define PORTS (sizeof(ports) / sizeof(ports[0]))

static volatile sig_atomic_t stop;

static void on_signal(int signo)
{
	(void)signo;
	stop = 1;
}

/* A number from NET_DIR/port/what, or -1 where it cannot be read (no such port). */
static long long net_value(const char *port, const char *what)
{
	char path[256], text[32];
	long long value;
	char *end;
	FILE *file;

	snprintf(path, sizeof(path), "%s/%s/%s", NET_DIR, port, what);
	file = fopen(path, "r");
	if (!file)
		return -1;
	if (!fgets(text, sizeof(text), file)) {
		fclose(file);
		return -1;
	}
	fclose(file);
	errno = 0;
	value = strtoll(text, &end, 10);
	if (errno || end == text)
		return -1;
	return value;
}

static int board_is_w1700k(char *name, size_t size)
{
	FILE *handed = fopen(BOARD_NAME, "r");

	name[0] = 0;
	if (!handed)
		return 0;
	if (!fgets(name, (int)size, handed))		/* a device-tree string: up to its NUL */
		name[0] = 0;
	fclose(handed);
	name[strcspn(name, "\n")] = 0;
	return !strcmp(name, "w1700k");
}

static int usage(void)
{
	fprintf(stderr, "usage: w1700k-port-leds [--chip DEV] [--interval MS] [--dry-run] [--ticks N]\n");
	return 2;
}

static long number(const char *text, long low, long high)
{
	char *end;
	long value;

	errno = 0;
	value = strtol(text, &end, 10);
	if (errno || *end || end == text || value < low || value > high)
		return -1;
	return value;
}

int main(int argc, char **argv)
{
	struct gpio_v2_line_request request = { .num_lines = 2 * PORTS };
	const char *chip = "/dev/gpiochip0";
	long interval = 100, ticks = -1;
	int dry_run = 0, fd = -1;
	unsigned int tick = 0;
	char board[32];

	for (int i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "--chip") && i + 1 < argc)
			chip = argv[++i];
		else if (!strcmp(argv[i], "--interval") && i + 1 < argc) {
			if ((interval = number(argv[++i], 10, 10000)) < 0)
				return usage();
		} else if (!strcmp(argv[i], "--ticks") && i + 1 < argc) {
			if ((ticks = number(argv[++i], 1, 1000000)) < 0)
				return usage();
		} else if (!strcmp(argv[i], "--dry-run"))
			dry_run = 1;
		else
			return usage();
	}
	if (!board_is_w1700k(board, sizeof(board))) {
		fprintf(stderr, "w1700k-port-leds: this board (%s) is not a W1700K; its port LEDs are left alone\n",
			board[0] ? board : "not named");
		return 0;
	}

	signal(SIGTERM, on_signal);
	signal(SIGINT, on_signal);
	if (!dry_run) {
		fd = open(chip, O_RDONLY);
		if (fd < 0) {
			fprintf(stderr, "w1700k-port-leds: %s: %s\n", chip, strerror(errno));
			return 1;
		}
		for (size_t p = 0; p < PORTS; p++) {
			request.offsets[2 * p] = ports[p].green;
			request.offsets[2 * p + 1] = ports[p].yellow;
		}
		strcpy(request.consumer, "w1700k-port-leds");
		/* Active low: a value of 1 lights an LED. All start out. */
		request.config.flags = GPIO_V2_LINE_FLAG_OUTPUT | GPIO_V2_LINE_FLAG_ACTIVE_LOW;
		request.config.num_attrs = 1;
		request.config.attrs[0].attr.id = GPIO_V2_LINE_ATTR_ID_OUTPUT_VALUES;
		request.config.attrs[0].attr.values = 0;
		request.config.attrs[0].mask = (1ULL << (2 * PORTS)) - 1;
		if (ioctl(fd, GPIO_V2_GET_LINE_IOCTL, &request) < 0) {
			fprintf(stderr, "w1700k-port-leds: lines of %s: %s\n", chip, strerror(errno));
			return 1;
		}
		close(fd);
		fd = request.fd;
	}

	while (!stop && (ticks < 0 || tick < (unsigned long)ticks)) {
		struct gpio_v2_line_values values = { .mask = (1ULL << (2 * PORTS)) - 1 };
		struct timespec pause = { interval / 1000, (interval % 1000) * 1000000L };

		for (size_t p = 0; p < PORTS; p++) {
			struct port *port = &ports[p];
			long long carrier = net_value(port->name, "carrier");
			long long rx = net_value(port->name, "statistics/rx_packets");
			long long tx = net_value(port->name, "statistics/tx_packets");
			unsigned long long packets = (rx > 0 ? (unsigned long long)rx : 0) +
						     (tx > 0 ? (unsigned long long)tx : 0);
			int link = carrier == 1;
			int moving = port->known && packets != port->packets;
			int green = link && !(moving && (tick & 1));
			int yellow = link;

			port->packets = packets;
			port->known = 1;
			values.bits |= (unsigned long long)green << (2 * p);
			values.bits |= (unsigned long long)yellow << (2 * p + 1);
			if (dry_run)
				printf("%s%s green=%d yellow=%d", p ? " " : "", port->name, green, yellow);
		}
		if (dry_run) {
			printf("\n");
			fflush(stdout);
		} else if (ioctl(fd, GPIO_V2_LINE_SET_VALUES_IOCTL, &values) < 0) {
			fprintf(stderr, "w1700k-port-leds: cannot set the LEDs: %s\n", strerror(errno));
			return 1;
		}
		tick++;
		if (ticks < 0 || tick < (unsigned long)ticks)
			nanosleep(&pause, NULL);
	}

	if (!dry_run) {
		struct gpio_v2_line_values off = { .mask = (1ULL << (2 * PORTS)) - 1, .bits = 0 };

		ioctl(fd, GPIO_V2_LINE_SET_VALUES_IOCTL, &off);
		close(fd);
	}
	return 0;
}
