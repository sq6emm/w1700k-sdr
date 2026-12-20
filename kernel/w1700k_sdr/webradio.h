/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * The receiver's controller on the unit itself: what host/w1700k (controller.py,
 * wm.py, rf.py, stream.py, occupancy.py) does from a host over ssh, done here
 * through W1700K_SDR_CTL, for the unit's own web page (web.c).
 *
 * It is the same state machine with the parts a unit without a host has no use
 * for left out. A stream is always one channel of raw 14-bit IQ, and leaves the
 * unit nowhere: the pump runs without the driver's export, and the page's
 * programs read the ring in place. So there is no packing to choose and no link
 * to fit, and a band switch in a running stream is always the one register
 * write. Receive only, as the firmware is: every operation is a command to our
 * WM (radio commands in its status block, RF commands in the control mailbox),
 * and the only raw program is the one that hands it the calibration EEPROM.
 *
 * The state record it writes (/tmp/w1700k-state.json) is the host controller's,
 * key for key, so the front LED reads it as it always did and a host's
 * `w1700k status` sees the receiver the page left; "local" marks a stream that
 * is consumed on the unit.
 *
 * What touches processes and files (the firmware download, the calibration,
 * the pump) is behind struct wr_hooks, and the mailbox behind struct wr_io:
 * tests/web_radio_check.c runs all of this against a model of our WM.
 */
#ifndef W1700K_SDR_WEBRADIO_H
#define W1700K_SDR_WEBRADIO_H

#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* firmware/wm/wm.h, host/w1700k/wm.py */
#define WR_STATUS 0x0090f300U
#define WR_STATUS_WORDS 41U
enum {
	WR_ST_MAGIC, WR_ST_VERSION, WR_ST_BEATS, WR_ST_STATE, WR_ST_TRAP_CAUSE = 12, WR_ST_TRAP_EPC,
	WR_ST_TRAP_TVAL, WR_ST_TRAPS, WR_ST_RADIO_EE = 24, WR_ST_RADIO_REQ, WR_ST_RADIO_ACK, WR_ST_RADIO_OP,
	WR_ST_RADIO_ARG0, WR_ST_RADIO_RES = 32, WR_ST_RADIO_FAIL_CODE, WR_ST_RADIO_FAIL_ARG, WR_ST_RADIO_FAILS,
	WR_ST_RADIO_US, WR_ST_RADIO_STATE,
};
#define WR_MAGIC 0x4d57574fU
#define WR_STATE_RUNNING 1U
#define WR_STATE_TRAPPED 2U
#define WR_EEPROM_BYTES 7680U
#define WR_EEPROM_FILE_BYTES 16384U
enum { WR_OP_BRINGUP = 3, WR_OP_SETUP, WR_OP_STEP, WR_OP_CAPTURE, WR_OP_SELECT, WR_OP_STREAM, WR_OP_RATE };
/* firmware/stream/ctl.h, host/w1700k/rf.py */
#define WR_CTL_BASE 0x0090f400U
#define WR_CTL_REQ WR_CTL_BASE
#define WR_CTL_COUNT (WR_CTL_BASE + 0x0c)
#define WR_CTL_CLEANUP (WR_CTL_BASE + 0x20)
#define WR_CTL_OPS (WR_CTL_BASE + 0x40)
#define WR_CTL_RES (WR_CTL_BASE + 0x840)
#define WR_CTL_MAX 128U
#define WR_CTL_STATE_WORDS 12U
#define WR_IOCTL_WORDS 64U
#define WR_RF_BLOCK (WR_CTL_BASE + 0xa40)
#define WR_RF_OUT_MAX 16U
enum { WR_C_W32 = 1, WR_C_R32 = 3, WR_C_RF = 11 };
enum { WR_RF_TUNE = 1, WR_RF_GAIN, WR_RF_FILTER, WR_RF_TRIM, WR_RF_STATUS, WR_RF_LOCKS, WR_RF_BAND };
#define WR_RF_GAIN_AGC 0xffffffffU
#define WR_RF_UNLOCKED 8U
#define WR_CTL_REFUSED 7U
#define WR_CTL_PASSED_OVER 10U
/* firmware/stream/layout.h, host/w1700k/stream.py */
#define WR_DONE_AT 0x0090f000U
#define WR_DONE_MAGIC 0x50524f42U
#define WR_GO_ADDR 0x0090f008U
#define WR_GO_MAGIC 0x474f474fU
#define WR_STOP_MAGIC 0x504f5453U
#define WR_RESULT_WORDS 46U
#define WR_CORE_HZ 720e6
/* host/w1700k/occupancy.py */
#define WR_OCC_BASE 0x0090b000U
#define WR_OCC_REPORT (WR_OCC_BASE + 0x40)
#define WR_OCC_REPORT_WORDS 328U
#define WR_OCC_BINS 64U

#define WR_BANDS 3
#define WR_DEFAULT_BAND 1
#define WR_ERR 256

struct wr_io {
	void *ctx;
	/* One W1700K_SDR_CTL: nw writes (address, value) in order, then nr words read from raddr.
	 * 0; -1 with errno-like text in why; -2 when it timed out (the device was busy). */
	int (*ctl)(void *ctx, const uint32_t (*writes)[2], unsigned nw, uint32_t raddr, unsigned nr,
		   uint32_t *out, int *via_pump, unsigned timeout_ms, char *why, size_t why_len);
	void (*sleep_ms)(void *ctx, unsigned ms);
	double (*now)(void *ctx);	/* seconds, monotonic */
};

struct wr_hooks {
	void *ctx;
	/* A fresh driver and our firmware set downloaded (w1700k-firmware-load). */
	int (*firmware)(void *ctx, char *err, size_t len);
	/* The unit's calibration: WR_EEPROM_BYTES of it. */
	int (*eeprom)(void *ctx, uint8_t *image, char *err, size_t len);
	int (*pump_start)(void *ctx, char *err, size_t len);
	int (*pump_stop)(void *ctx, char *err, size_t len);	/* asked to stop, and waited for */
	int (*pump_finished)(void *ctx);			/* it is not running (any more) */
	void (*progress)(void *ctx, const char *text, double fraction);
	void (*changed)(void *ctx);				/* the state is other than it was */
};

struct wr_band {
	int64_t lo_hz;
	uint32_t sample_rate;
	int agc, lna, lpf, filter_mhz;
	int ready;
	int locked;		/* -1 not known, 0, 1 */
	int have_lock;
	int64_t lock_lo, lock_hi;
	unsigned relocks;
};

struct wr {
	struct wr_io io;
	struct wr_hooks hooks;
	struct wr_band b[WR_BANDS];
	int loaded, band, streaming, filter_follows;
	int order[WR_BANDS], ready_n;	/* bands_ready, in the order they became so */
	char busy[24];
	char error[WR_ERR];		/* what is wrong with the receiver ("" nothing) */
	char err[WR_ERR];		/* why the last operation failed */
	int refused;			/* ... and whether it was only turned down: nothing changed */
	char boot_id[48];
	char stream_end[96];		/* how the last stream ended */
	double ppm;			/* the radio's crystal error: every LO is set for it (wr_hw_hz) */
};

