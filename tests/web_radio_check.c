// SPDX-License-Identifier: MIT
/*
 * web_radio_check STEP...
 *
 * The unit's own controller (kernel/w1700k_sdr/webradio.h) built for the host against a model of
 * our WM: its status block, its radio commands, the control mailbox's programs and RF commands,
 * the stream's go word and result page. Each STEP is run in order and prints one line for itself
 * (`> STEP rc=N refused=N err=...`) after the lines of what the model was asked meanwhile:
 *
 *   load[:BAND]  configure:BAND:RATE:HZ  start  stop  tune:HZ  gain:agc  gain:LNA:LPF  filter:MHZ
 *   poll         the stream is looked at (one that ended by itself is noticed)
 *   state        the receiver as the page is told it, as JSON
 *   record       the state record (/tmp/w1700k-state.json's text)
 *   lock:BAND:LO:HI    the model's synthesizer for BAND locks from LO to HI (Hz) only
 *   refuse-stream      the model acknowledges the next STREAM command at once: refused
 *   end-stream         the model's pump ends by itself
 *   bad-eeprom         the calibration partition holds something else
 *   ppm:PPM            the crystal is PPM off from now on (atof)
 *
 * For tests/test_web_radio.py.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "webradio.h"

#define MEM_BASE 0x0090b000U
#define MEM_WORDS ((0x00910000U - MEM_BASE) / 4)
#define EE_BASE 0x0090c000U

static struct {
	uint32_t mem[MEM_WORDS];
	double now;
	int64_t lock[WR_BANDS][2];
	int64_t lo[WR_BANDS];
	int pump, stream_open, refuse_stream, bad_eeprom, started;
	uint32_t stream_req;
} m;

static uint32_t *at(uint32_t addr)
{
	if (addr < MEM_BASE || addr >= MEM_BASE + 4 * MEM_WORDS || (addr & 3)) {
		printf("  wm: access outside the mailbox pages: %#010x\n", addr);
		exit(3);
	}
	return &m.mem[(addr - MEM_BASE) / 4];
}

static uint32_t *st(unsigned word)
{
	return at(WR_STATUS + 4 * word);
}

static void rf_command(uint32_t what, uint32_t b, uint32_t c, uint32_t *res)
{
	static const char *const names[] = { "?", "tune", "gain", "filter", "trim", "status", "locks", "band" };
	unsigned command = what & 0xff, n = 0, i;
	int band = (int)(what >> 8);
	uint32_t *block = at(WR_RF_BLOCK);

	*res = 0;
	if (command == WR_RF_TUNE) {
		int64_t hz = (int64_t)((uint64_t)b | (uint64_t)c << 32);

		m.lo[band] = hz;
		if (hz < m.lock[band][0] || hz > m.lock[band][1])
			*res = WR_RF_UNLOCKED;
		printf("  wm: rf tune band %d %lld%s\n", band, (long long)hz, *res ? " (unlocked)" : "");
	} else if (command == WR_RF_GAIN) {
		if (b == WR_RF_GAIN_AGC)
			printf("  wm: rf gain band %d agc\n", band);
		else
			printf("  wm: rf gain band %d lna %u lpf %u\n", band, b, c);
	} else if (command == WR_RF_LOCKS) {
		for (i = 0; i < WR_BANDS; i++)
			block[4 + i] = m.lo[i] < m.lock[i][0] || m.lo[i] > m.lock[i][1] ? 1 : 0;
		n = WR_BANDS;
		printf("  wm: rf locks\n");
	} else {
		printf("  wm: rf %s band %d %u\n", command < 8 ? names[command] : "?", band, b);
	}
	block[0] = (uint32_t)m.lo[band < WR_BANDS ? band : 0];
	block[1] = (uint32_t)((uint64_t)m.lo[band < WR_BANDS ? band : 0] >> 32);
	block[3] = n;
}

/* What our WM does between two looks at its mailboxes. */
static void wm_run(void)
{
	uint32_t *ctl = at(WR_CTL_REQ);
	unsigned i;

	if (!m.started)
		return;
	*st(WR_ST_MAGIC) = WR_MAGIC;
	*st(WR_ST_STATE) = WR_STATE_RUNNING;
	*st(WR_ST_RADIO_EE) = EE_BASE;
	(*st(WR_ST_BEATS))++;
	if (*st(WR_ST_RADIO_REQ) != *st(WR_ST_RADIO_ACK) && !m.stream_open) {
		static const char *const names[] = { "?", "?", "?", "bringup", "setup", "step", "capture", "select",
						     "stream", "rate" };
		unsigned op = *st(WR_ST_RADIO_OP);
		uint32_t *arg = st(WR_ST_RADIO_ARG0);

		*st(WR_ST_RADIO_RES) = 0;
		if (op == WR_OP_SETUP) {
			m.lo[arg[0]] = (int64_t)((uint64_t)arg[1] | (uint64_t)arg[2] << 32);
			printf("  wm: radio setup band %u lo %lld rate %u\n", arg[0], (long long)m.lo[arg[0]], arg[3]);
		} else if (op == WR_OP_STREAM && !m.refuse_stream) {
			/* the producer runs until the pump stops it: acknowledged only then */
			printf("  wm: radio stream\n");
			m.stream_open = 1;
			m.stream_req = *st(WR_ST_RADIO_REQ);
			*at(WR_GO_ADDR) = 1;
			return;
		} else if (op == WR_OP_STREAM) {
			printf("  wm: radio stream (refused)\n");
			*st(WR_ST_RADIO_RES) = 0x300;
			m.refuse_stream = 0;
		} else {
			printf("  wm: radio %s %u %u\n", op < 10 ? names[op] : "?", arg[0], arg[1]);
		}
		*st(WR_ST_RADIO_ACK) = *st(WR_ST_RADIO_REQ);
	}
	if (ctl[0] != ctl[1]) {
		unsigned count = *at(WR_CTL_COUNT), raw = 0;

		ctl[2] = 0;
		for (i = 0; i < count && i < WR_CTL_MAX; i++) {
			uint32_t *op = at(WR_CTL_OPS + 16 * i), *res = at(WR_CTL_RES + 4 * i);

			if (op[0] == WR_C_W32) {
				*at(op[1]) = op[2];
				raw++;
			} else if (op[0] == WR_C_R32) {
				*res = *at(op[1]);
				raw++;
			} else if (op[0] == WR_C_RF) {
				rf_command(op[1], op[2], op[3], res);
			} else {
				ctl[2] = 4 | i << 8;
				break;
			}
		}
		if (raw)
			printf("  wm: program of %u raw ops\n", raw);
		ctl[1] = ctl[0];
	}
}