/* A frequency as the synthesizer must be told it, the crystal being r->ppm off; and back. */
static inline int64_t wr_hw_hz(const struct wr *r, int64_t hz)
{
	return r->ppm ? (int64_t)llround((double)hz / (1 + r->ppm * 1e-6)) : hz;
}

static inline int64_t wr_true_hz(const struct wr *r, int64_t hw)
{
	return r->ppm ? (int64_t)llround((double)hw * (1 + r->ppm * 1e-6)) : hw;
}

static const int64_t wr_lo_range[WR_BANDS][2] = {
	{ 2070000000LL, 2750000000LL }, { 4640000000LL, 8000000000LL }, { 4640000000LL, 8000000000LL },
};
static const int64_t wr_default_lo[WR_BANDS] = { 2442000000LL, 5250000000LL, 6105000000LL };
#define WR_DEFAULT_RATE 40000000U	/* the page's: the rate every sample of which the unit itself can use */
#define WR_DEFAULT_FILTER_MHZ 320
#define WR_MT7977_SPLIT_HZ 5926000000LL
#define WR_LOCK_RESOLUTION_HZ 100000LL
#define WR_LOCK_NEAR_HZ 20000000LL
#define WR_LOCK_MARGIN_HZ 1000000LL

static inline int wr_fail(struct wr *r, const char *fmt, ...)
{
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(r->err, sizeof(r->err), fmt, ap);
	va_end(ap);
	r->refused = 0;
	return -1;
}

/* Turned down before anything changed. */
static inline int wr_refuse(struct wr *r, const char *fmt, ...)
{
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(r->err, sizeof(r->err), fmt, ap);
	va_end(ap);
	r->refused = 1;
	return -1;
}

static inline int wr_rate_code(uint32_t rate)
{
	switch (rate) {
	case 40000000U: return 0;
	case 80000000U: return 1;
	case 160000000U: return 2;
	case 320000000U: return 3;
	default: return -1;
	}
}

/* The analog filter that follows a sample rate: as wide as the rate. */
static inline int wr_filter_for(uint32_t rate)
{
	int mhz = (int)(rate / 1000000U);

	return mhz < WR_DEFAULT_FILTER_MHZ ? mhz : WR_DEFAULT_FILTER_MHZ;
}

static inline int wr_filter_ok(int mhz)
{
	return mhz == 20 || mhz == 40 || mhz == 80 || mhz == 160 || mhz == 320;
}

/* The LO the synthesizer realises for hz (host/w1700k/radio.py actual_lo, rfctl.c's divider). */
static inline int64_t wr_actual_lo(int band, int64_t hz)
{
	uint64_t num, den, pfd, d, q, n, dd, quo, rem;

	if (band == 0) {
		num = 5; den = 16; pfd = 80000000ULL;
	} else if (hz < WR_MT7977_SPLIT_HZ) {
		num = 5; den = 8; pfd = 160000000ULL;
	} else {
		num = 3; den = 4; pfd = 160000000ULL;
	}
	d = num * pfd;
	q = ((((uint64_t)hz * den) << 23) + d / 2) / d << 1;
	n = q * d;
	dd = den << 24;
	quo = n / dd;
	rem = n % dd;
	if (2 * rem > dd || (2 * rem == dd && (quo & 1)))
		quo++;
	return (int64_t)quo;
}

static inline void wr_init(struct wr *r, const struct wr_io *io, const struct wr_hooks *hooks, const char *boot_id)
{
	int b;

	memset(r, 0, sizeof(*r));
	r->io = *io;
	r->hooks = *hooks;
	r->band = WR_DEFAULT_BAND;
	r->filter_follows = 1;
	snprintf(r->boot_id, sizeof(r->boot_id), "%s", boot_id ? boot_id : "");
	for (b = 0; b < WR_BANDS; b++) {
		r->b[b].lo_hz = wr_default_lo[b];
		r->b[b].sample_rate = WR_DEFAULT_RATE;
		r->b[b].agc = 1;
		r->b[b].lna = r->b[b].lpf = -1;
		r->b[b].filter_mhz = wr_filter_for(WR_DEFAULT_RATE);
		r->b[b].locked = -1;
	}
}

static inline void wr_changed(struct wr *r)
{
	if (r->hooks.changed)
		r->hooks.changed(r->hooks.ctx);
}

static inline void wr_progress(struct wr *r, const char *text, double fraction)
{
	if (r->hooks.progress)
		r->hooks.progress(r->hooks.ctx, text, fraction);
}

/* ---- the mailbox ---- */

static inline int wr_ctl(struct wr *r, const uint32_t (*writes)[2], unsigned nw, uint32_t raddr, unsigned nr,
			 uint32_t *out, int *via_pump, unsigned timeout_ms)
{
	char why[96] = "";
	int pump = 0, rc;

	rc = r->io.ctl(r->io.ctx, writes, nw, raddr, nr, out, &pump, timeout_ms, why, sizeof(why));
	if (via_pump)
		*via_pump = pump;
	if (rc)
		wr_fail(r, "the radio's mailbox: %s", why[0] ? why : "failed");
	return rc;
}

static inline int wr_read(struct wr *r, uint32_t addr, unsigned n, uint32_t *out)
{
	unsigned at;

	for (at = 0; at < n; at += WR_IOCTL_WORDS) {
		unsigned part = n - at < WR_IOCTL_WORDS ? n - at : WR_IOCTL_WORDS;

		if (wr_ctl(r, NULL, 0, addr + 4 * at, part, out + at, NULL, 2000))
			return -1;
	}
	return 0;
}

static inline int wr_write(struct wr *r, const uint32_t (*writes)[2], unsigned n)
{
	unsigned at;

	for (at = 0; at < n; at += WR_IOCTL_WORDS) {
		unsigned part = n - at < WR_IOCTL_WORDS ? n - at : WR_IOCTL_WORDS;

		if (wr_ctl(r, writes + at, part, 0, 0, NULL, NULL, 2000))
			return -1;
	}
	return 0;
}

static inline int wr_wm_status(struct wr *r, uint32_t *st)
{
	return wr_read(r, WR_STATUS, WR_STATUS_WORDS, st);
}

/* Our WM's main loop runs and its heartbeat moves. */
static inline int wr_wait_running(struct wr *r, double timeout)
{
	uint32_t st[WR_STATUS_WORDS], first = 0;
	double deadline = r->io.now(r->io.ctx) + timeout;
	int have = 0;

	for (;;) {
		if (wr_wm_status(r, st))
			return -1;
		if (st[WR_ST_MAGIC] == WR_MAGIC && st[WR_ST_STATE] == WR_STATE_TRAPPED)
			return wr_fail(r, "our WM trapped: cause %#x at %#010x", st[WR_ST_TRAP_CAUSE], st[WR_ST_TRAP_EPC]);
		if (st[WR_ST_MAGIC] == WR_MAGIC && st[WR_ST_STATE] == WR_STATE_RUNNING) {
			if (have && st[WR_ST_BEATS] != first)
				return 0;
			first = st[WR_ST_BEATS];
			have = 1;
		}
		if (r->io.now(r->io.ctx) > deadline)
			return wr_fail(r, st[WR_ST_MAGIC] != WR_MAGIC ? "our WM did not start" : "our WM does not run its loop");
		r->io.sleep_ms(r->io.ctx, 50);
	}
}

/* ---- radio commands (firmware/radio/radio_cmd.h) ---- */

static inline const char *wr_op_name(unsigned op)
{
	static const char *const names[] = { "?", "selftest", "identify", "bringup", "setup", "step", "capture",
					     "select", "stream", "rate", "dcoc" };

	return op < sizeof(names) / sizeof(names[0]) ? names[op] : "?";
}

static inline int wr_radio_post(struct wr *r, unsigned op, const uint32_t *args, unsigned nargs, uint32_t *req)
{
	uint32_t st[WR_STATUS_WORDS], w[6][2];
	unsigned i;

	if (wr_wm_status(r, st))
		return -1;
	if (st[WR_ST_RADIO_REQ] != st[WR_ST_RADIO_ACK])
		return wr_fail(r, "a radio command is still running");
	*req = st[WR_ST_RADIO_REQ] + 1 ? st[WR_ST_RADIO_REQ] + 1 : 1;
	w[0][0] = WR_STATUS + 4 * WR_ST_RADIO_OP;
	w[0][1] = op;
	for (i = 0; i < 4; i++) {
		w[1 + i][0] = WR_STATUS + 4 * (WR_ST_RADIO_ARG0 + i);
		w[1 + i][1] = i < nargs ? args[i] : 0;
	}
	w[5][0] = WR_STATUS + 4 * WR_ST_RADIO_REQ;
	w[5][1] = *req;
	return wr_write(r, (const uint32_t (*)[2])w, 6);
}

/* The acknowledged command's status words in st. */
static inline int wr_radio_wait(struct wr *r, uint32_t req, unsigned op, double timeout, uint32_t *st)
{
	double deadline = r->io.now(r->io.ctx) + timeout;

	for (;;) {
		if (wr_wm_status(r, st))
			return -1;
		if (st[WR_ST_RADIO_ACK] == req)
			return 0;
		if (st[WR_ST_STATE] != WR_STATE_RUNNING)
			return wr_fail(r, "our WM trapped during radio %s: cause %#x at %#010x", wr_op_name(op),
				       st[WR_ST_TRAP_CAUSE], st[WR_ST_TRAP_EPC]);
		if (r->io.now(r->io.ctx) > deadline)
			return wr_fail(r, "radio %s did not finish in %.0f s", wr_op_name(op), timeout);
		r->io.sleep_ms(r->io.ctx, 20);
	}
}

/* One radio command, waited for; its failure is the firmware's reason. */
static inline int wr_radio(struct wr *r, unsigned op, uint32_t a0, uint32_t a1, uint32_t a2, uint32_t a3)
{
	static const char *const results[] = { "ok", "unknown op", "bad argument", "a prerequisite has not run",
					       "hardware access failed" };
	static const char *const fails[] = { "failure", "poll timed out at", "A-die poll timed out at",
					     "A-die transaction failed at", "bad argument", "unexpected hardware state",
					     "eFuse read failed at", "a register access faulted at" };
	uint32_t st[WR_STATUS_WORDS], args[4] = { a0, a1, a2, a3 }, req = 0, res;

	if (wr_radio_post(r, op, args, 4, &req) || wr_radio_wait(r, req, op, 60.0, st))
		return -1;
	res = st[WR_ST_RADIO_RES];
	if (!res)
		return 0;
	if (st[WR_ST_RADIO_FAILS])
		return wr_fail(r, "%s: %s (%s %#x)", wr_op_name(op), res < 5 ? results[res] : "failed",
			       st[WR_ST_RADIO_FAIL_CODE] < 8 ? fails[st[WR_ST_RADIO_FAIL_CODE]] : "failure",
			       st[WR_ST_RADIO_FAIL_ARG]);
	return wr_fail(r, "%s: %s (result %u)", wr_op_name(op), res < 5 ? results[res] : "failed", res);
}

/* ---- programs in the control mailbox ---- */

static inline const char *wr_ctl_status_text(unsigned status)
{
	switch (status & 0xff) {
	case 1: return "bad op";
	case 2: return "timeout";
	case 3: return "too many ops";
	case 4: return "RF-SPI semaphore not granted";
	case 5: return "SPI master busy";
	case 6: return "SPI transfer did not finish";
	case 7: return "RF command or argument refused";
	case 9: return "refused by the guard";
	case 10: return "passed over: our WM was at something else";
	default: return "failed";
	}
}

/* Post n ops (4 words each) and wait: the program's status in *status, the first `nres` results in res. */
static inline int wr_program(struct wr *r, const uint32_t (*ops)[4], unsigned n, uint32_t *res, unsigned nres,
			     uint32_t *status, double timeout)
{
	uint32_t st[WR_CTL_STATE_WORDS], w[WR_IOCTL_WORDS][2], req;
	double deadline;
	unsigned i, k, tries;

	if (!n || n > WR_CTL_MAX)
		return wr_fail(r, "a program is 1..%u ops", WR_CTL_MAX);
	for (tries = 0;; tries++) {
		if (wr_read(r, WR_CTL_REQ, WR_CTL_STATE_WORDS, st))
			return -1;
		if (st[0] != st[1])
			return wr_fail(r, "a program is still running (request %u, acknowledged %u)", st[0], st[1]);
		for (i = 0; i < 4 * n; i += WR_IOCTL_WORDS) {
			unsigned part = 4 * n - i < WR_IOCTL_WORDS ? 4 * n - i : WR_IOCTL_WORDS;

			for (k = 0; k < part; k++) {
				w[k][0] = WR_CTL_OPS + 4 * (i + k);
				w[k][1] = ops[(i + k) / 4][(i + k) % 4];
			}
			if (wr_write(r, (const uint32_t (*)[2])w, part))
				return -1;
		}
		req = st[0] + 1 ? st[0] + 1 : 1;
		w[0][0] = WR_CTL_COUNT;
		w[0][1] = n;
		w[1][0] = WR_CTL_CLEANUP;
		w[1][1] = 0;
		w[2][0] = WR_CTL_REQ;
		w[2][1] = req;
		if (wr_write(r, (const uint32_t (*)[2])w, 3))
			return -1;
		deadline = r->io.now(r->io.ctx) + timeout;
		for (;;) {
			if (wr_read(r, WR_CTL_REQ, WR_CTL_STATE_WORDS, st))
				return -1;
			if (st[1] == req)
				break;
			if (r->io.now(r->io.ctx) > deadline)
				return wr_fail(r, "program %u not acknowledged in %.1f s", req, timeout);
			r->io.sleep_ms(r->io.ctx, 2);
		}
		/* One our WM passed over while it was at something else is posted again. */
		if ((st[2] & 0xff) != WR_CTL_PASSED_OVER || tries >= 4)
			break;
		r->io.sleep_ms(r->io.ctx, 20);
	}
	*status = st[2];
	return nres ? wr_read(r, WR_CTL_RES, nres, res) : 0;
}