static int io_ctl(void *ctx, const uint32_t (*writes)[2], unsigned nw, uint32_t raddr, unsigned nr, uint32_t *out,
		  int *via_pump, unsigned timeout_ms, char *why, size_t why_len)
{
	unsigned i;

	(void)ctx;
	(void)timeout_ms;
	(void)why;
	(void)why_len;
	for (i = 0; i < nw; i++)
		*at(writes[i][0]) = writes[i][1];
	wm_run();
	/* the pump's go word, taken by the producer once a pump runs */
	if (m.pump && m.stream_open)
		*at(WR_GO_ADDR) = 0;
	for (i = 0; i < nr; i++)
		out[i] = *at(raddr + 4 * i);
	*via_pump = m.pump;
	return 0;
}

static void io_sleep(void *ctx, unsigned ms)
{
	(void)ctx;
	m.now += ms / 1000.0;
}

static double io_now(void *ctx)
{
	(void)ctx;
	m.now += 0.0001;
	return m.now;
}

static int hook_firmware(void *ctx, char *err, size_t len)
{
	(void)ctx;
	(void)err;
	(void)len;
	printf("  unit: firmware loaded\n");
	memset(m.mem, 0, sizeof(m.mem));
	m.started = 1;
	m.stream_open = m.pump = 0;
	return 0;
}

static uint8_t eeprom_byte(unsigned i)
{
	return i == 0 ? 0x90 : i == 1 ? 0x79 : (uint8_t)(i * 7 + 3);
}

static int hook_eeprom(void *ctx, uint8_t *image, char *err, size_t len)
{
	unsigned i;

	(void)ctx;
	if (m.bad_eeprom) {
		snprintf(err, len, "the unit's calibration partition holds no MT7996 EEPROM image");
		return -1;
	}
	for (i = 0; i < WR_EEPROM_BYTES; i++)
		image[i] = eeprom_byte(i);
	return 0;
}

static void pump_end(void)
{
	uint32_t *page = at(WR_DONE_AT);

	m.pump = 0;
	if (!m.stream_open)
		return;
	m.stream_open = 0;
	page[0] = WR_DONE_MAGIC;
	page[1] = 7;
	page[24] = 1000;
	page[26] = 720000000U;
	*st(WR_ST_RADIO_ACK) = m.stream_req;
}