/* One RF command: its result (0 or WR_RF_UNLOCKED), its output words, and the LO it left. */
static inline int wr_rf(struct wr *r, unsigned command, int band, uint32_t b, uint32_t c, uint32_t *result,
			uint32_t *out, unsigned *nout, int64_t *lo_hz)
{
	uint32_t op[1][4] = { { WR_C_RF, command | (uint32_t)band << 8, b, c } }, res = 0, status = 0;
	uint32_t words[4 + WR_RF_OUT_MAX];
	unsigned i, n;

	if (wr_program(r, (const uint32_t (*)[4])op, 1, &res, 1, &status, 2.0))
		return -1;
	if (status) {
		if ((status & 0xff) == WR_CTL_REFUSED)
			return wr_refuse(r, "the radio refused RF command %u on band %d", command, band);
		return wr_fail(r, "RF command %u band %d: %s (op %u of its program)", command, band,
			       wr_ctl_status_text(status), res >> 8);
	}
	if (wr_read(r, WR_RF_BLOCK, 4 + WR_RF_OUT_MAX, words))
		return -1;
	n = words[3] < WR_RF_OUT_MAX ? words[3] : WR_RF_OUT_MAX;
	if (result)
		*result = res;
	if (lo_hz)
		*lo_hz = (int64_t)((uint64_t)words[0] | (uint64_t)words[1] << 32);
	for (i = 0; out && i < n; i++)
		out[i] = words[4 + i];
	if (nout)
		*nout = n;
	return 0;
}

/* Band's LO: 0 locked at *actual, 1 the VCO did not lock, -1 failed. */
static inline int wr_rf_tune(struct wr *r, int band, int64_t hz, int64_t *actual)
{
	uint32_t result = 0;

	r->b[band].relocks++;
	if (wr_rf(r, WR_RF_TUNE, band, (uint32_t)hz, (uint32_t)((uint64_t)hz >> 32), &result, NULL, NULL, actual))
		return -1;
	return result == WR_RF_UNLOCKED ? 1 : 0;
}

static inline int wr_rf_filter(struct wr *r, int band, int mhz)
{
	return wr_rf(r, WR_RF_FILTER, band, (uint32_t)mhz, 0, NULL, NULL, NULL, NULL);
}

/* Every band's synthesizer lock, into the state. */
static inline int wr_check_locks(struct wr *r)
{
	uint32_t out[WR_RF_OUT_MAX] = { 0 };
	unsigned n = 0;
	int b;

	if (wr_rf(r, WR_RF_LOCKS, 0, 0, 0, NULL, out, &n, NULL))
		return -1;
	if (n < WR_BANDS)
		return wr_fail(r, "the lock report is %u words", n);
	for (b = 0; b < WR_BANDS; b++) {
		r->b[b].locked = (out[b] & 3) == 0;
		if (!r->b[b].locked)
			snprintf(r->error, sizeof(r->error),
				 "band %d synthesizer unlocked; if it stays unlocked, power-cycle the unit", b);
	}
	return 0;
}

/* ---- the calibration ---- */

/* The 7680 calibration bytes of what a unit's `calibration` partition holds at 0x5000: 0, or -1. */
static inline int wr_eeprom_check(struct wr *r, const uint8_t *file, size_t len)
{
	size_t i;

	if (len != WR_EEPROM_FILE_BYTES || file[0] != 0x90 || file[1] != 0x79)
		return wr_fail(r, "the unit's calibration partition holds no MT7996 EEPROM image");
	for (i = WR_EEPROM_BYTES; i < len; i++)
		if (file[i] != 0x00 && file[i] != 0xff)
			return wr_fail(r, "the EEPROM image has data past %u bytes", WR_EEPROM_BYTES);
	return 0;
}

/* The image into our WM's buffer, read back to check: the one raw program of regular operation. */
static inline int wr_put_eeprom(struct wr *r, const uint8_t *image)
{
	uint32_t st[WR_STATUS_WORDS], ops[WR_CTL_MAX][4], res[WR_CTL_MAX], status, base, traps;
	unsigned words = WR_EEPROM_BYTES / 4, at, i, pass;

	if (wr_wm_status(r, st))
		return -1;
	base = st[WR_ST_RADIO_EE];
	traps = st[WR_ST_TRAPS];
	for (pass = 0; pass < 2; pass++) {
		for (at = 0; at < words; at += WR_CTL_MAX) {
			unsigned n = words - at < WR_CTL_MAX ? words - at : WR_CTL_MAX;

			for (i = 0; i < n; i++) {
				const uint8_t *p = image + 4 * (at + i);

				ops[i][0] = pass ? WR_C_R32 : WR_C_W32;
				ops[i][1] = base + 4 * (at + i);
				ops[i][2] = pass ? 0 : (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 |
						       (uint32_t)p[3] << 24;
				ops[i][3] = 0;
			}
			if (wr_program(r, (const uint32_t (*)[4])ops, n, res, pass ? n : 0, &status, 2.0))
				return -1;
			if (status)
				return wr_fail(r, "the EEPROM program: op %u: %s", status >> 8, wr_ctl_status_text(status));
			for (i = 0; pass && i < n; i++) {
				const uint8_t *p = image + 4 * (at + i);

				if (res[i] != ((uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 |
					       (uint32_t)p[3] << 24))
					return wr_fail(r, "the EEPROM image did not land in our WM");
			}
		}
	}
	if (wr_wm_status(r, st))
		return -1;
	if (st[WR_ST_TRAPS] != traps)
		return wr_fail(r, "trap while the EEPROM was written: cause %#x, address %#010x",
			       st[WR_ST_TRAP_CAUSE], st[WR_ST_TRAP_TVAL]);
	return 0;
}

/* ---- operations ---- */

static inline int wr_require_loaded(struct wr *r)
{
	return r->loaded ? 0 : wr_refuse(r, "the radio is not loaded");
}

static inline int wr_check_range(struct wr *r, int band, int64_t hz)
{
	const struct wr_band *bd = &r->b[band];

	if (hz < wr_lo_range[band][0] || hz > wr_lo_range[band][1])
		return wr_refuse(r, "band %d tunes %.2f-%.2f GHz", band, wr_lo_range[band][0] / 1e9,
				 wr_lo_range[band][1] / 1e9);
	if (bd->have_lock && (hz < bd->lock_lo || hz > bd->lock_hi))
		return wr_refuse(r, "band %d locks %.1f-%.1f MHz on this unit", band, bd->lock_lo / 1e6,
				 bd->lock_hi / 1e6);
	return 0;
}

static inline int wr_locks_at(struct wr *r, int band, int64_t hz)
{
	int64_t actual;

	return wr_rf_tune(r, band, hz, &actual);	/* 0 locked, 1 not, -1 failed */
}

/* Band's lockable LO span on this unit (controller.py _probe_lock): bisected on TUNE's result. */
static inline int wr_probe_lock(struct wr *r, int band)
{
	int64_t home = r->b[band].lo_hz, edges[2];
	int e, rc;

	r->b[band].have_lock = 0;
	rc = wr_locks_at(r, band, home);
	if (rc < 0)
		return -1;
	if (rc) {
		r->b[band].lock_lo = wr_lo_range[band][0];
		r->b[band].lock_hi = wr_lo_range[band][1];
		r->b[band].have_lock = 1;
		return 0;
	}
	for (e = 0; e < 2; e++) {
		int64_t bound = wr_lo_range[band][e], inward = bound < home ? 1 : -1, near, good, bad;

		rc = wr_locks_at(r, band, bound);
		if (rc < 0)
			return -1;
		if (!rc) {
			edges[e] = bound;
			continue;
		}
		near = bound + inward * WR_LOCK_NEAR_HZ;
		rc = wr_locks_at(r, band, near);
		if (rc < 0)
			return -1;
		good = rc ? home : near;
		bad = bound;
		while (llabs(bad - good) > WR_LOCK_RESOLUTION_HZ) {
			int64_t mid = (good + bad) / 2;

			rc = wr_locks_at(r, band, mid);
			if (rc < 0)
				return -1;
			if (rc)
				bad = mid;
			else
				good = mid;
		}
		edges[e] = good + inward * WR_LOCK_MARGIN_HZ;
	}
	if (wr_locks_at(r, band, home) < 0)
		return -1;
	r->b[band].lock_lo = edges[0];
	r->b[band].lock_hi = edges[1];
	r->b[band].have_lock = 1;
	return 0;
}

static inline int wr_filter_of(const struct wr *r, int band)
{
	return r->filter_follows ? wr_filter_for(r->b[band].sample_rate) : r->b[band].filter_mhz;
}

static inline void wr_set_ready(struct wr *r, int band, int ready)
{
	int i, n = 0;

	for (i = 0; i < r->ready_n; i++)
		if (r->order[i] != band)
			r->order[n++] = r->order[i];
	if (ready)
		r->order[n++] = band;
	r->ready_n = n;
	r->b[band].ready = ready;
}

static inline int wr_stop_stream(struct wr *r);
static inline int wr_start_stream(struct wr *r);

/* Our firmware downloaded and the radio brought up from cold, every band at its LO and rate. */
static inline int wr_do_load(struct wr *r)
{
	static uint8_t image[WR_EEPROM_BYTES];
	char why[WR_ERR] = "";
	int seq[WR_BANDS], n = 0, b, i;
	int64_t hw;

	if (r->streaming && wr_stop_stream(r))
		return -1;
	if (r->hooks.eeprom(r->hooks.ctx, image, why, sizeof(why)))
		return wr_fail(r, "%s", why);
	r->loaded = 0;
	r->ready_n = 0;
	for (b = 0; b < WR_BANDS; b++) {
		r->b[b].ready = r->b[b].have_lock = 0;
		r->b[b].locked = -1;
	}
	wr_changed(r);
	wr_progress(r, "loading our firmware", 0.0);
	if (r->hooks.firmware(r->hooks.ctx, why, sizeof(why)))
		return wr_fail(r, "%s", why);
	if (wr_wait_running(r, 5.0))
		return -1;
	wr_progress(r, "bringing the radio up", 0.3);
	if (wr_put_eeprom(r, image) || wr_radio(r, WR_OP_BRINGUP, 0, 0, 0, 0))
		return -1;
	for (b = 0; b < WR_BANDS; b++)
		if (b != r->band)
			seq[n++] = b;
	seq[n++] = r->band;
	for (i = 0; i < n; i++) {
		struct wr_band *bd = &r->b[seq[i]];
		char text[24];
		int code = wr_rate_code(bd->sample_rate);

		b = seq[i];
		snprintf(text, sizeof(text), "band %d", b);
		wr_progress(r, text, 0.5 + 0.15 * i);
		bd->filter_mhz = wr_filter_of(r, b);
		if (wr_rf_filter(r, b, bd->filter_mhz))	/* before SETUP's DC-offset calibration */
			return -1;
		bd->relocks++;
		hw = wr_hw_hz(r, bd->lo_hz);
		if (wr_radio(r, WR_OP_SETUP, (uint32_t)b, (uint32_t)hw, (uint32_t)((uint64_t)hw >> 32),
			     (uint32_t)code) ||
		    wr_radio(r, WR_OP_CAPTURE, (uint32_t)b, (uint32_t)code, 0, 0))
			return -1;
		bd->lo_hz = wr_true_hz(r, wr_actual_lo(b, hw));
		bd->agc = 1;
		bd->lna = bd->lpf = -1;
		wr_set_ready(r, b, 1);
	}
	wr_progress(r, "lock ranges", 0.95);
	for (b = 0; b < WR_BANDS; b++)
		if (wr_probe_lock(r, b))
			return -1;
	if (wr_radio(r, WR_OP_SELECT, (uint32_t)r->band, 0, 0, 0))
		return -1;
	r->loaded = 1;
	r->error[0] = 0;
	if (wr_check_locks(r))
		return -1;
	wr_progress(r, "ready", 1.0);
	return 0;
}

static inline const char *wr_stream_status_text(int status)
{
	switch (status) {
	case -1: return "no result page";
	case 0: return "not reached";
	case 2: return "go word never came";
	case 3: return "overrun";
	case 4: return "TX0 busy at start";
	case 5: return "firmware ring adapter out of step";
	case 6: return "TX0 did not drain";
	case 7: return "stopped";
	default: return "ended";
	}
}

/* After the pump ended: the STREAM command acknowledged, then the producer's result page. */
static inline int wr_collect(struct wr *r)
{
	uint32_t st[WR_STATUS_WORDS], page[WR_RESULT_WORDS];
	int status = -1;
	uint64_t chunks = 0, cycles = 0;

	r->streaming = 0;
	if (!wr_wm_status(r, st) && !wr_radio_wait(r, st[WR_ST_RADIO_REQ], WR_OP_STREAM, 6.0, st) &&
	    !wr_read(r, WR_DONE_AT, WR_RESULT_WORDS, page)) {
		status = page[0] == WR_DONE_MAGIC ? (int)page[1] : 0;
		chunks = (uint64_t)page[24] | (uint64_t)page[25] << 32;
		cycles = (uint64_t)page[26] | (uint64_t)page[27] << 32;
	}
	snprintf(r->stream_end, sizeof(r->stream_end), "%s: %llu chunks in %.3f s", wr_stream_status_text(status),
		 (unsigned long long)chunks, (double)cycles / WR_CORE_HZ);
	wr_changed(r);
	return status;
}

static inline int wr_stop_stream(struct wr *r)
{
	char why[WR_ERR] = "";

	if (!r->streaming)
		return 0;
	if (r->hooks.pump_stop(r->hooks.ctx, why, sizeof(why)))
		return wr_fail(r, "%s", why);
	wr_collect(r);
	return 0;
}

static inline int wr_start_stream(struct wr *r)
{
	uint32_t st[WR_STATUS_WORDS], req = 0, go = 1;
	char why[WR_ERR] = "";
	double deadline;
	int via_pump = 0, rc;

	if (r->streaming)
		return 0;
	/* One STREAM command, raw: our WM arms the capture and runs its producer, which waits for
	 * the pump's go word. Acknowledged at once, it was refused. */
	if (wr_radio_post(r, WR_OP_STREAM, NULL, 0, &req))
		return -1;
	r->io.sleep_ms(r->io.ctx, 50);
	if (wr_wm_status(r, st))
		return -1;
	if (st[WR_ST_RADIO_ACK] == req)
		return wr_fail(r, "our WM refused the stream: %s",
			       st[WR_ST_RADIO_RES] == 0x300 ? "the radio is not up, or no band is selected whose capture "
							      "path is set up" : "its argument");
	if (r->hooks.pump_start(r->hooks.ctx, why, sizeof(why)))
		return wr_fail(r, "%s", why);
	r->streaming = 1;
	r->stream_end[0] = 0;
	wr_changed(r);
	deadline = r->io.now(r->io.ctx) + 10.0;
	for (;;) {
		rc = wr_ctl(r, NULL, 0, WR_GO_ADDR, 1, &go, &via_pump, 2000);
		if (rc == -1)
			break;
		if (!rc && via_pump && go == 0)
			return wr_check_locks(r);
		if (r->hooks.pump_finished(r->hooks.ctx)) {
			wr_fail(r, "the stream ended at start");
			break;
		}
		if (r->io.now(r->io.ctx) > deadline) {
			wr_fail(r, "the WM producer did not take the go word");
			break;
		}
		r->io.sleep_ms(r->io.ctx, 100);
	}
	{
		char keep[WR_ERR];

		snprintf(keep, sizeof(keep), "%s", r->err);
		r->hooks.pump_stop(r->hooks.ctx, why, sizeof(why));
		wr_collect(r);
		return wr_fail(r, "%s (%s)", keep, r->stream_end);
	}
}

/* The band's LO, mid-stream too; the LO realised is the band's from now on. */
static inline int wr_do_tune(struct wr *r, int band, int64_t hz)
{
	int64_t actual = 0;
	int rc = wr_rf_tune(r, band, wr_hw_hz(r, hz), &actual);

	if (rc < 0)
		return -1;
	if (rc) {
		r->b[band].locked = 0;
		snprintf(r->error, sizeof(r->error), "band %d synthesizer unlocked at %.3f MHz; if it stays unlocked, "
			 "power-cycle the unit", band, hz / 1e6);
		return wr_fail(r, "%s", r->error);
	}
	r->b[band].lo_hz = wr_true_hz(r, actual);
	r->b[band].locked = 1;
	return 0;
}

static inline int wr_follow_filter(struct wr *r, int band)
{
	int want = wr_filter_for(r->b[band].sample_rate);

	if (!r->filter_follows || r->b[band].filter_mhz == want)
		return 0;
	if (wr_rf_filter(r, band, want))
		return -1;
	r->b[band].filter_mhz = want;
	return 0;
}

/* Capture `band`, at another sample rate and LO where given (0: as it is). */
static inline int wr_do_configure(struct wr *r, int band, uint32_t rate, int64_t lo_hz)
{
	struct wr_band *bd;
	int running = r->streaming, code;

	if (band < 0 || band >= WR_BANDS)
		return wr_refuse(r, "band 0, 1 or 2");
	bd = &r->b[band];
	if (!rate)
		rate = bd->sample_rate;
	if (!lo_hz)
		lo_hz = bd->lo_hz;
	code = wr_rate_code(rate);
	if (code < 0)
		return wr_refuse(r, "sample rate 40, 80, 160 or 320 Msps");
	if (wr_check_range(r, band, lo_hz))
		return -1;
	if (!r->loaded) {
		bd->lo_hz = lo_hz;
		bd->sample_rate = rate;
		r->band = band;
		return wr_do_load(r);
	}
	if (rate == bd->sample_rate && bd->ready) {
		if (band != r->band) {
			if (running) {
				/* one write of the capture's source, in the running ring */
				if (wr_rf(r, WR_RF_BAND, band, 0, 0, NULL, NULL, NULL, NULL))
					return -1;
			} else if (wr_radio(r, WR_OP_SELECT, (uint32_t)band, 0, 0, 0)) {
				return -1;
			}
			r->band = band;
			wr_changed(r);
			if (wr_check_locks(r))
				return -1;
		}
		return lo_hz != bd->lo_hz ? wr_do_tune(r, band, lo_hz) : 0;
	}
	/* another sample rate: RATE between streams (no synthesizer: LO, gain and filter stay) */
	if (running && wr_stop_stream(r))
		return -1;
	r->band = band;
	wr_set_ready(r, band, 0);
	wr_changed(r);
	if (wr_radio(r, WR_OP_RATE, (uint32_t)band, (uint32_t)code, 0, 0) ||
	    wr_radio(r, WR_OP_CAPTURE, (uint32_t)band, (uint32_t)code, 0, 0))
		return -1;
	bd->sample_rate = rate;
	if (wr_follow_filter(r, band))
		return -1;
	wr_set_ready(r, band, 1);
	if (wr_radio(r, WR_OP_SELECT, (uint32_t)band, 0, 0, 0))
		return -1;
	wr_changed(r);
	if (lo_hz != bd->lo_hz && wr_do_tune(r, band, lo_hz))
		return -1;
	return running ? wr_start_stream(r) : 0;
}

static inline int wr_do_gain(struct wr *r, int agc, int lna, int lpf)
{
	struct wr_band *bd = &r->b[r->band];

	if (wr_require_loaded(r))
		return -1;
	if (!agc && (lna < 0 || lna > 4 || lpf < 0 || lpf > 9))
		return wr_refuse(r, "gain: the AGC, or LNA index 0..4 and LPF index 0..9");
	if (wr_rf(r, WR_RF_GAIN, r->band, agc ? WR_RF_GAIN_AGC : (uint32_t)lna, agc ? 0 : (uint32_t)lpf, NULL, NULL,
		  NULL, NULL))
		return -1;
	bd->agc = !!agc;
	bd->lna = agc ? -1 : lna;
	bd->lpf = agc ? -1 : lpf;
	return 0;
}

/* The active band's analog filter by hand (filters no longer follow the rate), or 0: follow again. */
static inline int wr_do_filter(struct wr *r, int mhz)
{
	int b;

	if (!mhz) {
		r->filter_follows = 1;
		for (b = 0; r->loaded && b < WR_BANDS; b++)
			if (wr_follow_filter(r, b))
				return -1;
		return 0;
	}
	if (wr_require_loaded(r))
		return -1;
	if (!wr_filter_ok(mhz))
		return wr_refuse(r, "filter: one of 20, 40, 80, 160, 320 MHz");
	if (wr_rf_filter(r, r->band, mhz))
		return -1;
	r->b[r->band].filter_mhz = mhz;
	r->filter_follows = 0;
	return 0;
}

/* An operation by name, with the busy mark and the error kept as the host controller keeps them:
 * a refusal leaves the receiver's error as it was, a failure becomes it. */
enum wr_what { WR_LOAD, WR_CONFIGURE, WR_START, WR_STOP, WR_TUNE, WR_GAIN, WR_FILTER };

struct wr_request {
	enum wr_what what;
	int band;		/* load: -1 the active one; configure */
	uint32_t sample_rate;	/* configure: 0 as it is */
	int64_t hz;		/* configure (0 as it is), tune */
	int agc, lna, lpf;
	int mhz;
};

static inline int wr_run(struct wr *r, const struct wr_request *q)
{
	static const char *const busy[] = { "loading", "configuring", "starting", "stopping", "", "", "" };
	char before[WR_ERR];
	int rc;

	snprintf(before, sizeof(before), "%s", r->error);
	r->err[0] = 0;
	r->refused = 0;
	r->error[0] = 0;
	snprintf(r->busy, sizeof(r->busy), "%s", busy[q->what]);
	wr_changed(r);
	switch (q->what) {
	case WR_LOAD:
		if (q->band >= WR_BANDS) {
			rc = wr_refuse(r, "band 0, 1 or 2");
			break;
		}
		if (q->band >= 0)
			r->band = q->band;
		rc = wr_do_load(r);
		break;
	case WR_CONFIGURE:
		rc = wr_do_configure(r, q->band, q->sample_rate, q->hz);
		break;
	case WR_START:
		rc = r->loaded ? 0 : wr_do_load(r);
		if (!rc)
			rc = wr_start_stream(r);
		break;
	case WR_STOP:
		rc = wr_stop_stream(r);
		break;
	case WR_TUNE:
		rc = wr_require_loaded(r) || wr_check_range(r, r->band, q->hz) ? -1 : wr_do_tune(r, r->band, q->hz);
		break;
	case WR_GAIN:
		rc = wr_do_gain(r, q->agc, q->lna, q->lpf);
		break;
	case WR_FILTER:
		rc = wr_do_filter(r, q->mhz);
		break;
	default:
		rc = wr_refuse(r, "unknown operation");
	}
	if (rc && r->refused)
		snprintf(r->error, sizeof(r->error), "%s", before);
	else if (rc && !r->error[0])
		snprintf(r->error, sizeof(r->error), "%s", r->err);
	r->busy[0] = 0;
	wr_changed(r);
	return rc;
}

/* A stream that ended on its own (overrun, a killed pump): 1 when it had, and the state says so. */
static inline int wr_poll(struct wr *r)
{
	if (!r->streaming || !r->hooks.pump_finished(r->hooks.ctx))
		return 0;
	wr_collect(r);
	snprintf(r->error, sizeof(r->error), "the stream ended: %s", r->stream_end);
	wr_changed(r);
	return 1;
}

/* ---- JSON ---- */

struct wr_text {
	char *at;
	size_t left;
	int overflow;
};

static inline void wr_put(struct wr_text *t, const char *fmt, ...)
{
	va_list ap;
	int n;

	va_start(ap, fmt);
	n = vsnprintf(t->at, t->left, fmt, ap);
	va_end(ap);
	if (n < 0 || (size_t)n >= t->left) {
		t->overflow = 1;
		return;
	}
	t->at += n;
	t->left -= (size_t)n;
}

static inline void wr_put_string(struct wr_text *t, const char *text)
{
	wr_put(t, "\"");
	for (; *text; text++) {
		unsigned char c = (unsigned char)*text;

		if (c == '"' || c == '\\')
			wr_put(t, "\\%c", c);
		else if (c < 0x20)
			wr_put(t, "\\u%04x", c);
		else
			wr_put(t, "%c", c);
	}
	wr_put(t, "\"");
}

static inline const char *wr_tri(int v)
{
	return v < 0 ? "null" : v ? "true" : "false";
}

/* The state record, as host/w1700k/controller.py _save writes it (the front LED reads this text
 * by its keys, with the space after each colon): the length, or -1 where it does not fit. */
static inline int wr_state_record(const struct wr *r, char *buf, size_t len)
{
	struct wr_text t = { buf, len, 0 };
	int b, i;

	wr_put(&t, "{\"boot_id\": ");
	wr_put_string(&t, r->boot_id);
	wr_put(&t, ", \"loaded\": %s, \"band\": %d, \"lo_lock\": {", wr_tri(r->loaded), r->band);
	for (b = 0, i = 0; b < WR_BANDS; b++)
		if (r->b[b].have_lock)
			wr_put(&t, "%s\"%d\": [%lld, %lld]", i++ ? ", " : "", b, (long long)r->b[b].lock_lo,
			       (long long)r->b[b].lock_hi);
	wr_put(&t, "}, \"bands\": {");
	for (b = 0; b < WR_BANDS; b++)
		wr_put(&t, "%s\"%d\": {\"lo_hz\": %lld, \"sample_rate\": %u, \"capture_rate\": %u}", b ? ", " : "", b,
		       (long long)r->b[b].lo_hz, r->b[b].sample_rate, r->b[b].sample_rate);
	wr_put(&t, "}, \"bands_ready\": [");
	for (i = 0; i < r->ready_n; i++)
		wr_put(&t, "%s%d", i ? ", " : "", r->order[i]);
	wr_put(&t, "], \"packing\": %s, \"link_mbps\": null, \"channels\": 1, \"gain_was_agc\": false, "
	       "\"packing_manual\": null, \"filter_follows_rate\": %s, \"rf\": {",
	       r->streaming ? "\"raw\"" : "null", wr_tri(r->filter_follows));
	for (b = 0; b < WR_BANDS; b++) {
		wr_put(&t, "%s\"%d\": {\"lo_hz\": %lld, \"agc\": %s, ", b ? ", " : "", b, (long long)r->b[b].lo_hz,
		       wr_tri(r->b[b].agc));
		if (r->b[b].agc)
			wr_put(&t, "\"lna\": null, \"lpf\": null, ");
		else
			wr_put(&t, "\"lna\": %d, \"lpf\": %d, ", r->b[b].lna, r->b[b].lpf);
		wr_put(&t, "\"filter_mhz\": %d}", r->b[b].filter_mhz);
	}
	wr_put(&t, "}, \"synth_locked\": [%s, %s, %s], \"relocks\": [%u, %u, %u], \"session\": \"web\", "
	       "\"busy\": ", wr_tri(r->b[0].locked), wr_tri(r->b[1].locked), wr_tri(r->b[2].locked),
	       r->b[0].relocks, r->b[1].relocks, r->b[2].relocks);
	if (r->busy[0])
		wr_put_string(&t, r->busy);
	else
		wr_put(&t, "null");
	wr_put(&t, ", \"busy_since\": null, \"local\": %s}", wr_tri(r->streaming));
	return t.overflow ? -1 : (int)(t.at - buf);
}

/* The receiver for the page: every band, and what is wrong. */
static inline void wr_state_json(const struct wr *r, struct wr_text *t)
{
	int b;

	wr_put(t, "{\"loaded\":%s,\"band\":%d,\"streaming\":%s,\"ppm\":%.3f,\"filter_follows_rate\":%s,\"busy\":", wr_tri(r->loaded),
	       r->band, wr_tri(r->streaming), r->ppm, wr_tri(r->filter_follows));
	if (r->busy[0])
		wr_put_string(t, r->busy);
	else
		wr_put(t, "null");
	wr_put(t, ",\"error\":");
	if (r->error[0])
		wr_put_string(t, r->error);
	else
		wr_put(t, "null");
	wr_put(t, ",\"stream_end\":");
	wr_put_string(t, r->stream_end);
	wr_put(t, ",\"bands\":[");
	for (b = 0; b < WR_BANDS; b++) {
		const struct wr_band *bd = &r->b[b];

		wr_put(t, "%s{\"band\":%d,\"lo_hz\":%lld,\"sample_rate\":%u,\"agc\":%s,\"lna\":%d,\"lpf\":%d,"
		       "\"filter_mhz\":%d,\"ready\":%s,\"locked\":%s,\"lo_range_hz\":[%lld,%lld]}", b ? "," : "", b,
		       (long long)bd->lo_hz, bd->sample_rate, wr_tri(bd->agc), bd->lna, bd->lpf, bd->filter_mhz,
		       wr_tri(bd->ready), wr_tri(bd->locked),
		       (long long)(bd->have_lock ? bd->lock_lo : wr_lo_range[b][0]),
		       (long long)(bd->have_lock ? bd->lock_hi : wr_lo_range[b][1]));
	}
	wr_put(t, "]}");
}

/* ---- occupancy (host/w1700k/occupancy.py): measured on the radio's DSP core beside the stream ---- */

static inline float wr_float(uint32_t word)
{
	float f;

	memcpy(&f, &word, sizeof(f));
	return f;
}

static inline void wr_put_dbfs(struct wr_text *t, double power, double full)
{
	if (power > 0)
		wr_put(t, "%.1f", 10 * log10(power / full));
	else
		wr_put(t, "null");
}

/* One report of `seconds` at about `per_second` snapshots a second, as JSON into t. */
static inline int wr_occupancy(struct wr *r, double seconds, unsigned per_second, double threshold_db,
			       struct wr_text *t)
{
	static const char *const failures[] = { NULL, NULL, "DSP core 0 does not run the occupancy program",
						"the radio's second DMA engine was not idle",
						"a copy into the DSP core did not finish", "the DSP core did not answer" };
	const double full = (8191.0 * 32) * (8191.0 * 32);
	uint32_t head[7], words[WR_OCC_REPORT_WORDS], w[3][2], last, seq = 0, check;
	const struct wr_band *bd = &r->b[r->band];
	double deadline, step = bd->sample_rate / (double)WR_OCC_BINS;
	unsigned every, period, snapshots, i;
	float factor = (float)pow(10, threshold_db / 10);
	uint32_t off[1][2] = { { WR_OCC_BASE, 0 } };

	if (wr_require_loaded(r))
		return -1;
	if (!r->streaming)
		return wr_refuse(r, "occupancy is measured beside a stream: start one");
	if (!(seconds > 0 && seconds <= 600) || !per_second || per_second > 1000 ||
	    !(threshold_db > 0 && threshold_db <= 60))
		return wr_refuse(r, "occupancy: up to 600 seconds, 1..1000 snapshots a second, a threshold up to 60 dB");
	every = (unsigned)lround(seconds * per_second);
	every = every ? every : 1;
	if (every > 0xffff)
		return wr_refuse(r, "occupancy: at most 65535 snapshots a report");
	period = (unsigned)lround(bd->sample_rate * 4.0 / 8192 / per_second);
	period = period ? period : 1;
	if (wr_read(r, WR_OCC_BASE, 7, head))
		return -1;
	last = head[6];
	if (head[4] >= 2 && head[4] <= 5) {	/* a failure is forgotten only once the period reads 0 */
		if (wr_write(r, (const uint32_t (*)[2])off, 1))
			return -1;
		r->io.sleep_ms(r->io.ctx, 100);
	}
	w[0][0] = WR_OCC_BASE + 0x04;
	w[0][1] = every;
	w[1][0] = WR_OCC_BASE + 0x08;
	memcpy(&w[1][1], &factor, sizeof(factor));
	w[2][0] = WR_OCC_BASE;
	w[2][1] = period;
	if (wr_write(r, (const uint32_t (*)[2])w, 3))
		return -1;
	deadline = r->io.now(r->io.ctx) + 4 * seconds + 5;
	for (;;) {
		if (wr_read(r, WR_OCC_BASE, 7, head))
			break;
		if (head[4] >= 2 && head[4] <= 5) {
			wr_refuse(r, "occupancy: %s", failures[head[4]]);
			break;
		}
		seq = head[6];
		if (seq && !(seq & 1) && seq != last) {
			if (wr_read(r, WR_OCC_REPORT, WR_OCC_REPORT_WORDS, words) ||
			    wr_read(r, WR_OCC_BASE + 0x18, 1, &check))
				break;
			if (check == seq) {
				seq = 0xffffffffU;	/* a whole report */
				break;
			}
		}
		if (r->io.now(r->io.ctx) > deadline) {
			wr_refuse(r, "occupancy: no report in %.0f s (%u snapshots so far)", 4 * seconds + 5, head[5]);
			break;
		}
		r->io.sleep_ms(r->io.ctx, 50);
	}
	wr_write(r, (const uint32_t (*)[2])off, 1);
	if (seq != 0xffffffffU)
		return -1;
	snapshots = words[1];
	wr_put(t, "{\"report\":%u,\"snapshots\":%u,\"bin_hz\":%.0f,\"learned_from\":%u,\"peak_dbfs\":", words[0],
	       snapshots, step, words[7]);
	if (words[2])
		wr_put(t, "%.1f", 20 * log10(words[2] / 8191.0));
	else
		wr_put(t, "null");
	wr_put(t, ",\"bins\":[");
	for (i = 0; i < WR_OCC_BINS; i++) {
		unsigned k = (i + WR_OCC_BINS / 2) % WR_OCC_BINS;	/* bin k >= 32 is below the LO */
		double offset = ((int)k >= (int)WR_OCC_BINS / 2 ? (int)k - (int)WR_OCC_BINS : (int)k) * step;

		wr_put(t, "%s{\"hz\":%.0f,\"in_band\":%s,\"mean_dbfs\":", i ? "," : "", (double)bd->lo_hz + offset,
		       fabs(offset) + step / 2 <= bd->sample_rate / 4.0 ? "true" : "false");
		wr_put_dbfs(t, wr_float(words[8 + k]), full);
		wr_put(t, ",\"max_dbfs\":");
		wr_put_dbfs(t, wr_float(words[8 + WR_OCC_BINS + k]), full);
		wr_put(t, ",\"noise_dbfs\":");
		wr_put_dbfs(t, wr_float(words[8 + 3 * WR_OCC_BINS + k]), full);
		wr_put(t, ",\"busy\":%.3f,\"strong\":%.3f}", snapshots ? words[8 + 2 * WR_OCC_BINS + k] / (double)snapshots : 0,
		       snapshots ? words[8 + 4 * WR_OCC_BINS + k] / (double)snapshots : 0);
	}
	wr_put(t, "]}");
	return 0;
}

#endif