static int hook_pump_start(void *ctx, char *err, size_t len)
{
	(void)ctx;
	(void)err;
	(void)len;
	printf("  unit: pump started\n");
	m.pump = 1;
	return 0;
}

static int hook_pump_stop(void *ctx, char *err, size_t len)
{
	(void)ctx;
	(void)err;
	(void)len;
	printf("  unit: pump stopped\n");
	pump_end();
	return 0;
}

static int hook_pump_finished(void *ctx)
{
	(void)ctx;
	return !m.pump;
}

static void hook_progress(void *ctx, const char *text, double fraction)
{
	(void)ctx;
	printf("  progress: %s %.2f\n", text, fraction);
}

static void hook_changed(void *ctx)
{
	(void)ctx;
}

static long long field(char **p)
{
	char *colon = *p ? strchr(*p, ':') : NULL;
	long long v;

	if (!colon)
		return 0;
	v = atoll(colon + 1);
	*p = colon + 1;
	return v;
}

int main(int argc, char **argv)
{
	static char text[8192];
	const struct wr_io io = { NULL, io_ctl, io_sleep, io_now };
	const struct wr_hooks hooks = { NULL, hook_firmware, hook_eeprom, hook_pump_start, hook_pump_stop,
					hook_pump_finished, hook_progress, hook_changed };
	static struct wr r;
	int i, b;

	for (b = 0; b < WR_BANDS; b++) {
		m.lock[b][0] = wr_lo_range[b][0];
		m.lock[b][1] = wr_lo_range[b][1];
	}
	wr_init(&r, &io, &hooks, "boot");
	for (i = 1; i < argc; i++) {
		struct wr_request q;
		char *step = argv[i], *p = step;
		int rc = 0, ran = 1;

		memset(&q, 0, sizeof(q));
		if (!strncmp(step, "load", 4)) {
			q.what = WR_LOAD;
			q.band = strchr(step, ':') ? (int)field(&p) : -1;
		} else if (!strncmp(step, "configure:", 10)) {
			q.what = WR_CONFIGURE;
			q.band = (int)field(&p);
			q.sample_rate = (uint32_t)field(&p);
			q.hz = field(&p);
		} else if (!strcmp(step, "start")) {
			q.what = WR_START;
		} else if (!strcmp(step, "stop")) {
			q.what = WR_STOP;
		} else if (!strncmp(step, "tune:", 5)) {
			q.what = WR_TUNE;
			q.hz = field(&p);
		} else if (!strcmp(step, "gain:agc")) {
			q.what = WR_GAIN;
			q.agc = 1;
		} else if (!strncmp(step, "gain:", 5)) {
			q.what = WR_GAIN;
			q.lna = (int)field(&p);
			q.lpf = (int)field(&p);
		} else if (!strncmp(step, "ppm:", 4)) {
			r.ppm = atof(step + 4);
			printf("> %s\n", step);
			continue;
		} else if (!strncmp(step, "filter:", 7)) {
			q.what = WR_FILTER;
			q.mhz = (int)field(&p);
		} else {
			ran = 0;
		}
		if (ran) {
			rc = wr_run(&r, &q);
			printf("> %s rc=%d refused=%d err=%s\n", step, rc, r.refused, r.err);
		} else if (!strcmp(step, "poll")) {
			printf("> poll %d\n", wr_poll(&r));
		} else if (!strcmp(step, "state")) {
			struct wr_text t = { text, sizeof(text), 0 };

			wr_state_json(&r, &t);
			printf("> state %s\n", text);
		} else if (!strcmp(step, "record")) {
			if (wr_state_record(&r, text, sizeof(text)) < 0)
				return 2;
			printf("> record %s\n", text);
		} else if (!strncmp(step, "lock:", 5)) {
			b = (int)field(&p);
			m.lock[b][0] = field(&p);
			m.lock[b][1] = field(&p);
		} else if (!strcmp(step, "refuse-stream")) {
			m.refuse_stream = 1;
		} else if (!strcmp(step, "end-stream")) {
			pump_end();
		} else if (!strcmp(step, "bad-eeprom")) {
			m.bad_eeprom = 1;
		} else if (!strcmp(step, "eeprom")) {
			unsigned k, wrong = 0;

			for (k = 0; k < WR_EEPROM_BYTES; k++)
				wrong += ((*at(EE_BASE + (k & ~3U)) >> (8 * (k & 3))) & 0xff) != eeprom_byte(k);
			printf("> eeprom wrong=%u\n", wrong);
		} else {
			fprintf(stderr, "web_radio_check: unknown step %s\n", step);
			return 2;
		}
	}
	return 0;
}
