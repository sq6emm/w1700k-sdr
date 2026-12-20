// SPDX-License-Identifier: GPL-2.0-only
/*
 * w1700k-web [--port N] [--web DIR] [--device DEV] [--bin DIR] [--host-key FILE]
 * w1700k-web --token | --selftest | --bench   (--login: ask for the token)
 *
 * The receiver's own web page, served by the unit itself over HTTPS: no host,
 * nothing cabled to the stream port. It loads the radio (our firmware set and
 * the unit's calibration, both on the unit), sets the band, the LO, the sample
 * rate, the gain and the filter, runs a stream that leaves the unit nowhere
 * (the pump without the driver's export), and makes of the ring what four A53
 * cores can:
 *
 *  - a spectrum and waterfall of the whole captured band: FFTs of the newest
 *    slices, a few every frame. It is a look now and then, not every sample.
 *  - one channel demodulated (AM, narrow and wide FM, USB, LSB) to audio in
 *    the browser. The down-converter reads every sample of the stream where
 *    the SoC can (webdsp.h; the statistics say how much it took, and count
 *    every gap), and says so where it cannot.
 *  - the GPS receiver's and the low-power radio's switches, the receiver's
 *    fix and satellites, and what firmware the radio says it runs.
 *
 * Receive only: every radio operation is a command to our firmware (webradio.h),
 * as from a host.
 *
 * Who is answered. Anyone on the network: the unit lives on its owner's LAN.
 * A browser's request from another site's page (its Origin another host) is
 * refused, so a page elsewhere cannot drive the radio through the owner's
 * browser. With --login every request that reads or changes anything also
 * wants the unit's token, in the cookie the login sets or as a bearer. The token, the TLS key and the self-signed
 * certificate are all derived from the unit's ssh host key (HMAC-SHA-256 under
 * a label each), so they are the unit's own, the same at every start and after
 * every update of the root, and nothing is written to flash for them: a write
 * at start-up would fail the storage check an update is confirmed by.
 * `w1700k-web --token` (over ssh) prints the token and the certificate's
 * fingerprint. A unit without a host key in its root gets ones made at random
 * for this run.
 *
 * Threads: the listener; one per connection (TLS is read and written by that
 * thread alone); the radio's worker, which runs every operation in turn; the
 * spectrum; the demodulator; the GPS reader; the statistics.
 */
#include "client.h"
#include <arpa/inet.h>
#include <linux/sock_diag.h>
#include <dirent.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdarg.h>
#include <sys/eventfd.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>

#include <mbedtls/base64.h>
#include <mbedtls/ctr_drbg.h>
#include <mbedtls/ecp.h>
#include <mbedtls/entropy.h>
#include <mbedtls/md.h>
#include <mbedtls/pk.h>
#include <mbedtls/sha1.h>
#include <mbedtls/sha256.h>
#include <mbedtls/ssl.h>
#include <mbedtls/x509_crt.h>
#include <psa/crypto.h>

#include "webdsp.h"
#include "webgps.h"
#include "webhttp.h"
#include "webradio.h"
#include "webtx.h"

#define STATE_FILE "/tmp/w1700k-state.json"
#define STREAM_OUT "/tmp/w1700k-stream.json"
#define STREAM_DONE "/tmp/w1700k-stream.done"
#define CLIENTS_MAX 12
#define CONNECTIONS_MAX 32
#define REPLY_MAX 20000U
#define AUDIO_BLOCK 1024U	/* samples a frame: 33 ms */
#define AUDIO_QUEUE 24U		/* frames a slow browser may have waiting before the oldest go */
#define TEXT_QUEUE 128U
#define PUMP_CPU 3
#define DEMOD_CPU 2
#define SPECTRUM_CPU 1
#define WEB_CPU 0		/* where the pages are served, and the last core to be asked for help */
#define DEMOD_LAG_SECONDS 0.15	/* further behind the radio than this, the demodulator skips ahead */
#define SLICE_BYTES 8192U

static struct {
	const char *device, *web, *bin, *host_key;
	int port;
} cfg = { "/dev/w1700k-sdr", "/usr/share/w1700k/web", "/usr/sbin", "/etc/dropbear/dropbear_ed25519_host_key", 443 };

static double now(void)
{
	struct timespec ts;

	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (double)ts.tv_sec + ts.tv_nsec / 1e9;
}

static void nap(double seconds)
{
	struct timespec ts = { (time_t)seconds, (long)((seconds - (double)(time_t)seconds) * 1e9) };

	nanosleep(&ts, NULL);
}

static void say(const char *fmt, ...)
{
	va_list ap;

	fputs("w1700k-web: ", stderr);
	va_start(ap, fmt);
	vfprintf(stderr, fmt, ap);
	va_end(ap);
	fputc('\n', stderr);
}

static void pin_to(int cpu)
{
	cpu_set_t set;

	CPU_ZERO(&set);
	if (cpu >= 0) {
		CPU_SET(cpu, &set);
	} else {	/* anything but the pump's and the two signal threads' */
		CPU_SET(0, &set);
		CPU_SET(1, &set);
	}
	sched_setaffinity(0, sizeof(set), &set);
}

/* ---- processes ---- */

/* Run argv to its end: its exit status (or -1), its output (both streams) in out. */
static int run_capture(char *const argv[], char *out, size_t size, int timeout_s)
{
	int fds[2], status = -1;
	size_t n = 0;
	double deadline = now() + timeout_s;
	pid_t pid;

	if (size)
		out[0] = 0;
	if (pipe2(fds, O_CLOEXEC))
		return -1;
	pid = fork();
	if (pid < 0) {
		close(fds[0]);
		close(fds[1]);
		return -1;
	}
	if (!pid) {
		int null = open("/dev/null", O_RDONLY);

		dup2(null, 0);
		dup2(fds[1], 1);
		dup2(fds[1], 2);
		execv(argv[0], argv);
		_exit(127);
	}
	close(fds[1]);
	for (;;) {
		struct pollfd p = { fds[0], POLLIN, 0 };
		double left = deadline - now();
		ssize_t got;
		char scrap[256];

		if (left <= 0) {
			kill(pid, SIGKILL);
			break;
		}
		if (poll(&p, 1, (int)(left * 1000) + 1) <= 0)
			continue;
		got = read(fds[0], n + 1 < size ? out + n : scrap, n + 1 < size ? size - 1 - n : sizeof(scrap));
		if (got <= 0)
			break;
		if (n + 1 < size) {
			n += (size_t)got;
			out[n] = 0;
		}
	}
	close(fds[0]);
	if (waitpid(pid, &status, 0) < 0)
		return -1;
	return WIFEXITED(status) ? WEXITSTATUS(status) : -1;
}

/* The last line of a program's output that says anything: what it failed with. */
static const char *last_line(char *text)
{
	char *end = text + strlen(text), *line;

	while (end > text && (end[-1] == '\n' || end[-1] == '\r' || end[-1] == ' '))
		*--end = 0;
	line = strrchr(text, '\n');
	return line ? line + 1 : text;
}

/* A program with its input and output on pipes (the serial links). */
struct piped {
	pid_t pid;
	int in, out;	/* we write in, read out */
};

static int piped_start(struct piped *p, char *const argv[])
{
	int to[2], from[2];

	p->pid = -1;
	if (pipe2(to, O_CLOEXEC))
		return -1;
	if (pipe2(from, O_CLOEXEC)) {
		close(to[0]);
		close(to[1]);
		return -1;
	}
	p->pid = fork();
	if (p->pid < 0) {
		close(to[0]); close(to[1]); close(from[0]); close(from[1]);
		return -1;
	}
	if (!p->pid) {
		int null = open("/dev/null", O_WRONLY);

		dup2(to[0], 0);
		dup2(from[1], 1);
		dup2(null, 2);
		execv(argv[0], argv);
		_exit(127);
	}
	close(to[0]);
	close(from[1]);
	p->in = to[1];
	p->out = from[0];
	return 0;
}

static void piped_stop(struct piped *p)
{
	if (p->pid <= 0)
		return;
	close(p->in);		/* the link ends when its input does */
	close(p->out);
	kill(p->pid, SIGTERM);
	waitpid(p->pid, NULL, 0);
	p->pid = -1;
}

/* ---- the device and its ring ---- */

static int dev_fd = -1;
static pthread_mutex_t dev_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_rwlock_t ring_lock = PTHREAD_RWLOCK_INITIALIZER;
static struct {
	struct w1700k_sdr_stream_ring *h;
	size_t len;
	uint32_t slices, slice_bytes, header_bytes;
} ring;

static void ring_unmap(void)
{
	pthread_rwlock_wrlock(&ring_lock);
	if (ring.h)
		munmap(ring.h, ring.len);
	ring.h = NULL;
	pthread_rwlock_unlock(&ring_lock);
}

static void dev_close(void)
{
	pthread_mutex_lock(&dev_lock);
	if (dev_fd >= 0)
		close(dev_fd);
	dev_fd = -1;
	pthread_mutex_unlock(&dev_lock);
}

static int dev_open(void)
{
	pthread_mutex_lock(&dev_lock);
	if (dev_fd < 0)
		dev_fd = client_open(cfg.device, O_RDWR, W1700K_SDR_CAP_CTL);
	pthread_mutex_unlock(&dev_lock);
	return dev_fd < 0 ? -1 : 0;
}

/* The ring's geometry (no stream may be running: the call takes the device), then its mapping. */
static int ring_map(char *err, size_t len)
{
	struct w1700k_sdr_stream_rx req;
	void *map;

	memset(&req, 0, sizeof(req));
	if (dev_open() || ioctl(dev_fd, W1700K_SDR_STREAM_RX, &req) < 0) {
		snprintf(err, len, "the stream ring's geometry: %s", strerror(errno));
		return -1;
	}
	if (req.slice_bytes != SLICE_BYTES || !req.slices) {
		snprintf(err, len, "a ring of %u-byte slices is not one this reads", req.slice_bytes);
		return -1;
	}
	pthread_rwlock_wrlock(&ring_lock);
	ring.len = (size_t)req.header_bytes + (size_t)req.slices * req.slice_bytes;
	map = mmap(NULL, ring.len, PROT_READ, MAP_SHARED, dev_fd, 0);
	if (map == MAP_FAILED) {
		snprintf(err, len, "mapping the stream ring: %s", strerror(errno));
		pthread_rwlock_unlock(&ring_lock);
		return -1;
	}
	ring.h = map;
	ring.slices = req.slices;
	ring.slice_bytes = req.slice_bytes;
	ring.header_bytes = req.header_bytes;
	pthread_rwlock_unlock(&ring_lock);
	return 0;
}

static inline uint64_t ring_completed(void)
{
	return __atomic_load_n(&ring.h->completed, __ATOMIC_ACQUIRE);
}

static inline const uint16_t *ring_slice(uint64_t seq)
{
	return (const uint16_t *)((const uint8_t *)ring.h + ring.header_bytes +
				  (size_t)(seq % ring.slices) * ring.slice_bytes);
}

/* Whether completion seq is a whole slice of samples (not an event, not a reply). */
static inline int ring_full(uint64_t seq)
{
	return ((ring.h->ctrl[seq % ring.slices] >> 16) & 0x3fff) == SLICE_BYTES;
}

/* ---- the radio: one worker runs every operation ---- */

static struct wr R;
static pid_t pump_pid = -1;
static pthread_mutex_t state_lock = PTHREAD_MUTEX_INITIALIZER;
static char state_text[4096] = "null";
static struct live {
	int streaming, band;
	int64_t lo_hz;
	uint32_t rate;
	unsigned gen;
} live;

static void broadcast_text(const char *text, int kind_filter);
static void event(const char *fmt, ...);

static int io_ctl(void *ctx, const uint32_t (*writes)[2], unsigned nw, uint32_t raddr, unsigned nr, uint32_t *out,
		  int *via_pump, unsigned timeout_ms, char *why, size_t why_len)
{
	struct w1700k_sdr_ctl c;
	unsigned i;
	int rc;

	(void)ctx;
	memset(&c, 0, sizeof(c));
	c.count = nw;
	c.read_count = nr;
	c.read_address = raddr;
	c.timeout_ms = timeout_ms;
	for (i = 0; i < nw; i++) {
		c.address[i] = writes[i][0];
		c.value[i] = writes[i][1];
	}
	if (dev_open()) {
		snprintf(why, why_len, "the radio driver's device is not there");
		return -1;
	}
	rc = ioctl(dev_fd, W1700K_SDR_CTL, &c);
	if (rc < 0) {
		snprintf(why, why_len, "%s", strerror(errno));
		return errno == ETIMEDOUT ? -2 : -1;
	}
	for (i = 0; i < nr; i++)
		out[i] = c.read[i];
	*via_pump = (int)c.via_pump;
	return 0;
}

static void io_sleep(void *ctx, unsigned ms)
{
	(void)ctx;
	nap(ms / 1e3);
}

static double io_now(void *ctx)
{
	(void)ctx;
	return now();
}

static int hook_firmware(void *ctx, char *err, size_t len)
{
	char path[160], out[4096];
	char *argv[] = { path, NULL };

	(void)ctx;
	/* The driver is replaced: nothing of ours may hold it. */
	ring_unmap();
	dev_close();
	snprintf(path, sizeof(path), "%s/w1700k-firmware-load", cfg.bin);
	if (run_capture(argv, out, sizeof(out), 240)) {
		snprintf(err, len, "%s", last_line(out));
		return -1;
	}
	return ring_map(err, len);
}

static int hook_eeprom(void *ctx, uint8_t *image, char *err, size_t len)
{
	static uint8_t file[WR_EEPROM_FILE_BYTES];
	char line[128], name[64], path[32];
	FILE *mtd = fopen("/proc/mtd", "r");
	int number = -1, n, fd;
	ssize_t got;

	(void)ctx;
	while (mtd && fgets(line, sizeof(line), mtd))
		if (sscanf(line, "mtd%d: %*x %*x \"%63[^\"]\"", &n, name) == 2 && !strcmp(name, "calibration"))
			number = n;
	if (mtd)
		fclose(mtd);
	if (number < 0) {
		snprintf(err, len, "this unit has no calibration partition");
		return -1;
	}
	/* 16 KiB at 0x5000 of it (init/initkit/backup.py EEPROM_OFFSET), read-only */
	snprintf(path, sizeof(path), "/dev/mtd%dro", number);
	fd = open(path, O_RDONLY | O_CLOEXEC);
	got = fd < 0 ? -1 : pread(fd, file, sizeof(file), 0x5000);
	if (fd >= 0)
		close(fd);
	if (got != (ssize_t)sizeof(file)) {
		snprintf(err, len, "cannot read the calibration from %s", path);
		return -1;
	}
	if (wr_eeprom_check(&R, file, sizeof(file))) {
		snprintf(err, len, "%s", R.err);
		return -1;
	}
	memcpy(image, file, WR_EEPROM_BYTES);
	return 0;
}

/* The pump, with no export: the stream is for this program's readers of the ring alone. */
static int hook_pump_start(void *ctx, char *err, size_t len)
{
	char path[160], go_addr[16], go[16], stop[16], cpu[8];
	char *argv[] = { path, (char *)cfg.device, "--seconds", "604800", "--idle-ms", "300",
			 "--stop", go_addr, stop, "--threads", "0", "--go", go_addr, go, "--cpu", cpu, NULL };

	(void)ctx;
	snprintf(path, sizeof(path), "%s/mt7996-stream", cfg.bin);
	snprintf(go_addr, sizeof(go_addr), "0x%08x", WR_GO_ADDR);
	snprintf(go, sizeof(go), "0x%08x", WR_GO_MAGIC);
	snprintf(stop, sizeof(stop), "0x%08x", WR_STOP_MAGIC);
	snprintf(cpu, sizeof(cpu), "%d", PUMP_CPU);
	unlink(STREAM_DONE);
	pump_pid = fork();
	if (pump_pid < 0) {
		snprintf(err, len, "cannot start the pump: %s", strerror(errno));
		return -1;
	}
	if (!pump_pid) {
		int out = open(STREAM_OUT, O_WRONLY | O_CREAT | O_TRUNC, 0644), null = open("/dev/null", O_RDONLY);

		dup2(null, 0);
		dup2(out, 1);
		dup2(out, 2);
		execv(argv[0], argv);
		_exit(127);
	}
	return 0;
}

static int hook_pump_finished(void *ctx)
{
	(void)ctx;
	if (pump_pid <= 0)
		return 1;
	if (waitpid(pump_pid, NULL, WNOHANG) == pump_pid) {
		pump_pid = -1;
		return 1;
	}
	return 0;
}

static int hook_pump_stop(void *ctx, char *err, size_t len)
{
	double deadline = now() + 30;

	if (pump_pid > 0)
		kill(pump_pid, SIGINT);
	while (!hook_pump_finished(ctx)) {
		if (now() > deadline) {
			kill(pump_pid, SIGKILL);
			waitpid(pump_pid, NULL, 0);
			pump_pid = -1;
			snprintf(err, len, "the stream did not wind down in 30 s");
			return -1;
		}
		nap(0.05);
	}
	return 0;
}

static void hook_progress(void *ctx, const char *text, double fraction)
{
	(void)ctx;
	event("{\"event\":\"progress\",\"text\":\"%s\",\"fraction\":%.2f}", text, fraction);
}

/* The state is other than it was: the record the LED and a host read, and every page. */
static void hook_changed(void *ctx)
{
	static char record[4096], state[4096], json[4096 + 64];
	struct wr_text t = { state, sizeof(state), 0 };
	int n = wr_state_record(&R, record, sizeof(record)), fd;

	(void)ctx;
	if (n > 0) {
		fd = open(STATE_FILE ".part", O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
		if (fd >= 0) {
			if (write(fd, record, (size_t)n) == n)
				rename(STATE_FILE ".part", STATE_FILE);
			close(fd);
		}
	}
	wr_state_json(&R, &t);
	snprintf(json, sizeof(json), "{\"event\":\"state\",\"state\":%s}", state);
	pthread_mutex_lock(&state_lock);
	memcpy(state_text, state, sizeof(state_text));
	live.streaming = R.streaming && !R.busy[0];
	live.band = R.band;
	live.lo_hz = R.b[R.band].lo_hz;
	live.rate = R.b[R.band].sample_rate;
	live.gen++;
	pthread_mutex_unlock(&state_lock);
	broadcast_text(json, 0);
}

/* ---- what the signal threads are asked for ---- */

static pthread_mutex_t dsp_lock = PTHREAD_MUTEX_INITIALIZER;
static struct dsp_cfg {
	unsigned fft, fps;
	int demod_on, mode;
	double hz, bandwidth;
	unsigned gen;
	int zoom;	/* the spectrum is the demodulator's channel, 625 kHz around it, not the band */
} dsp = { 4096, 15, 0, WEBDSP_NFM, 0, 0, 0, 0 };

/* A thread's own time on a core, exactly (the scheduler's sum). /proc/stat is no measure of
 * these threads: it samples at the tick, and a thread that the tick itself wakes for a short
 * burst is never the one found running. */
static double thread_cpu(void)
{
	struct timespec ts;

	clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
	return (double)ts.tv_sec + ts.tv_nsec / 1e9;
}

static struct {
	/* the spectrum */
	double fps, fft_ms, spectrum_cpu;
	unsigned blocks;
	/* the demodulator */
	uint64_t slices, skipped, gaps;
	double cpu, mix_cpu, realtime, lag_ms, level_db, tuned_hz;
	int running;
} stats;
static pthread_mutex_t stats_lock = PTHREAD_MUTEX_INITIALIZER;

/* ---- the pages that are open: WebSocket clients and what waits to be sent to each ---- */

enum { K_TEXT, K_SPECTRUM, K_AUDIO };

struct msg {
	struct msg *next;
	int kind;
	size_t len;
	uint8_t data[];
};

struct client {
	int used, efd;
	unsigned gen;
	pthread_mutex_t lock;
	struct msg *head, *tail;
	unsigned texts, audios;
	int want_spectrum, want_audio, want_gps;
	uint64_t dropped;
};

static struct client clients[CLIENTS_MAX];
static pthread_mutex_t clients_lock = PTHREAD_MUTEX_INITIALIZER;

static void client_drop_kind(struct client *c, int kind)
{
	struct msg **at = &c->head, *m;

	while ((m = *at)) {
		if (m->kind == kind) {
			*at = m->next;
			free(m);
			c->dropped++;
			if (kind == K_AUDIO)
				c->audios--;
			else if (kind == K_TEXT)
				c->texts--;
			if (kind != K_SPECTRUM)
				break;	/* the oldest one only */
		} else {
			at = &m->next;
		}
	}
	c->tail = NULL;
	for (m = c->head; m; m = m->next)
		c->tail = m;
}

/* One WebSocket frame of the two parts for client c (clients_lock held). */
static void client_queue(struct client *c, int kind, int opcode, const void *a, size_t alen, const void *b, size_t blen)
{
	uint8_t head[WH_WS_HEAD_MAX];
	size_t hlen = wh_ws_head(head, opcode, alen + blen);
	struct msg *m = malloc(sizeof(*m) + hlen + alen + blen);
	uint64_t one = 1;

	if (!m)
		return;
	m->next = NULL;
	m->kind = kind;
	m->len = hlen + alen + blen;
	memcpy(m->data, head, hlen);
	memcpy(m->data + hlen, a, alen);
	if (blen)
		memcpy(m->data + hlen + alen, b, blen);
	pthread_mutex_lock(&c->lock);
	if (kind == K_SPECTRUM)
		client_drop_kind(c, K_SPECTRUM);	/* only the newest is worth sending */
	else if (kind == K_AUDIO && c->audios >= AUDIO_QUEUE)
		client_drop_kind(c, K_AUDIO);
	else if (kind == K_TEXT && c->texts >= TEXT_QUEUE)
		client_drop_kind(c, K_TEXT);
	if (c->tail)
		c->tail->next = m;
	else
		c->head = m;
	c->tail = m;
	c->audios += kind == K_AUDIO;
	c->texts += kind == K_TEXT;
	pthread_mutex_unlock(&c->lock);
	if (write(c->efd, &one, sizeof(one)) < 0) {
	}
}

static void broadcast(int kind, int opcode, const void *a, size_t alen, const void *b, size_t blen)
{
	int i;

	pthread_mutex_lock(&clients_lock);
	for (i = 0; i < CLIENTS_MAX; i++) {
		struct client *c = &clients[i];

		if (!c->used || (kind == K_SPECTRUM && !c->want_spectrum) || (kind == K_AUDIO && !c->want_audio))
			continue;
		client_queue(c, kind, opcode, a, alen, b, blen);
	}
	pthread_mutex_unlock(&clients_lock);
}

/* kind_filter 1: only to pages that watch the GPS receiver. */
static void broadcast_text(const char *text, int kind_filter)
{
	int i;

	pthread_mutex_lock(&clients_lock);
	for (i = 0; i < CLIENTS_MAX; i++)
		if (clients[i].used && (!kind_filter || clients[i].want_gps))
			client_queue(&clients[i], K_TEXT, WH_WS_TEXT, text, strlen(text), NULL, 0);
	pthread_mutex_unlock(&clients_lock);
}

static void event(const char *fmt, ...)
{
	char text[512];
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(text, sizeof(text), fmt, ap);
	va_end(ap);
	broadcast_text(text, 0);
}

static int wanted(int which)
{
	int i, n = 0;

	pthread_mutex_lock(&clients_lock);
	for (i = 0; i < CLIENTS_MAX; i++)
		if (clients[i].used)
			n += which == K_SPECTRUM ? clients[i].want_spectrum
			   : which == K_AUDIO ? clients[i].want_audio : clients[i].want_gps;
	pthread_mutex_unlock(&clients_lock);
	return n;
}

/* ---- the spectrum ---- */

struct spectrum_head {		/* little-endian, 32 bytes, then `bins` mean bytes and `bins` peak bytes */
	uint8_t type, flags;
	uint16_t reserved;
	uint32_t seq;
	double center_hz;
	uint32_t sample_rate;
	uint16_t bins, blocks;
	uint32_t reserved2;
	float db_floor;
};

static void *spectrum_thread(void *arg)
{
	static uint8_t bytes[2 * 16384];
	static uint16_t joined[2 * 16384];
	struct webdsp_spectrum s;
	struct spectrum_head head;
	unsigned fft = 0, per_frame = 4, done = 0, seq = 0, sent = 0;
	double frame_start = now(), took = 0.001, rate_since = now(), cpu_since = 0;

	(void)arg;
	pin_to(SPECTRUM_CPU);
	memset(&s, 0, sizeof(s));
	for (;;) {
		struct dsp_cfg want;
		struct live at;
		double t0, period, tick;
		unsigned need, i;
		uint64_t c;
		int ok = 0;

		pthread_mutex_lock(&dsp_lock);
		want = dsp;
		pthread_mutex_unlock(&dsp_lock);
		pthread_mutex_lock(&state_lock);
		at = live;
		pthread_mutex_unlock(&state_lock);
		if (!at.streaming || !wanted(K_SPECTRUM) || want.zoom) {	/* zoomed: the demodulator's */
			nap(0.1);
			frame_start = now();
			done = 0;
			continue;
		}
		if (want.fft != fft) {
			webdsp_spectrum_free(&s);
			if (webdsp_spectrum_init(&s, want.fft)) {
				nap(1);
				continue;
			}
			fft = want.fft;
			done = 0;
		}
		period = 1.0 / want.fps;
		need = fft / WEBDSP_SLICE_SAMPLES ? fft / WEBDSP_SLICE_SAMPLES : 1;
		t0 = now();
		pthread_rwlock_rdlock(&ring_lock);
		if (ring.h) {
			c = ring_completed();
			if (c > need + 2) {
				uint64_t first = c - need - 1;

				ok = 1;
				for (i = 0; i < need; i++)
					ok = ok && ring_full(first + i);
				if (ok && (first % ring.slices) + need <= ring.slices) {
					webdsp_spectrum_add(&s, ring_slice(first));	/* in place */
				} else if (ok) {
					for (i = 0; i < need; i++)
						memcpy(joined + i * (SLICE_BYTES / 2), ring_slice(first + i), SLICE_BYTES);
					webdsp_spectrum_add(&s, joined);
				}
			}
		}
		pthread_rwlock_unlock(&ring_lock);
		if (ok) {
			took = 0.9 * took + 0.1 * (now() - t0);
			done++;
		}
		if (now() - frame_start >= period) {
			if (s.blocks) {
				memset(&head, 0, sizeof(head));
				head.type = 1;
				head.flags = 1;
				head.seq = seq++;
				head.center_hz = (double)at.lo_hz;
				head.sample_rate = at.rate;
				head.bins = (uint16_t)fft;
				head.blocks = (uint16_t)webdsp_spectrum_take(&s, bytes, bytes + fft);
				head.db_floor = WEBDSP_DB_FLOOR;
				broadcast(K_SPECTRUM, WH_WS_BINARY, &head, sizeof(head), bytes, 2 * (size_t)fft);
				sent++;
			}
			/* as many transforms a frame as a third of this thread's time buys, at most 64 */
			per_frame = (unsigned)(period * 0.33 / (took > 1e-5 ? took : 1e-5));
			per_frame = per_frame < 1 ? 1 : per_frame > 64 ? 64 : per_frame;
			if (now() - rate_since >= 1.0) {
				pthread_mutex_lock(&stats_lock);
				stats.fps = sent / (now() - rate_since);
				stats.spectrum_cpu = (thread_cpu() - cpu_since) / (now() - rate_since);
				stats.fft_ms = took * 1e3;
				stats.blocks = per_frame;
				pthread_mutex_unlock(&stats_lock);
				sent = 0;
				cpu_since = thread_cpu();
				rate_since = now();
			}
			frame_start += period;
			if (now() - frame_start > period)
				frame_start = now();
			done = 0;
		}
		/* the frame's transforms spread over it, so that a frame is many looks at the band */
		tick = period / per_frame - (now() - t0);
		if (done >= per_frame)
			tick = frame_start + period - now();
		if (tick > 0)
			nap(tick);
	}
	return NULL;
}

/* ---- the demodulator ---- */

struct audio_head {		/* little-endian, 16 bytes, then `samples` int16 at WEBDSP_AUDIO_HZ */
	uint8_t type, mode;
	uint16_t samples;
	uint32_t seq;
	uint32_t gaps;		/* gaps in the samples so far: audio either side of one is not contiguous */
	float level_db;
};

/* The mixer's work on a batch of slices is shared with helper threads at the higher rates: one
 * above DEMOD_ONE_THREAD_HZ, two above DEMOD_TWO_THREADS_HZ. A block's sums do not depend on its
 * neighbours' (webdsp.h), so each thread takes every second or third slice of the batch, and the
 * demodulator's own thread then joins them in order. One A53 core mixes 120 to 150 Msps of
 * samples that are in its cache (--bench), and fewer of the ring's, which are not. */
#define DEMOD_BATCH 512U
#define DEMOD_BLOCKS_MAX (WEBDSP_SLICE_SAMPLES / 64)
#define DEMOD_ONE_THREAD_HZ 80000000U
#define DEMOD_TWO_THREADS_HZ 160000000U
#define MIX_HELPERS 2

static struct {
	pthread_mutex_t lock;
	pthread_cond_t go, done;
	const struct webdsp_ddc *ddc;
	uint64_t first;
	unsigned count, posted, helpers, pending;
	double cpu[MIX_HELPERS];	/* each helper's time so far */
	uint8_t full[DEMOD_BATCH];
	float sums[DEMOD_BATCH][DEMOD_BLOCKS_MAX][DDC_SEGS][2];
} mix = { .lock = PTHREAD_MUTEX_INITIALIZER, .go = PTHREAD_COND_INITIALIZER, .done = PTHREAD_COND_INITIALIZER };

/* The slices of the batch whose index is `parity` modulo `stride`. */
static void mix_slices(unsigned parity, unsigned stride)
{
	static __thread int32_t box[2][DDC_GROUPS_MAX];
	unsigned i, b, r = mix.ddc->r;

	for (i = parity; i < mix.count; i += stride) {
		const uint16_t *words = ring_slice(mix.first + i);

		if (!mix.full[i])
			continue;
		for (b = 0; b < WEBDSP_SLICE_SAMPLES / r; b++)
			webdsp_ddc_sums(mix.ddc, words + 2 * b * r, box, mix.sums[i][b]);
	}
}

static void *mix_thread(void *arg)
{
	unsigned seen = 0, me = (unsigned)(uintptr_t)arg, helpers;
	static const int cpus[MIX_HELPERS] = { SPECTRUM_CPU, WEB_CPU };

	pin_to(cpus[me]);
	for (;;) {
		pthread_mutex_lock(&mix.lock);
		while (mix.posted == seen || me >= mix.helpers) {
			seen = mix.posted;
			pthread_cond_wait(&mix.go, &mix.lock);
		}
		seen = mix.posted;
		helpers = mix.helpers;
		pthread_mutex_unlock(&mix.lock);
		mix_slices(me + 1, helpers + 1);
		pthread_mutex_lock(&mix.lock);
		mix.cpu[me] = thread_cpu();
		if (!--mix.pending)
			pthread_cond_signal(&mix.done);
		pthread_mutex_unlock(&mix.lock);
	}
	return NULL;
}

#define ZOOM_FFT 4096U		/* the zoomed spectrum: 625 kHz in bins of 153 Hz */

static void *demod_thread(void *arg)
{
	static float iq[2 * DEMOD_BLOCKS_MAX];
	static int16_t audio[AUDIO_BLOCK + 64];
	static float zbuf[2 * ZOOM_FFT];
	static uint8_t zbytes[2 * ZOOM_FFT];
	struct webdsp_spectrum zs;
	struct spectrum_head zhead;
	unsigned zfill = 0, zseq = 0, zready = 0;
	double zcentre = 0, zframe = now();
	struct webdsp_ddc ddc;
	struct webdsp_demod dem;
	struct audio_head head;
	unsigned have = 0, dsp_gen = ~0U, live_gen = ~0U, filled = 0, seq = 0;
	uint64_t next = 0, slices = 0, skipped = 0, gaps = 0, mark_slices = 0, mark_skipped = 0;
	double mark = now(), mark_cpu = thread_cpu(), mark_mix = 0, lag = 0, tuned = 0;
	int running = 0;

	(void)arg;
	pin_to(DEMOD_CPU);
	memset(&ddc, 0, sizeof(ddc));
	memset(&dem, 0, sizeof(dem));
	zready = !webdsp_spectrum_init(&zs, ZOOM_FFT);
	for (;;) {
		struct dsp_cfg want;
		struct live at;
		uint64_t c, limit;
		unsigned n, made;
		int listen, zoom;

		pthread_mutex_lock(&dsp_lock);
		want = dsp;
		pthread_mutex_unlock(&dsp_lock);
		pthread_mutex_lock(&state_lock);
		at = live;
		pthread_mutex_unlock(&state_lock);
		listen = want.demod_on && wanted(K_AUDIO);
		zoom = want.zoom && zready && wanted(K_SPECTRUM);
		if (!at.streaming || (!listen && !zoom)) {
			if (running) {
				running = 0;
				pthread_mutex_lock(&stats_lock);
				stats.running = 0;
				pthread_mutex_unlock(&stats_lock);
			}
			have = 0;
			nap(0.05);
			continue;
		}
		if (!have || want.gen != dsp_gen || at.gen != live_gen) {
			unsigned r = at.rate / DDC_OUT_HZ;
			double offset = want.hz - (double)at.lo_hz, grid;
			int k;

			dsp_gen = want.gen;
			live_gen = at.gen;
			if (have) {
				webdsp_ddc_free(&ddc);
				webdsp_demod_free(&dem);
				have = 0;
			}
			if (fabs(offset) > at.rate * 0.48) {	/* outside the captured band: nothing to hear */
				nap(0.05);
				continue;
			}
			grid = webdsp_ddc_grid(at.rate, r, offset, &k);
			if (webdsp_ddc_init(&ddc, r, k) || webdsp_demod_init(&dem, want.mode, want.bandwidth, offset - grid)) {
				nap(1);
				continue;
			}
			have = 1;
			running = 1;
			tuned = (double)at.lo_hz + offset;
			zcentre = (double)at.lo_hz + grid;	/* the down-converter's own centre */
			zfill = 0;
			filled = 0;
			next = 0;
			/* the counts are this channel's, from here */
			slices = skipped = gaps = mark_slices = mark_skipped = 0;
		}
		pthread_rwlock_rdlock(&ring_lock);
		if (!ring.h) {
			pthread_rwlock_unlock(&ring_lock);
			nap(0.05);
			continue;
		}
		c = ring_completed();
		limit = (uint64_t)(DEMOD_LAG_SECONDS * at.rate / WEBDSP_SLICE_SAMPLES);
		if (!next || next > c) {
			next = c;
		} else if (c - next > limit) {
			/* It has fallen behind the radio: the samples between are passed over, and the
			 * audio either side of here is not contiguous. */
			skipped += c - next - 2;
			next = c - 2;
			gaps++;
			webdsp_ddc_reset(&ddc);
			webdsp_demod_gap(&dem);
		}
		lag = (double)(c - next) * WEBDSP_SLICE_SAMPLES / at.rate;
		mix.ddc = &ddc;
		mix.first = next;
		mix.count = c - next > DEMOD_BATCH ? DEMOD_BATCH : (unsigned)(c - next);
		for (n = 0; n < mix.count; n++)
			mix.full[n] = (uint8_t)ring_full(next + n);	/* else an event or a reply, not samples */
		if (at.rate > DEMOD_ONE_THREAD_HZ && mix.count > MIX_HELPERS) {
			unsigned helpers = at.rate > DEMOD_TWO_THREADS_HZ ? 2 : 1;

			pthread_mutex_lock(&mix.lock);
			mix.helpers = mix.pending = helpers;
			mix.posted++;
			pthread_cond_broadcast(&mix.go);
			pthread_mutex_unlock(&mix.lock);
			mix_slices(0, helpers + 1);
			pthread_mutex_lock(&mix.lock);
			while (mix.pending)
				pthread_cond_wait(&mix.done, &mix.lock);
			pthread_mutex_unlock(&mix.lock);
		} else {
			mix_slices(0, 1);
		}
		for (n = 0; n < mix.count; n++, next++) {
			unsigned blk;

			if (!mix.full[n])
				continue;
			for (blk = 0, made = 0; blk < WEBDSP_SLICE_SAMPLES / ddc.r; blk++)
				made += (unsigned)webdsp_ddc_step(&ddc, mix.sums[n][blk], iq + 2 * made);
			if (zoom) {	/* the channel's 625 kHz, a transform every ZOOM_FFT samples */
				unsigned k = 0;

				while (k < made) {
					unsigned take = made - k < ZOOM_FFT - zfill ? made - k : ZOOM_FFT - zfill;

					memcpy(zbuf + 2 * zfill, iq + 2 * k, sizeof(float) * 2 * take);
					zfill += take;
					k += take;
					if (zfill == ZOOM_FFT) {
						webdsp_spectrum_add_iq(&zs, zbuf);
						zfill = 0;
					}
				}
			}
			if (listen)
				filled += webdsp_demod_push(&dem, iq, made, audio + filled);
			slices++;
			if (filled >= AUDIO_BLOCK) {
				memset(&head, 0, sizeof(head));
				head.type = 2;
				head.mode = (uint8_t)want.mode;
				head.samples = (uint16_t)filled;
				head.seq = seq++;
				head.gaps = (uint32_t)gaps;
				head.level_db = webdsp_demod_level(&dem);
				pthread_mutex_lock(&stats_lock);
				stats.level_db = head.level_db;
				pthread_mutex_unlock(&stats_lock);
				broadcast(K_AUDIO, WH_WS_BINARY, &head, sizeof(head), audio, filled * sizeof(int16_t));
				filled = 0;
			}
		}
		pthread_rwlock_unlock(&ring_lock);
		if (zoom && now() - zframe >= 1.0 / want.fps) {
			if (zs.blocks) {
				memset(&zhead, 0, sizeof(zhead));
				zhead.type = 1;
				zhead.flags = 3;	/* 2: zoomed */
				zhead.seq = zseq++;
				zhead.center_hz = zcentre;
				zhead.sample_rate = DDC_OUT_HZ;
				zhead.bins = ZOOM_FFT;
				zhead.blocks = (uint16_t)webdsp_spectrum_take(&zs, zbytes, zbytes + ZOOM_FFT);
				zhead.db_floor = WEBDSP_DB_FLOOR;
				broadcast(K_SPECTRUM, WH_WS_BINARY, &zhead, sizeof(zhead), zbytes, 2 * (size_t)ZOOM_FFT);
			}
			zframe = now();
		}
		if (now() - mark >= 1.0) {
			double cpu = thread_cpu(), t = now(), helper;
			uint64_t took = slices - mark_slices, lost = skipped - mark_skipped;

			pthread_mutex_lock(&mix.lock);
			helper = mix.cpu[0] + mix.cpu[1];
			pthread_mutex_unlock(&mix.lock);
			pthread_mutex_lock(&stats_lock);
			stats.slices = slices;
			stats.skipped = skipped;
			stats.gaps = gaps;
			stats.cpu = (cpu - mark_cpu) / (t - mark);
			stats.mix_cpu = (helper - mark_mix) / (t - mark);
			mark_mix = helper;
			stats.realtime = took + lost ? (double)took / (double)(took + lost) : 1;
			stats.lag_ms = lag * 1e3;
			stats.tuned_hz = tuned;
			stats.running = 1;
			pthread_mutex_unlock(&stats_lock);
			mark = t;
			mark_cpu = cpu;
			mark_slices = slices;
			mark_skipped = skipped;
		}
		if (next >= c)
			nap(0.001);
	}
	return NULL;
}

/* ---- the GPS receiver and the low-power radio ---- */

static pthread_mutex_t gps_lock = PTHREAD_MUTEX_INITIALIZER;
static struct wg_state gps;
static int gps_listening;
static char gps_note[160];

/* `w1700k-gps status` or `w1700k-efr32 status` as a JSON object of its key=value lines. */
static void part_status(const char *tool, struct wr_text *t)
{
	char path[160], out[1024], *line, *save;
	char *argv[] = { path, "status", NULL };
	int first = 1, rc;

	snprintf(path, sizeof(path), "%s/%s", cfg.bin, tool);
	rc = run_capture(argv, out, sizeof(out), 20);
	wr_put(t, "{");
	for (line = strtok_r(out, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
		char *eq = strchr(line, '=');

		if (!eq || strchr(line, ' ')) {
			if (rc || !eq) {	/* what it said instead: a board without the part, say */
				wr_put(t, "%s\"note\":", first ? "" : ",");
				wr_put_string(t, line);
				first = 0;
			}
			continue;
		}
		*eq = 0;
		wr_put(t, "%s", first ? "" : ",");
		wr_put_string(t, line);
		wr_put(t, ":");
		wr_put_string(t, eq + 1);
		first = 0;
	}
	wr_put(t, "}");
}

static int part_is(const char *tool, const char *key, const char *value)
{
	char json[1024], want[64];
	struct wr_text t = { json, sizeof(json), 0 };

	part_status(tool, &t);
	snprintf(want, sizeof(want), "\"%s\":\"%s\"", key, value);
	return strstr(json, want) != NULL;
}

static void gps_json(struct wr_text *t)
{
	unsigned i;

	pthread_mutex_lock(&gps_lock);
	wr_put(t, "{\"event\":\"gps\",\"listening\":%s,\"note\":", wr_tri(gps_listening));
	wr_put_string(t, gps_note);
	wr_put(t, ",\"fix\":\"%s\",\"quality\":%d,\"valid\":%s,\"sentences\":%u,\"bad\":%u,\"used\":%d,\"time\":\"%s\","
	       "\"date\":\"%s\",\"hdop\":%.2f,\"pdop\":%.2f,\"vdop\":%.2f,\"position\":", wg_fix_name(&gps), gps.quality,
	       wr_tri(gps.valid), gps.sentences, gps.bad, gps.used, gps.time, gps.date, gps.hdop, gps.pdop, gps.vdop);
	if (gps.have_position)
		wr_put(t, "{\"lat\":%.7f,\"lon\":%.7f,\"altitude_m\":%.1f,\"speed_kmh\":%.2f,\"course_deg\":%.1f}", gps.lat,
		       gps.lon, gps.altitude_m, gps.speed_kmh, gps.course_deg);
	else
		wr_put(t, "null");
	wr_put(t, ",\"satellites\":[");
	for (i = 0; i < gps.sat_count; i++)
		wr_put(t, "%s{\"system\":\"%c\",\"prn\":%u,\"elevation\":%u,\"azimuth\":%u,\"snr\":%d,\"used\":%s}",
		       i ? "," : "", gps.sats[i].system, gps.sats[i].prn, gps.sats[i].elevation, gps.sats[i].azimuth,
		       gps.sats[i].snr, wr_tri(gps.sats[i].used));
	wr_put(t, "]}");
	pthread_mutex_unlock(&gps_lock);
}

/* Reads the receiver while a page that is logged in watches it, and only then; what it said is
 * kept in memory for those pages and nowhere else. */
static void *gps_thread(void *arg)
{
	static char json[12000];
	char path[160], line[WG_LINE_MAX], buf[512];
	char *argv[] = { path, "link", NULL };
	struct piped link = { -1, -1, -1 };
	size_t have = 0;
	double last_sent = 0, last_heard = 0;

	(void)arg;
	pin_to(-1);
	snprintf(path, sizeof(path), "%s/w1700k-gps", cfg.bin);
	for (;;) {
		struct pollfd p;
		ssize_t got, i;

		if (!wanted(-1)) {
			if (link.pid > 0) {
				piped_stop(&link);
				pthread_mutex_lock(&gps_lock);
				memset(&gps, 0, sizeof(gps));	/* nobody watches: nothing is kept */
				gps_listening = 0;
				pthread_mutex_unlock(&gps_lock);
			}
			nap(0.5);
			continue;
		}
		if (link.pid <= 0) {
			const char *note = "";

			if (!part_is("w1700k-gps", "gps", "on"))
				note = "the receiver is switched off";
			else if (!part_is("w1700k-gps", "port", "on"))
				note = "the receiver's port is not there: it comes with the next start once the receiver is kept on";
			pthread_mutex_lock(&gps_lock);
			snprintf(gps_note, sizeof(gps_note), "%s", note);
			gps_listening = 0;
			pthread_mutex_unlock(&gps_lock);
			if (note[0] || piped_start(&link, argv)) {
				struct wr_text t = { json, sizeof(json), 0 };

				gps_json(&t);
				broadcast_text(json, 1);
				nap(3);
				continue;
			}
			have = 0;
			last_heard = now();
			pthread_mutex_lock(&gps_lock);
			memset(&gps, 0, sizeof(gps));
			gps_listening = 1;
			pthread_mutex_unlock(&gps_lock);
		}
		p.fd = link.out;
		p.events = POLLIN;
		got = poll(&p, 1, 500) > 0 ? read(link.out, buf, sizeof(buf)) : 0;
		if (got < 0 || (got == 0 && (p.revents & (POLLHUP | POLLERR))) || now() - last_heard > 10) {
			piped_stop(&link);	/* the link ended, or the receiver fell silent: start it again */
			nap(1);
			continue;
		}
		if (got > 0)
			last_heard = now();
		pthread_mutex_lock(&gps_lock);
		for (i = 0; i < got; i++) {
			if (buf[i] == '\n') {
				line[have] = 0;
				wg_line(&gps, line);
				have = 0;
			} else if (have + 1 < sizeof(line)) {
				line[have++] = buf[i];
			} else {
				have = 0;
				gps.bad++;
			}
		}
		pthread_mutex_unlock(&gps_lock);
		if (now() - last_sent >= 1.0) {
			struct wr_text t = { json, sizeof(json), 0 };

			gps_json(&t);
			broadcast_text(json, 1);
			last_sent = now();
		}
	}
	return NULL;
}

/* Ask the radio what it runs: BGAPI's system_hello, then system_get_version. JSON into t. */
static int efr32_identify(struct wr_text *t, char *err, size_t len)
{
	char path[160];
	char *argv[] = { path, "link", NULL };
	struct piped link;
	uint8_t command[4], buf[256];
	size_t have = 0;
	int step, rc = -1;
	struct wg_bg_version v;

	if (!part_is("w1700k-efr32", "efr32", "on")) {
		snprintf(err, len, "the radio is held in reset: nothing would answer");
		return -1;
	}
	if (!part_is("w1700k-efr32", "port", "on")) {
		snprintf(err, len, "the radio's port is not there: it comes with the next start once the radio is kept on");
		return -1;
	}
	snprintf(path, sizeof(path), "%s/w1700k-efr32", cfg.bin);
	if (piped_start(&link, argv)) {
		snprintf(err, len, "cannot open the radio's port");
		return -1;
	}
	snprintf(err, len, "the radio did not answer (other firmware, or another speed)");
	for (step = 0; step < 2; step++) {
		double deadline = now() + 1.5;
		int answered = 0;

		wg_bg_command(command, WG_BG_SYSTEM, step ? WG_BG_GET_VERSION : WG_BG_HELLO);
		if (write(link.in, command, sizeof(command)) != (ssize_t)sizeof(command))
			break;
		while (!answered && now() < deadline) {
			struct pollfd p = { link.out, POLLIN, 0 };
			const uint8_t *payload;
			size_t plen;
			int kind, cls, cmd, used;
			ssize_t got;

			if (poll(&p, 1, 100) <= 0)
				continue;
			got = read(link.out, buf + have, sizeof(buf) - have);
			if (got <= 0)
				break;
			have += (size_t)got;
			while ((used = wg_bg_message(buf, have, &kind, &cls, &cmd, &payload, &plen)) > 0) {
				if (kind == WG_BG_COMMAND && cls == WG_BG_SYSTEM &&
				    cmd == (step ? WG_BG_GET_VERSION : WG_BG_HELLO)) {
					answered = 1;
					if (step && !wg_bg_version(payload, plen, &v))
						rc = 0;
					else if (!step && !(plen == 2 && !payload[0] && !payload[1]))
						answered = -1;
				}
				memmove(buf, buf + used, have - (size_t)used);
				have -= (size_t)used;
			}
			if (used < 0) {
				snprintf(err, len, "what the radio sent is not BGAPI: other firmware, or another speed");
				answered = -1;
			}
		}
		if (answered != 1)
			break;
	}
	piped_stop(&link);
	if (rc)
		return -1;
	wr_put(t, "{\"firmware\":\"bgapi\",\"stack\":\"%u.%u.%u\",\"build\":%u,\"bootloader\":\"0x%08x\",\"hash\":\"0x%08x\"}",
	       v.major, v.minor, v.patch, v.build, v.bootloader, v.hash);
	return 0;
}

/* ---- requests ---- */

static char token[WH_TOKEN_CHARS + 1];
static int login_required;	/* --login: the token is asked for */

static void status_json(struct wr_text *t)
{
	struct dsp_cfg d;

	pthread_mutex_lock(&dsp_lock);
	d = dsp;
	pthread_mutex_unlock(&dsp_lock);
	pthread_mutex_lock(&state_lock);
	wr_put(t, "{\"radio\":%s", state_text);
	pthread_mutex_unlock(&state_lock);
	wr_put(t, ",\"spectrum\":{\"fft\":%u,\"fps\":%u,\"zoom\":%s,\"zoom_hz\":%u},\"demod\":{\"on\":%s,\"mode\":\"%s\",\"hz\":%.1f,\"bandwidth\":%.0f,"
	       "\"audio_hz\":%u}}", d.fft, d.fps, wr_tri(d.zoom), DDC_OUT_HZ, wr_tri(d.demod_on), webdsp_mode_name(d.mode), d.hz,
	       webdsp_mode_bandwidth(d.mode, d.bandwidth), WEBDSP_AUDIO_HZ);
}

static void reply_start(struct wr_text *t, const char *json, int ok)
{
	double id;

	wr_put(t, "{");
	if (wh_json_number(json, "id", &id) == 1)
		wr_put(t, "\"id\":%.0f,", id);
	wr_put(t, "\"ok\":%s", ok ? "true" : "false");
}

static void reply_error(struct wr_text *t, const char *json, const char *text)
{
	reply_start(t, json, 0);
	wr_put(t, ",\"error\":");
	wr_put_string(t, text);
	wr_put(t, "}");
}

static void reply_ok(struct wr_text *t, const char *json, const char *extra)
{
	reply_start(t, json, 1);
	if (extra)
		wr_put(t, ",%s", extra);
	wr_put(t, ",\"status\":");
	status_json(t);
	wr_put(t, "}");
}

/* What needs no radio and no waiting: the page's own settings. 1 when the request was one. */
static void tx_quick(const char *json, char *err, size_t len, const struct client *c);
static int tx_hopping(void);
static void tx_request_unkey(const char *why);

static int quick_command(const char *json, const char *op, struct client *c, struct wr_text *t)
{
	double v;
	int flag;
	char text[32];

	if (!strcmp(op, "status")) {
		reply_ok(t, json, NULL);
		return 1;
	}
	if (!strcmp(op, "watch")) {
		if (c) {
			pthread_mutex_lock(&clients_lock);
			if (wh_json_bool(json, "spectrum", &flag) == 1)
				c->want_spectrum = flag;
			if (wh_json_bool(json, "audio", &flag) == 1)
				c->want_audio = flag;
			if (wh_json_bool(json, "gps", &flag) == 1)
				c->want_gps = flag;
			pthread_mutex_unlock(&clients_lock);
		}
		reply_ok(t, json, NULL);
		return 1;
	}
	if (!strcmp(op, "spectrum")) {
		pthread_mutex_lock(&dsp_lock);
		if (wh_json_number(json, "fft", &v) == 1 && (v == 1024 || v == 2048 || v == 4096 || v == 8192))
			dsp.fft = (unsigned)v;
		if (wh_json_number(json, "fps", &v) == 1 && v >= 1 && v <= 30)
			dsp.fps = (unsigned)v;
		if (wh_json_bool(json, "zoom", &flag) == 1)
			dsp.zoom = flag;
		pthread_mutex_unlock(&dsp_lock);
		reply_ok(t, json, NULL);
		return 1;
	}
	if (!strcmp(op, "demod")) {
		int mode = -1;

		if (wh_json(json, "mode", text, sizeof(text)) == 's' && (mode = webdsp_mode_of(text)) < 0) {
			reply_error(t, json, "mode: am, nfm, wfm, usb or lsb");
			return 1;
		}
		pthread_mutex_lock(&dsp_lock);
		if (mode >= 0) {
			if (mode != dsp.mode)
				dsp.bandwidth = 0;	/* the new mode's usual, unless one is given */
			dsp.mode = mode;
		}
		if (wh_json_bool(json, "on", &flag) == 1)
			dsp.demod_on = flag;
		if (wh_json_number(json, "hz", &v) == 1)
			dsp.hz = v;
		if (wh_json_number(json, "bandwidth", &v) == 1)
			dsp.bandwidth = v;
		dsp.gen++;
		pthread_mutex_unlock(&dsp_lock);
		reply_ok(t, json, NULL);
		return 1;
	}
	if (!strcmp(op, "tx") && wh_json_bool(json, "on", &flag) == 1 && !flag) {
		if (tx_hopping()) {	/* the worker is busy hopping: stop it from here */
			tx_request_unkey("the page unkeyed");
			reply_ok(t, json, NULL);
			return 1;
		}
	}
	if (!strcmp(op, "txset") || !strcmp(op, "cw")) {
		char err[160] = "";

		tx_quick(json, err, sizeof(err), c);
		if (err[0])
			reply_error(t, json, err);
		else
			reply_ok(t, json, NULL);
		return 1;
	}
	if (!strcmp(op, "gps_data")) {
		static __thread char body[12000];
		struct wr_text g = { body, sizeof(body), 0 };

		gps_json(&g);
		reply_start(t, json, 1);
		wr_put(t, ",\"gps\":%s}", body);
		return 1;
	}
	return 0;
}

static int switch_part(const char *tool, const char *json, char *err, size_t len)
{
	char path[160], action[8], out[1024];
	char *argv[] = { path, action, NULL, NULL };
	int keep = 0;

	if (wh_json(json, "action", action, sizeof(action)) != 's' || (strcmp(action, "on") && strcmp(action, "off"))) {
		snprintf(err, len, "action: on or off");
		return -1;
	}
	if (wh_json_bool(json, "keep", &keep) == 1 && keep)
		argv[2] = "--keep";
	snprintf(path, sizeof(path), "%s/%s", cfg.bin, tool);
	if (run_capture(argv, out, sizeof(out), 60)) {
		snprintf(err, len, "%s", last_line(out));
		return -1;
	}
	return 0;
}

static void parts_json(struct wr_text *t)
{
	wr_put(t, "\"parts\":{\"gps\":");
	part_status("w1700k-gps", t);
	wr_put(t, ",\"efr32\":");
	part_status("w1700k-efr32", t);
	wr_put(t, "}");
}

/* ---- the transmitter (webtx.h): keyed by the worker, fed by its own thread ---- */

#define TX_SAVED_MAX 96U
#define TX_TARGET 1920U		/* samples kept ahead in the player's ring: 40 ms */
#define TX_NO_INPUT_S 3.0	/* a voice mode with no audio from the page this long unkeys */
#define TX_TIMEOUT_S 600.0	/* the longest a transmission lasts */

static struct {
	pthread_mutex_t lock;
	struct webtx m;
	int keyed, playing, band, chain, owner;
	unsigned pa, owner_gen;
	double power_db, keyed_at, last_input, timeout_s, peak_shown, mic_shown;
	uint32_t wr, fw_underruns, fw_late, fw_state;
	unsigned nsaved;
	struct { char kind; uint32_t addr, value; } saved[TX_SAVED_MAX];
	char why[200];
	int unkey_posted, checking, verified, tries;
	int restore_due;		/* a restore failed: the feeder tries again; no keying meanwhile */
	double restore_at;
	uint32_t unlock_was;		/* the guard's unlock word before keying, put back after */
	int unlock_set;
	double carrier_db, null_db;	/* full-scale carrier and what is left of the null, dBFS on the receiver */
	int hopping;			/* a wide HELL runs (tx_hop): the transmitting band's synthesizer hops */
	double hops_s, hop_lo, hop_hi;	/* its hops a second; the text's edges, Hz */
	int hop_hold;			/* the hops are HOLD programs (1), or full tunes (0) */
	int looping;			/* txloop: the player plays a test signal of its own, the feeder keeps off */
	uint32_t hop_status;		/* the last HOLD program's failure, 0 none */
	int streaming;			/* txstream: I/Q from the network, played by DSP core 0 (tx_stream) */
	double st_rate;			/* its sample rate */
	unsigned st_port;
	uint64_t st_rx, st_pushed, st_drops;	/* bytes taken in, bytes into the radio, datagrams the socket lost */
	uint32_t st_under, st_played;	/* samples played as the null for want of data; slots played */
	char st_from[48];		/* who sends */
} tx = { .lock = PTHREAD_MUTEX_INITIALIZER, .owner = -1, .chain = 1, .power_db = -10, .timeout_s = TX_TIMEOUT_S };

static int worker_client = -1;
static unsigned worker_gen;

static int tx_hopping(void)
{
	int h;

	pthread_mutex_lock(&tx.lock);
	h = tx.hopping || tx.streaming;	/* the worker is busy with either */
	pthread_mutex_unlock(&tx.lock);
	return h;
}

static int tx_io(const uint32_t (*w)[2], unsigned nw, uint32_t raddr, unsigned nr, uint32_t *out)
{
	char why[128];
	int via;

	return io_ctl(NULL, w, nw, raddr, nr, out, &via, 500, why, sizeof(why));
}

/* Where the transmission would put energy (webtx_span of t's mode at offset, from lo) against the
 * rules: NULL when it may go out, else why not. */
static const char *tx_check(const struct webtx *t, int64_t lo, double offset, char *err, size_t len)
{
	char ranges[400];
	double a, b, f = (double)lo + offset;
	int rc;

	webtx_span(t, offset, &a, &b);
	rc = webtx_allowed(WEBTX_RULES, (double)lo + a, (double)lo + b, ranges, sizeof(ranges));

	if (rc < 0) {
		snprintf(err, len, "the transmitter is off on this unit: " WEBTX_RULES
			 " lists the frequency ranges it may use, one \"LOW_HZ HIGH_HZ\" a line");
		return err;
	}
	if (rc) {
		snprintf(err, len, "%.6f MHz (the signal %.6f-%.6f MHz, the LO included) is outside the ranges "
			 WEBTX_RULES " allows: %s", f / 1e6, ((double)lo + a) / 1e6, ((double)lo + b) / 1e6,
			 ranges[0] ? ranges : "none");
		return err;
	}
	return NULL;
}

/* Run the ops of a program, n at most WR_CTL_MAX; 0 or -1 with the reason in err. */
static int tx_program(const uint32_t (*ops)[4], unsigned n, uint32_t *res, char *err, size_t len)
{
	uint32_t status = 0;

	if (wr_program(&R, ops, n, res, res ? n : 0, &status, 3.0)) {
		snprintf(err, len, "%s", R.err);
		return -1;
	}
	if (status) {
		snprintf(err, len, "the radio's program stopped at op %u: %s", status >> 8, wr_ctl_status_text(status & 0xff));
		return -1;
	}
	return 0;
}

/* What keying changed, kept in a file too: a web server that goes away while the chain is keyed
 * leaves it to the next one, which puts it back (tx_adopt). */
#define TX_SAVED_FILE "/run/w1700k-tx.saved"
#define WEB_PPM_FILE "/etc/w1700k/ppm"	/* the radio's crystal error, ppm: one number */
static void tx_save_file(void)
{
	FILE *f = fopen(TX_SAVED_FILE ".new", "w");
	unsigned j;

	if (!f)
		return;
	pthread_mutex_lock(&tx.lock);
	fprintf(f, "band %d chain %d\n", tx.band, tx.chain);
	for (j = 0; j < tx.nsaved; j++)
		fprintf(f, "%c %08x %08x\n", tx.saved[j].kind, tx.saved[j].addr, tx.saved[j].value);
	pthread_mutex_unlock(&tx.lock);
	if (fclose(f) == 0)
		rename(TX_SAVED_FILE ".new", TX_SAVED_FILE);
}

/* At start: a chain the last web server left keyed is taken as keyed, so the worker unkeys it. */
static int tx_adopt(void)
{
	FILE *f = fopen(TX_SAVED_FILE, "r");
	char kind;
	unsigned a, v;
	int band, chain;

	if (!f)
		return 0;
	if (fscanf(f, "band %d chain %d\n", &band, &chain) == 2) {
		pthread_mutex_lock(&tx.lock);
		tx.band = band;
		tx.chain = chain;
		tx.nsaved = 0;
		while (tx.nsaved < TX_SAVED_MAX && fscanf(f, " %c %x %x", &kind, &a, &v) == 3) {
			tx.saved[tx.nsaved].kind = kind;
			tx.saved[tx.nsaved].addr = a;
			tx.saved[tx.nsaved].value = v;
			tx.nsaved++;
		}
		tx.keyed = tx.nsaved > 0;
		tx.unkey_posted = 1;	/* the feeder leaves it alone */
		pthread_mutex_unlock(&tx.lock);
	}
	fclose(f);
	return tx.keyed;
}

/* Key the chain (worker only): what the recipe changes is read and kept, then written. */
static int tx_key(int band, int chain, unsigned pa, char *err, size_t len)
{
	struct webtx_write w[TX_SAVED_MAX + 8];
	uint32_t ops[WR_CTL_MAX][4], res[WR_CTL_MAX], cur[TX_SAVED_MAX], addr[TX_SAVED_MAX], u;
	char kind[TX_SAVED_MAX];
	unsigned n = webtx_recipe(band, chain, pa, w, TX_SAVED_MAX + 8), i, j, nr = 0, m = 0;
	uint32_t unlock[1][2] = { { TXP_UNLOCK, TXP_UNLOCK_TX } }, stop[1][2] = { { TXP_CTL, 0 } };

	if (n > TX_SAVED_MAX + 8)
		return snprintf(err, len, "the recipe is too long"), -1;
	for (i = 0; i < n; i++) {
		if (w[i].kind == 'd')
			continue;
		for (j = 0; j < nr; j++)
			if (addr[j] == w[i].addr && kind[j] == w[i].kind)
				break;
		if (j == nr) {
			if (nr == TX_SAVED_MAX)
				return snprintf(err, len, "the recipe touches too many words"), -1;
			addr[nr] = w[i].addr;
			kind[nr++] = w[i].kind;
		}
	}
	/* the guard's transmit refusals lifted (not the full unlock's, and not taken from it) */
	if (wr_read(&R, TXP_UNLOCK, 1, &u))
		return snprintf(err, len, "%s", R.err), -1;
	if (u != 0x4b4c4e55U && u != TXP_UNLOCK_TX) {
		if (wr_write(&R, (const uint32_t (*)[2])unlock, 1))
			return snprintf(err, len, "%s", R.err), -1;
		pthread_mutex_lock(&tx.lock);
		tx.unlock_was = u;	/* put back once the chain is */
		tx.unlock_set = 1;
		pthread_mutex_unlock(&tx.lock);
	}
	if (wr_write(&R, (const uint32_t (*)[2])stop, 1))
		return snprintf(err, len, "%s", R.err), -1;
	for (j = 0; j < nr; j++) {
		ops[j][0] = kind[j] == 'a' ? 7 : 3;
		ops[j][1] = addr[j];
		ops[j][2] = ops[j][3] = 0;
	}
	if (tx_program((const uint32_t (*)[4])ops, nr, res, err, len))
		return -1;
	memcpy(cur, res, sizeof(uint32_t) * nr);
	pthread_mutex_lock(&tx.lock);
	for (j = 0; j < nr; j++) {
		tx.saved[j].kind = kind[j];
		tx.saved[j].addr = addr[j];
		tx.saved[j].value = res[j];
	}
	tx.nsaved = nr;
	pthread_mutex_unlock(&tx.lock);
	tx_save_file();
	for (i = 0; i < n && m < WR_CTL_MAX; i++) {
		if (w[i].kind == 'd') {
			ops[m][0] = 4 | w[i].value << 12;
			ops[m][1] = ops[m][2] = ops[m][3] = 0;
			m++;
			continue;
		}
		for (j = 0; j < nr; j++)
			if (addr[j] == w[i].addr && kind[j] == w[i].kind)
				break;
		cur[j] = (cur[j] & ~w[i].mask) | (w[i].value & w[i].mask);
		ops[m][0] = w[i].kind == 'a' ? 6 : 1;
		ops[m][1] = w[i].addr;
		ops[m][2] = cur[j];
		ops[m][3] = 0;
		m++;
	}
	return tx_program((const uint32_t (*)[4])ops, m, NULL, err, len);
}

/* The chain back as it was (worker only): the player stopped, every word kept put back. */
static void tx_stream_halt(void);

static void tx_restore(void)
{
	uint32_t ops[WR_CTL_MAX][4], stop[1][2] = { { TXP_CTL, 0 } };
	char err[WR_ERR];
	unsigned j, m = 0;

	tx_io((const uint32_t (*)[2])stop, 1, 0, 0, NULL);
	tx_stream_halt();	/* DSP core 0's player too, which would write over the words put back */
	nap(0.005);	/* the player writes its null at its next sample and stops */
	pthread_mutex_lock(&tx.lock);
	for (j = tx.nsaved; j-- > 0 && m < WR_CTL_MAX; m++) {
		ops[m][0] = tx.saved[j].kind == 'a' ? 6 : 1;
		ops[m][1] = tx.saved[j].addr;
		ops[m][2] = tx.saved[j].value;
		ops[m][3] = 0;
	}
	if (tx.unlock_set && m < WR_CTL_MAX) {
		ops[m][0] = 1;
		ops[m][1] = TXP_UNLOCK;
		ops[m][2] = tx.unlock_was;
		ops[m][3] = 0;
		m++;
	}
	pthread_mutex_unlock(&tx.lock);
	if (m && tx_program((const uint32_t (*)[4])ops, m, NULL, err, sizeof(err))) {
		say("tx: restoring the chain failed (tried again in 2 s): %s", err);
		pthread_mutex_lock(&tx.lock);	/* kept: the feeder tries again */
		tx.restore_due = 1;
		tx.restore_at = now() + 2;
		pthread_mutex_unlock(&tx.lock);
		return;
	}
	pthread_mutex_lock(&tx.lock);
	tx.nsaved = 0;
	tx.unlock_set = 0;
	tx.restore_due = 0;
	pthread_mutex_unlock(&tx.lock);
	unlink(TX_SAVED_FILE);
}

static void tx_unkey(const char *why)
{
	int was;

	char clean[200];
	size_t i;

	for (i = 0; why[i] && i < sizeof(clean) - 1; i++)
		clean[i] = why[i] == '"' || why[i] == '\\' || (unsigned char)why[i] < 0x20 ? '\'' : why[i];
	clean[i] = 0;
	why = clean;
	pthread_mutex_lock(&tx.lock);
	was = tx.keyed;
	tx.keyed = 0;
	tx.looping = 0;
	tx.checking = 0;
	tx.owner = -1;
	tx.unkey_posted = 0;
	tx.m.cw_down = 0;
	tx.m.forced = 0;
	if (was)
		snprintf(tx.why, sizeof(tx.why), "%s", why);
	pthread_mutex_unlock(&tx.lock);
	if (!was)
		return;
	tx_restore();
	say("tx: unkeyed: %s", why);
	event("{\"event\":\"tx\",\"keyed\":false,\"why\":\"%s\"}", why);
}

static int tx_keyed(void)
{
	int k;

	pthread_mutex_lock(&tx.lock);
	k = tx.keyed;
	pthread_mutex_unlock(&tx.lock);
	return k;
}

/* PA code and digital gain for a power on a band (tx.lock held). */
static unsigned tx_power_locked(int band, double db)
{
	double digital;
	unsigned pa = webtx_power_split(band, db, &digital);

	tx.power_db = db;
	tx.m.digital = digital;
	return pa;
}

/* The page's DSP settings from a request (tx.lock held); err set on a bad one. */
static void tx_settings_locked(const char *json, char *err, size_t len)
{
	char text[16];
	double v;
	int flag;

	if (wh_json(json, "mode", text, sizeof(text)) == 's') {
		int mode = webtx_mode_of(text);

		if (mode < 0) {
			snprintf(err, len, "mode: cw, usb, lsb, am, fm, tone, twotone, iq or hell");
			return;
		}
		if (mode != tx.m.mode && tx.keyed && (mode == WEBTX_HELL || tx.m.mode == WEBTX_HELL)) {
			/* the player runs HELL at another rate, set when it starts */
			snprintf(err, len, "HELL and the other modes take a new keying: unkey first");
			return;
		}
		if (mode != tx.m.mode) {
			tx.m.mode = mode;
			webtx_flush(&tx.m);
		}
	}
	if (wh_json_number(json, "mic_gain", &v) == 1 && v >= -20 && v <= 40)
		tx.m.mic_gain = pow(10, v / 20);
	if (wh_json_number(json, "fm_dev", &v) == 1 && v >= 100 && v <= 5000)
		tx.m.fm_dev = v;
	if (wh_json_number(json, "tone", &v) == 1 && v >= -20000 && v <= 20000)
		tx.m.tone_hz = v;
	if (wh_json_bool(json, "key", &flag) == 1)
		tx.m.cw_down = flag;
	if (wh_json_bool(json, "dither", &flag) == 1)
		tx.m.dither = flag;
	{
		double g = tx.m.iq_gain_db, ph = tx.m.iq_phase_deg;
		int moved = 0;

		if (wh_json_number(json, "iq_gain", &v) == 1 && fabs(v) <= 3)
			g = v, moved = 1;
		if (wh_json_number(json, "iq_phase", &v) == 1 && fabs(v) <= 20)
			ph = v, moved = 1;
		if (moved)
			webtx_set_iq(&tx.m, g, ph);
	}
	{
		char cw[600];
		double wpm = 18;
		int repeat = 0;

		if (wh_json(json, "cw_text", cw, sizeof(cw)) == 's') {
			wh_json_number(json, "wpm", &wpm);
			wh_json_bool(json, "repeat", &repeat);
			if (!cw[0])
				webtx_cw_stop(&tx.m);
			else if (webtx_cw_text(&tx.m, cw, wpm, repeat))
				snprintf(err, len, "the text is too long for the keyer");
		}
	}
	{
		/* HELL: its text and layout, taken while unkeyed (webtx_hell_start lays it out at keying) */
		char text[WEBTX_HELL_TEXT_MAX + 1];
		int got = wh_json(json, "hell_text", text, sizeof(text)) == 's';

		if (got && !(tx.keyed && tx.m.mode == WEBTX_HELL))	/* while it goes out it stays */
			snprintf(tx.m.hell_text, sizeof(tx.m.hell_text), "%s", text);
		if (!tx.keyed) {
			if (wh_json_number(json, "hell_rate", &v) == 1 && (v == 48000 || v == 96000))	/* 192k: the feeder falls behind */
				tx.m.hell_rate = (unsigned)v;
			if (wh_json_number(json, "hell_width", &v) == 1 && v >= 1000 && v <= 0.9 * tx.m.hell_rate)
				tx.m.hell_width = v;
			if (tx.m.hell_width > 0.9 * tx.m.hell_rate)	/* a narrower rate: the width follows */
				tx.m.hell_width = 0.9 * tx.m.hell_rate;
			if (wh_json_number(json, "hell_row_ms", &v) == 1 && v >= 5 && v <= 2000)
				tx.m.hell_row_ms = v;
			if (wh_json_number(json, "hell_chars", &v) == 1 && v >= 1 && v <= WEBTX_HELL_LINE_MAX)
				tx.m.hell_chars = (unsigned)v;
			if (wh_json_bool(json, "hell_repeat", &flag) == 1)
				tx.m.hell_repeat = flag;
			if (wh_json_bool(json, "hell_flip", &flag) == 1)
				tx.m.hell_flip = flag;
		}
	}
}

/* A request for the worker to unkey, from a thread that may not run programs itself. */
static void tx_request_unkey(const char *why);

/* The receiver's mean I and Q over n whole slices that complete after `settle` seconds; the
 * difference of the means of their two halves in *spread (a measure of the mean's noise).
 * 0, or -1 when no stream of `band` runs. */
static int rx_mean(int band, unsigned n, double settle, double *mi, double *mq, double *spread)
{
	struct live at;
	uint64_t from = 0, c;
	double deadline, si[2] = { 0, 0 }, sq[2] = { 0, 0 };
	unsigned i, k, got = 0;

	nap(settle);
	pthread_mutex_lock(&state_lock);
	at = live;
	pthread_mutex_unlock(&state_lock);
	if (!at.streaming || at.band != band)
		return -1;
	pthread_rwlock_rdlock(&ring_lock);
	if (ring.h)
		from = ring_completed();
	pthread_rwlock_unlock(&ring_lock);
	deadline = now() + 1.0;
	while (now() < deadline) {
		pthread_rwlock_rdlock(&ring_lock);
		if (!ring.h) {
			pthread_rwlock_unlock(&ring_lock);
			return -1;
		}
		c = ring_completed();
		if (c >= from + n + 2 && n < ring.slices) {
			for (i = 0; i < n; i++) {
				const uint16_t *w;

				if (!ring_full(c - n - 1 + i))
					continue;
				w = ring_slice(c - n - 1 + i);
				for (k = 0; k < WEBDSP_SLICE_SAMPLES; k++) {
					si[2 * i >= n] += webdsp_sext14(w[2 * k + 1]);
					sq[2 * i >= n] += webdsp_sext14(w[2 * k]);
				}
				got++;
			}
			pthread_rwlock_unlock(&ring_lock);
			if (got < 2)
				return -1;
			*mi = (si[0] + si[1]) / (got * (double)WEBDSP_SLICE_SAMPLES * 8191.0);
			*mq = (sq[0] + sq[1]) / (got * (double)WEBDSP_SLICE_SAMPLES * 8191.0);
			*spread = hypot(si[0] - si[1], sq[0] - sq[1]) / (got * (double)WEBDSP_SLICE_SAMPLES * 8191.0);
			return 0;
		}
		pthread_rwlock_unlock(&ring_lock);
		nap(0.003);
	}
	return -1;
}

static void tx_force(int on, int i, int q)
{
	pthread_mutex_lock(&tx.lock);
	tx.m.forced = on;
	tx.m.force_i = i;
	tx.m.force_q = q;
	pthread_mutex_unlock(&tx.lock);
}

#define TX_CHECK_LEVEL 64
#define TX_CHECK_TRIES 5

/*
 * Whether the keyed chain transmits, and its carrier null (worker only).
 *
 * The chain's A-die sometimes does not enter its TX state although every register we know reads
 * as it does when it does (about one keying in four) [measured: tools/txbench, txfail.py]. Its
 * own receiver tells: the transmitter and the receiver of a band share the synthesizer, so a
 * constant played into the TX LO-leakage words lands on the receiver's DC, coherently. Played at
 * 0, at +TX_CHECK_LEVEL on I and on Q, the receiver's mean moves by d1 and d2 when the chain
 * transmits; when it does not, the chain's state is taken through standby again or the
 * generator restarted, and the check repeated.
 *
 * The same three means give the null: what the chain sends at 0 (m0 less the receiver's own DC
 * before keying, `off`) is cancelled by the (I, Q) that the two responses say makes its opposite.
 * 1 verified, 0 not (no stream on the band to check with), -1 the chain does not transmit.
 */
static int tx_verify_run(int band, int chain, double off_i, double off_q, int have_off);

/* Check that the chain transmits and null its carrier: 1 verified, 0 not checked (no samples
 * from the receiver), -1 not transmitting. Whatever happens, the samples are the generator's
 * again after it, with the null; and the player's own silence is the null too. */
static int tx_verify(int band, int chain, double off_i, double off_q, int have_off)
{
	int v = tx_verify_run(band, chain, off_i, off_q, have_off);
	uint32_t zero[1][2] = { { TXP_ZERO, 0 } };

	tx_force(0, 0, 0);
	pthread_mutex_lock(&tx.lock);
	zero[0][1] = (uint32_t)(uint8_t)(int8_t)tx.m.zero_i | (uint32_t)(uint8_t)(int8_t)tx.m.zero_q << 8;
	pthread_mutex_unlock(&tx.lock);
	tx_io((const uint32_t (*)[2])zero, 1, 0, 0, NULL);
	return v;
}

static int tx_verify_run(int band, int chain, double off_i, double off_q, int have_off)
{
	double m0i, m0q, m1i, m1q, m2i, m2q, sp, sp1, sp2, d1i, d1q, d2i, d2q, thr, det, li, lq, zi, zq;
	int try;

	for (try = 0; try < TX_CHECK_TRIES; try++) {
		tx_force(1, 0, 0);
		if (rx_mean(band, 32, try ? 0.4 : 0.3, &m0i, &m0q, &sp))
			return 0;
		tx_force(1, TX_CHECK_LEVEL, 0);
		if (rx_mean(band, 32, 0.12, &m1i, &m1q, &sp1))
			return 0;
		tx_force(1, 0, TX_CHECK_LEVEL);
		if (rx_mean(band, 32, 0.12, &m2i, &m2q, &sp2))
			return 0;
		d1i = m1i - m0i;
		d1q = m1q - m0q;
		d2i = m2i - m0i;
		d2q = m2q - m0q;
		thr = 8 * (sp + sp1 + sp2) / 3 + 2e-4;
		pthread_mutex_lock(&tx.lock);
		tx.tries = try + 1;
		pthread_mutex_unlock(&tx.lock);
		if (hypot(d1i, d1q) > thr && hypot(d2i, d2q) > thr)
			break;
		say("tx: chain %d not transmitting (response %.2g, %.2g, threshold %.2g); again", chain,
		    hypot(d1i, d1q), hypot(d2i, d2q), thr);
		{
			uint32_t again[][4] = {
				{ 6, webtx_areg(band, chain, 0x010), 0x000023c1U, 0 }, { 4 | 50U << 12, 0, 0, 0 },
				{ 6, webtx_areg(band, chain, 0x010), 0x01fa23c5U, 0 }, { 4 | 50U << 12, 0, 0, 0 },
				{ 6, webtx_areg(band, chain, 0x010), 0x01f823c5U, 0 }, { 4 | 50U << 12, 0, 0, 0 },
			}, restart[][4] = {
				{ 1, webtx_bn(band, 0xa004), 0, 0 }, { 4 | 20U << 12, 0, 0, 0 },
				{ 1, webtx_bn(band, 0xa004), 0x41000000U, 0 },
			};
			char err[WR_ERR];

			if (try % 2 == 0)
				tx_program((const uint32_t (*)[4])again, 6, NULL, err, sizeof(err));
			else
				tx_program((const uint32_t (*)[4])restart, 3, NULL, err, sizeof(err));
		}
	}
	if (try == TX_CHECK_TRIES) {
		tx_force(0, 0, 0);
		return -1;
	}
	/* The reference for the null: the receiver's DC with the chain keyed but its PA at the lowest
	 * code (the carrier through it 40 dB or more down). Keying moves the receiver's own DC too,
	 * as much as a whole full-scale carrier where the chains couple weakly (5-7 GHz) [measured]:
	 * the DC before keying would aim the null at that. */
	{
		uint32_t low[][4] = {
			{ 8, webtx_areg(band, chain, 0x200), 1U << 16 | 0x7fU, 1U << 16 }, { 2, webtx_rfintf(band, chain, 0x250), 0x0ff00000U, 1U << 27 },
		}, back[][4] = {
			{ 8, webtx_areg(band, chain, 0x200), 1U << 16 | 0x7fU, 1U << 16 | tx.pa }, { 2, webtx_rfintf(band, chain, 0x250), 0x0ff00000U, 1U << 27 | tx.pa << 20 },
		};
		char err[WR_ERR];
		double ri, rq;

		if (!tx_program((const uint32_t (*)[4])low, 2, NULL, err, sizeof(err))) {
			int got = !rx_mean(band, 32, 0.15, &ri, &rq, &sp);

			tx_program((const uint32_t (*)[4])back, 2, NULL, err, sizeof(err));
			if (got) {
				off_i = ri;
				off_q = rq;
				have_off = 1;
			}
			usleep(100000);
		}
	}
	/* the null: d1 zi + d2 zq = -L (TX_CHECK_LEVEL units), as two real equations */
	li = have_off ? m0i - off_i : 0;
	lq = have_off ? m0q - off_q : 0;
	det = d1i * d2q - d2i * d1q;
	zi = zq = 0;
	if (have_off && fabs(det) > 1e-12) {
		zi = TX_CHECK_LEVEL * (-li * d2q + lq * d2i) / det;
		zq = TX_CHECK_LEVEL * (-lq * d1i + li * d1q) / det;
	}
	zi = zi > 40 ? 40 : zi < -40 ? -40 : zi;
	zq = zq > 40 ? 40 : zq < -40 ? -40 : zq;
	pthread_mutex_lock(&tx.lock);
	tx.m.zero_i = (int)lrint(zi);
	tx.m.zero_q = (int)lrint(zq);
	tx.carrier_db = 20 * log10(hypot(d1i, d1q) * 127.0 / TX_CHECK_LEVEL + 1e-12);
	tx.m.forced = 1;
	tx.m.force_i = tx.m.zero_i;
	tx.m.force_q = tx.m.zero_q;
	pthread_mutex_unlock(&tx.lock);
	/* what is left, measured, and taken out again: the responses are not quite linear near 0 */
	for (try = 0; have_off && try < 3; try++) {
		if (rx_mean(band, 32, 0.12, &m1i, &m1q, &sp))
			break;
		li = m1i - off_i;
		lq = m1q - off_q;
		pthread_mutex_lock(&tx.lock);
		tx.null_db = 20 * log10(hypot(li, lq) + 1e-12);
		pthread_mutex_unlock(&tx.lock);
		if (try == 2 || fabs(det) <= 1e-12)
			break;
		zi += TX_CHECK_LEVEL * (-li * d2q + lq * d2i) / det;
		zq += TX_CHECK_LEVEL * (-lq * d1i + li * d1q) / det;
		zi = zi > 40 ? 40 : zi < -40 ? -40 : zi;
		zq = zq > 40 ? 40 : zq < -40 ? -40 : zq;
		pthread_mutex_lock(&tx.lock);
		tx.m.zero_i = (int)lrint(zi);
		tx.m.zero_q = (int)lrint(zq);
		tx.m.force_i = tx.m.zero_i;
		tx.m.force_q = tx.m.zero_q;
		pthread_mutex_unlock(&tx.lock);
	}
	tx_force(0, 0, 0);
	say("tx: chain %d transmits (try %d): full scale %.1f dBFS on the receiver, null (%d, %d) leaves %.1f dBFS",
	    chain, tx.tries, tx.carrier_db, tx.m.zero_i, tx.m.zero_q, tx.null_db);
	return 1;
}

/* {"op":"tx","on":true|false, "mode", "offset", "power", "mic_gain", "fm_dev", "tone", "chain"} */
static int tx_command(const char *json, char *err, size_t len)
{
	int on = -1, flag, band = R.band, was_mode;
	double v, offset, was_tone, was_dev;
	unsigned pa;
	char why[120] = "the page unkeyed";

	if (wh_json_bool(json, "on", &flag) == 1)
		on = flag;
	if (on == 0) {
		char given[120];

		if (wh_json(json, "why", given, sizeof(given)) == 's' && given[0])
			snprintf(why, sizeof(why), "%s", given);
		tx_unkey(why);
		return 0;
	}
	/* another MT7977 than the receiver's (the receiver on 5/6 GHz watches it): unchecked, since
	 * the check measures with the transmitting band's own receiver */
	if (!tx_keyed() && wh_json_number(json, "band", &v) == 1 && v >= 1 && v <= 2 && R.band >= 1 && (int)v != R.band)
		band = (int)v;
	pthread_mutex_lock(&tx.lock);
	offset = tx.m.offset_hz;
	if (wh_json_number(json, "offset", &v) == 1 && fabs(v) <= 20000)
		offset = v;
	was_mode = tx.m.mode;
	was_tone = tx.m.tone_hz;
	was_dev = tx.m.fm_dev;
	tx_settings_locked(json, err, len);
	if (wh_json_number(json, "power", &v) == 1 && v <= 0 && v >= WEBTX_POWER_MIN_DB)
		pa = tx_power_locked(tx.keyed ? tx.band : band, v);
	else
		pa = tx_power_locked(tx.keyed ? tx.band : band, tx.power_db);
	if (!tx.keyed && wh_json_number(json, "chain", &v) == 1 && v >= 0 && v <= 3)
		tx.chain = (int)v;
	pthread_mutex_unlock(&tx.lock);
	if (err[0])
		return -1;
	if (wr_require_loaded(&R)) {
		snprintf(err, len, "%s", R.err);
		return -1;
	}
	pthread_mutex_lock(&tx.lock);
	flag = tx.restore_due;
	pthread_mutex_unlock(&tx.lock);
	if (flag) {
		snprintf(err, len, "the last unkeying did not finish (the chain could not be put back); trying again");
		return -1;
	}
	if (on == 1 && !tx_keyed() && tx.m.mode == WEBTX_HELL) {
		pthread_mutex_lock(&tx.lock);
		flag = webtx_hell_start(&tx.m);
		pthread_mutex_unlock(&tx.lock);
		if (flag) {
			snprintf(err, len, "HELL: no text, or more than %u lines of it", WEBTX_HELL_LINES_MAX);
			return -1;
		}
	}
	if (tx_check(&tx.m, R.b[tx_keyed() ? tx.band : band].lo_hz, offset, err, len)) {
		pthread_mutex_lock(&tx.lock);	/* what the request changed that moves the signal goes back */
		if (tx.m.mode != was_mode) {
			tx.m.mode = was_mode;
			webtx_flush(&tx.m);
		}
		tx.m.tone_hz = was_tone;
		tx.m.fm_dev = was_dev;
		pthread_mutex_unlock(&tx.lock);
		return -1;
	}
	pthread_mutex_lock(&tx.lock);
	tx.m.offset_hz = offset;
	if (tx.keyed) {
		/* the power's PA part, if it moved */
		int moved = pa != tx.pa;
		uint32_t ops[2][4] = {
			{ 8, webtx_areg(tx.band, tx.chain, 0x200), 1U << 16 | 0x7fU, 1U << 16 | pa },
			{ 2, webtx_rfintf(tx.band, tx.chain, 0x250), 0x0ff00000U, 1U << 27 | pa << 20 },
		};

		tx.pa = pa;
		pthread_mutex_unlock(&tx.lock);
		return moved ? tx_program((const uint32_t (*)[4])ops, 2, NULL, err, len) : 0;
	}
	if (on != 1) {
		pthread_mutex_unlock(&tx.lock);
		return 0;
	}
	if (band < 0 || band > 2) {
		pthread_mutex_unlock(&tx.lock);
		snprintf(err, len, "no such band");
		return -1;
	}
	tx.band = band;
	tx.pa = pa;
	pthread_mutex_unlock(&tx.lock);
	{
		double off_i = 0, off_q = 0, sp;
		int have_off = !rx_mean(band, 32, 0, &off_i, &off_q, &sp), v;

		if (tx_key(band, tx.chain, pa, err, len)) {
			tx_restore();
			return -1;
		}
		pthread_mutex_lock(&tx.lock);
		webtx_flush(&tx.m);
		tx.m.zero_i = tx.m.zero_q = 0;
		tx.m.forced = 1;
		tx.m.force_i = tx.m.force_q = 0;
		tx.keyed = 1;
		tx.checking = 1;
		tx.verified = 0;
		tx.tries = 0;
		tx.carrier_db = tx.null_db = -200;
		tx.m.audio_short = tx.m.iq_short = 0;	/* the gaps of this transmission */
		tx.playing = 0;
		tx.unkey_posted = 0;
		tx.owner = worker_client;
		tx.owner_gen = worker_gen;
		tx.why[0] = 0;
		pthread_mutex_unlock(&tx.lock);
		v = band == R.band ? tx_verify(band, tx.chain, off_i, off_q, have_off) : 0;
		if (v < 0) {
			tx_unkey("the chain did not start transmitting");
			snprintf(err, len, "the chain did not start transmitting after %d tries", TX_CHECK_TRIES);
			return -1;
		}
		pthread_mutex_lock(&tx.lock);
		tx.checking = 0;
		tx.verified = v;
		webtx_flush(&tx.m);
		if (tx.m.mode == WEBTX_HELL)
			webtx_hell_start(&tx.m);	/* from its top, now that it goes out */
		tx.keyed_at = tx.last_input = now();
		pthread_mutex_unlock(&tx.lock);
	}
	say("tx: keyed band %d chain %d at %.6f MHz, %s, %.0f dB (PA %#x)", band, tx.chain,
	    (R.b[band].lo_hz + offset) / 1e6, webtx_mode_names[tx.m.mode], tx.power_db, pa);
	event("{\"event\":\"tx\",\"keyed\":true}");
	return 0;
}

/*
 * {"op":"txhop","band","center_hz","width_hz","text","chars","row_ms","dwell_us","fill","power","repeat"}: HELL across
 * the receiver's whole band. One band's transmitter and receiver share a synthesizer, so a text
 * wider than the player's few tens of kHz is drawn by another band's: the receiver stays on its
 * band (an MT7977) and the other MT7977 transmits a carrier whose synthesizer hops from column to
 * column of the text, each row of pixels for row_ms, the lit columns of a row visited in turn
 * and again until the row's time is up; a row with none parks the synthesizer beyond what the
 * receiver sees. Runs on the worker until the text is sent (repeat: until unkeyed); a stop comes
 * through tx_request_unkey, which the loop watches. The carrier null is not calibrated here (the
 * transmitting band is not the one received): what leaks of the LO is on the column anyway.
 */
/* DSP core 0 out of its stream player and the WM's transmit stream off, wherever they stand: on
 * every end of a stream and on every unkey (a stream that outlived its web server included). The
 * core's memory only while it runs (touching it held in reset hangs the bus). */
static void tx_stream_halt(void)
{
	uint32_t ops[4][4] = {
		{ WR_C_R32, DSP_ENABLE, 0, 0 }, { WR_C_R32, DSP_RESET, 0, 0 },
		{ WR_C_R32, DSP0, 0, 0 }, { WR_C_R32, DSP0 + DSP_STATE, 0, 0 },
	}, res[4], w[1][2] = { { TXS_CTL, 0 } };
	char err[WR_ERR];

	if (!tx_program((const uint32_t (*)[4])ops, 4, res, err, sizeof(err)) && (res[0] & 1) && !(res[1] & 1) &&
	    res[2] == DSP_MAGIC && res[3] == 1) {
		uint32_t stop[1][4] = { { WR_C_W32, DSP0 + DSP_TXS_STOP, 1, 0 } };

		tx_program((const uint32_t (*)[4])stop, 1, NULL, err, sizeof(err));
	}
	nap(0.002);	/* the player sees STOP at its next sample (a slot at most: 0.5 ms at 8 MS/s) */
	tx_io((const uint32_t (*)[2])w, 1, 0, 0, NULL);
}

/* A datagram's n pairs (cs8, or cs16 scaled to 8 bits) into cs8 at out; with skew, I four samples
 * late and Q through h (Q14, 4 - d late). xi and xq hold the last 4 and 7 samples before the n,
 * kept for the next call. Integers a block at a time, so the compiler vectorizes it: at 8 MS/s
 * one A53 has 125 ns a sample for the socket, this and the copy. */
__attribute__((optimize("O3")))
static void txs_convert(const uint8_t *in, size_t n, int cs16, int skew, const int16_t *h, int16_t *xi, int16_t *xq,
			uint8_t *out)
{
	static int32_t q[32768];
	size_t i;
	unsigned k;

	if (cs16)
		for (i = 0; i < n; i++) {
			int16_t a, b;

			memcpy(&a, in + 4 * i, 2);
			memcpy(&b, in + 4 * i + 2, 2);
			xi[4 + i] = (int16_t)((a + 128) >> 8);
			xq[7 + i] = (int16_t)((b + 128) >> 8);
		}
	else
		for (i = 0; i < n; i++) {
			xi[4 + i] = (int8_t)in[2 * i];
			xq[7 + i] = (int8_t)in[2 * i + 1];
		}
	if (skew) {
		for (i = 0; i < n; i++)
			q[i] = 1 << 13;
		for (k = 0; k < 8; k++)
			for (i = 0; i < n; i++)
				q[i] += h[k] * xq[7 + i - k];
		for (i = 0; i < n; i++) {
			int32_t x = xi[i], y = q[i] >> 14;	/* xi[i]: the I of four samples before */

			x = x > 127 ? 127 : x < -127 ? -127 : x;
			y = y > 127 ? 127 : y < -127 ? -127 : y;
			out[2 * i] = (uint8_t)x;
			out[2 * i + 1] = (uint8_t)y;
		}
	} else
		for (i = 0; i < n; i++) {
			int32_t x = xi[4 + i], y = xq[7 + i];

			x = x > 127 ? 127 : x < -127 ? -127 : x;
			y = y > 127 ? 127 : y < -127 ? -127 : y;
			out[2 * i] = (uint8_t)x;
			out[2 * i + 1] = (uint8_t)y;
		}
	memmove(xi, xi + n, 4 * sizeof(*xi));
	memmove(xq, xq + n, 7 * sizeof(*xq));
}

/* Between the stream's worker (UDP in, converted) and its pusher: the DTCM ring holds 1.8 ms at
 * 8 MS/s, so the pusher stays in the kernel's push, which waits for room itself, and nothing else. */
#define TXS_RING_BYTES (4U << 20)	/* a whole number of slots: the pusher's reads stay whole slots */
static struct {
	uint8_t *buf;
	uint32_t w, r;			/* bytes written and pushed, both wrapping at 2^32 */
	int stop, failed;
	char why[96];
} txq;

static void *txs_pusher(void *arg)
{
	double first = 0;
	int started = 0;

	(void)arg;
	while (!__atomic_load_n(&txq.stop, __ATOMIC_ACQUIRE)) {
		uint32_t w = __atomic_load_n(&txq.w, __ATOMIC_ACQUIRE), r = txq.r, at = r % TXS_RING_BYTES, n = w - r;
		struct w1700k_sdr_push q = { .chunk = TXS_SLOT, .timeout_ms = 20 };

		n -= n % TXS_SLOT;
		/* the player starts with every slot full (or 0.1 s after the first bytes, for a short
		 * stream), not on one it would play before the next has come */
		if (!started && n) {
			if (!first)
				first = now();
			if (n < TXS_NSLOTS * TXS_SLOT && now() - first < 0.1) {
				nap(0.0002);
				continue;
			}
			started = 1;
		}
		if (n > TXS_RING_BYTES - at)
			n = TXS_RING_BYTES - at;
		if (n > W1700K_SDR_PUSH_MAX)
			n = W1700K_SDR_PUSH_MAX;
		if (!n) {
			nap(0.0002);
			continue;
		}
		q.data = (uintptr_t)(txq.buf + at);
		q.bytes = n;
		if (ioctl(dev_fd, W1700K_SDR_PUSH, &q) < 0) {
			snprintf(txq.why, sizeof(txq.why), "the push failed: %s", strerror(errno));
			__atomic_store_n(&txq.failed, 1, __ATOMIC_RELEASE);
			break;
		}
		__atomic_store_n(&txq.r, r + q.accepted, __ATOMIC_RELEASE);
	}
	return NULL;
}

/* The sender's pace: a datagram back to it, every 50 ms. */
struct txs_report {
	char magic[4];			/* "W1TX" */
	uint32_t version;		/* 1 */
	uint64_t rx, pushed;		/* bytes taken in, bytes into the radio */
	uint32_t queued;		/* bytes waiting in the unit's socket and its staging */
	uint32_t under;			/* samples the radio played as the null for want of data */
	uint32_t drops;			/* datagrams the socket lost */
	uint32_t rate;			/* samples a second */
};

/* The band's TX pattern generator as a DAC (pattern stream): its DC word BN +0xfc08 (Q [27:16], I
 * [11:0], 12 bits) takes a sample in one write. The generator's tone start (stock WM sequence, plus
 * fc04 = chain << 10 | 0x100 and chain +0xd008 [7:6] = 3, which band 0 needs) with bin 0 and
 * EN_TONE (fc00 [30]): it then plays the DC word [measured: 16 MS/s, mirror -28 dBc]. The words it
 * changes, saved first and put back by tx_pattern_restore. */
#define TXPAT_N 11
static void tx_pattern_addrs(int band, int chain, uint32_t a[TXPAT_N])
{
	a[0] = webtx_bn(band, 0xfc00);
	a[1] = webtx_bn(band, 0xfd00);
	a[2] = webtx_wfcomm(band, 0xd4d0);
	a[3] = webtx_wfcomm(band, 0xd4d8);
	a[4] = webtx_bn(band, 0xfc04);
	a[5] = webtx_bn(band, 0xfc08);
	a[6] = webtx_bn(band, 0xfc0c);
	a[7] = webtx_bn(band, 0x4);
	a[8] = webtx_bn(band, 0x8);
	a[9] = webtx_bn(band, 0xfc20);
	a[10] = webtx_chain(band, chain, 0xd008);
}

static int tx_pattern_setup(int band, int chain, uint32_t saved[TXPAT_N], char *why, size_t len)
{
	uint32_t a[TXPAT_N], r[TXPAT_N][4], k;

	tx_pattern_addrs(band, chain, a);
	for (k = 0; k < TXPAT_N; k++) {
		r[k][0] = WR_C_R32;
		r[k][1] = a[k];
		r[k][2] = r[k][3] = 0;
	}
	if (tx_program((const uint32_t (*)[4])r, TXPAT_N, saved, why, len))
		return -1;
	{
		uint32_t w[][4] = {
			{ WR_C_W32, a[1], saved[1] & ~0x80000000U, 0 },
			{ WR_C_W32, a[2], 1U << (24 + chain) | 0x101f1f01U, 0 },
			{ WR_C_W32, a[3], 0x101f1f00U, 0 },
			{ WR_C_W32, a[4], (uint32_t)chain << 10 | 0x100U, 0 },
			{ WR_C_W32, a[0], 0x82040000U, 0 },
			{ WR_C_W32, a[5], 0, 0 },
			{ WR_C_W32, a[6], 0x3420U, 0 },
			{ WR_C_W32, a[7], 0x1b600000U, 0 },
			{ WR_C_W32, a[8], 0x1b600000U, 0 },
			{ WR_C_W32, a[9], 1, 0 },
			{ WR_C_W32, a[6], 0x3421U, 0 },
			{ WR_C_W32, a[6], 0x3420U, 0 },
			{ WR_C_W32, a[0], 0xc2040000U, 0 },
			{ WR_C_W32, a[10], saved[10] | 0xc0U, 0 },
		};

		return tx_program((const uint32_t (*)[4])w, sizeof(w) / sizeof(w[0]), NULL, why, len);
	}
}

static void tx_pattern_restore(int band, int chain, const uint32_t saved[TXPAT_N])
{
	uint32_t a[TXPAT_N], w[TXPAT_N][4], k;
	char e2[WR_ERR];

	tx_pattern_addrs(band, chain, a);
	for (k = 0; k < TXPAT_N; k++) {	/* the generator's own word first: it stops */
		w[k][0] = WR_C_W32;
		w[k][1] = a[k];
		w[k][2] = saved[k];
		w[k][3] = 0;
	}
	tx_program((const uint32_t (*)[4])w, TXPAT_N, NULL, e2, sizeof(e2));
}

/*
 * {"op":"txstream","on":true,"rate","port","format","skew_ns","banked","pattern","timeout_s"}: I/Q
 * from the network, at up to 8 MS/s, 11.85 MS/s banked or 16 MS/s pattern, on band 0 (2.4 GHz),
 * while keyed (op tx, mode tone) and checked. Pattern (the default past 11.85 MS/s;
 * OCC_BENCH_STREAM_PATTERN): the core writes each sample, I and Q at once, into the TX pattern
 * generator's 12-bit DC word (tx_pattern_setup), the bytes times 16. Banked (the default past 8 MS/s; OCC_BENCH_STREAM_BANKED): the core writes
 * the next four samples' I and Q into the TX LO-leakage words of steps not playing, a word each, and
 * steps the TX gain step selector (RFINTF +0x250 [26:20]) a sample at a time: three writes for two
 * samples, I and Q changing at once (no skew to make up). UDP
 * datagrams to `port` (5555) carry I/Q pairs, `format` "cs8" (signed bytes, I first) or "cs16"
 * (little-endian 16-bit, scaled to 8). The unit delays Q against I by -skew_ns (56: the DSP writes
 * the Q word that much after the I word) with a fractional-delay filter, pushes the bytes through
 * the WM command ring into DSP core 0's DTCM (txs.h) and the core plays them into the chain's TX
 * LO-leakage words at `rate` (640 MHz / a whole number of cycles). Runs on the radio's worker, as
 * a wide HELL does, until the transmitter unkeys, {"op":"tx","on":false} included, or no data comes
 * for timeout_s (3); any end unkeys. Every 50 ms the sender gets a struct txs_report back.
 */
static int tx_stream(const char *json, char *err, size_t len)
{
	static uint8_t buf[65536], conv[65536];
	pthread_t pusher;
	int have_pusher = 0;
	double rate = 8e6, skew_ns = 56, timeout_s = 3, v, t_last, t_report = 0, t_poll = 0, t_start;
	uint32_t under_seen = 0;	/* the player's count at the last poll: an underrun once data came after it */
	unsigned port = 5555, period, i, k;
	int cs16 = 0, fd = -1, ok = 0, band, chain, verified, banked = 0, pattern = 0, flag;
	uint32_t pat_saved[TXPAT_N] = { 0 };
	int pat_have = 0;
	uint32_t bank_saved[5] = { 0 };	/* banked: +0x250, the banks' I and Q words, put back at the end */
	int bank_have = 0;
	char fmt[8] = "", why[96] = "";
	float d;
	int16_t h[8];
	static int16_t xi[4 + 32768], xq[7 + 32768];	/* a datagram's samples after the last ones' history */
	struct sockaddr_in from = { 0 }, me = { 0 };
	socklen_t fl;

	if (wh_json_number(json, "rate", &v) == 1)
		rate = v;
	if (wh_json_number(json, "port", &v) == 1 && v >= 1024 && v <= 65535)
		port = (unsigned)v;
	if (wh_json_number(json, "skew_ns", &v) == 1 && v >= 0 && v <= 500)
		skew_ns = v;
	if (wh_json_number(json, "timeout_s", &v) == 1 && v >= 0.5 && v <= 60)
		timeout_s = v;
	if (wh_json(json, "format", fmt, sizeof(fmt)) == 's')
		cs16 = !strcmp(fmt, "cs16");
	pattern = rate > TXS_BANKED_MAX;	/* past 11.85 MS/s only the pattern generator */
	if (wh_json_bool(json, "pattern", &flag) == 1)
		pattern = flag;
	banked = !pattern && rate > 8e6;	/* past 8 MS/s banked */
	if (!pattern && wh_json_bool(json, "banked", &flag) == 1)
		banked = flag;
	if (banked || pattern)
		skew_ns = 0;	/* the step selector, or the one DC word, changes I and Q at once */
	if (!(rate >= 10e3 && rate <= (pattern ? TXS_PATTERN_MAX : banked ? TXS_BANKED_MAX : 8e6))) {
		snprintf(err, len, pattern ? "rate 10 kS/s..16 MS/s pattern (a 56 ns write a sample)" :
			 banked ? "rate 10 kS/s..11.85 MS/s banked (three 56 ns writes for two samples)"
				: "rate 10 kS/s..8 MS/s (two DAC writes a sample, 56 ns each: 8 MS/s measured)");
		return -1;
	}
	period = (unsigned)lrint(DSP_HZ / rate);
	rate = DSP_HZ / period;
	pthread_mutex_lock(&tx.lock);
	band = tx.band;
	chain = tx.chain;
	verified = tx.keyed && !tx.unkey_posted && !tx.checking && !tx.hopping && !tx.looping && !tx.streaming;
	pthread_mutex_unlock(&tx.lock);
	if (!verified) {
		snprintf(err, len, "key the transmitter first (op tx, mode tone), and wait for its check");
		return -1;
	}
	if (band != 0) {
		snprintf(err, len, "the stream is band 0's (2.4 GHz) only: DSP core 0 reaches that band's PHY, and "
			 "cores 1 and 2 none we know of");
		return -1;
	}
	{
		char ranges[400];
		double lo = (double)R.b[band].lo_hz;

		if (webtx_allowed(WEBTX_RULES, lo - rate / 2, lo + rate / 2, ranges, sizeof(ranges))) {
			snprintf(err, len, "%.6f-%.6f MHz (the LO +- half the rate) is outside the ranges " WEBTX_RULES
				 " allows: %s", (lo - rate / 2) / 1e6, (lo + rate / 2) / 1e6, ranges[0] ? ranges : "none");
			return -1;
		}
	}
	{
		uint32_t on = 1, ops[4][4] = {
			{ WR_C_R32, DSP_ENABLE, 0, 0 }, { WR_C_R32, DSP_RESET, 0, 0 },
			{ WR_C_R32, DSP0, 0, 0 }, { WR_C_R32, DSP0 + DSP_STATE, 0, 0 },
		}, res[4];

		if (tx_io(NULL, 0, OCC_ONOFF, 1, &on) || on) {
			snprintf(err, len, "the occupancy is on: the stream needs DSP core 0 (Occupancy off first)");
			return -1;
		}
		if (tx_program((const uint32_t (*)[4])ops, 4, res, err, len))
			return -1;
		if (!(res[0] & 1) || (res[1] & 1) || res[2] != DSP_MAGIC || res[3] != 1) {
			snprintf(err, len, "DSP core 0 does not run our program (enable %#x, reset %#x, %#x, state %u)",
				 res[0], res[1], res[2], res[3]);
			return -1;
		}
	}
	fd = socket(AF_INET, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
	if (fd >= 0) {
		int one = 1, sz = 16 << 20;

		setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
		if (setsockopt(fd, SOL_SOCKET, SO_RCVBUFFORCE, &sz, sizeof(sz)))
			setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &sz, sizeof(sz));
		setsockopt(fd, SOL_SOCKET, SO_RXQ_OVFL, &one, sizeof(one));
		me.sin_family = AF_INET;
		me.sin_port = htons((uint16_t)port);
		me.sin_addr.s_addr = htonl(INADDR_ANY);
	}
	if (fd < 0 || bind(fd, (struct sockaddr *)&me, sizeof(me))) {
		snprintf(err, len, "UDP port %u: %s", port, strerror(errno));
		if (fd >= 0)
			close(fd);
		return -1;
	}
	/* Q advanced by the skew: I delayed 4 samples, Q 4 - d through a windowed sinc */
	memset(xi, 0, sizeof(xi));
	memset(xq, 0, sizeof(xq));
	d = (float)(skew_ns * 1e-9 * rate);
	{
		double hf[8], sum = 0;

		for (k = 0; k < 8; k++) {
			double x = k - (4.0 - d), w = 0.5 - 0.5 * cos(2 * WEBDSP_PI * (k + 1) / 9.0);

			hf[k] = (fabs(x) < 1e-9 ? 1.0 : sin(WEBDSP_PI * x) / (WEBDSP_PI * x)) * w;
			sum += hf[k];
		}
		for (k = 0; k < 8; k++)
			h[k] = (int16_t)lrint(hf[k] / sum * 16384);	/* Q14 */
	}
	/* the feeder and the WM's player off */
	pthread_mutex_lock(&tx.lock);
	tx.looping = 1;
	tx.streaming = 1;
	tx.st_rate = rate;
	tx.st_port = port;
	tx.st_rx = tx.st_pushed = tx.st_drops = 0;
	tx.st_under = tx.st_played = 0;
	tx.st_from[0] = 0;
	pthread_mutex_unlock(&tx.lock);
	for (i = 0; i < 100; i++) {
		int playing;

		pthread_mutex_lock(&tx.lock);
		playing = tx.playing;
		pthread_mutex_unlock(&tx.lock);
		if (!playing)
			break;
		nap(0.005);
	}
	{
		uint32_t w[][2] = {
			{ TXP_CTL, 0 }, { TXS_CTL, 0 }, { TXS_DST, DSP0 + DSP_TXS_RING }, { TXS_SLOTS, TXS_NSLOTS1 },
			{ TXS_DST2, DSP0_ITCM + DSP_TXS_RING2 }, { TXS_SLOTS2, TXS_NSLOTS2 },
			{ TXS_SLOT_BYTES, TXS_SLOT }, { TXS_PLAYED_AT, DSP0 + DSP_TXS_PLAYED },
			{ TXS_FILLED_AT, DSP0 + DSP_TXS_FILLED }, { TXS_CTL, TXS_RUN },
		}, st = 0, done = 0, zero;

		if (tx_io((const uint32_t (*)[2])w, sizeof(w) / sizeof(w[0]), 0, 0, NULL))
			goto fail;
		for (i = 0; i < 50 && st != 1; i++) {
			nap(0.002);
			if (tx_io(NULL, 0, TXS_STATE, 1, &st))
				goto fail;
		}
		if (st != 1) {
			snprintf(why, sizeof(why), "the WM's transmit stream did not start (state %u)", st);
			goto fail;
		}
		pthread_mutex_lock(&tx.lock);
		zero = (uint32_t)(uint8_t)(int8_t)tx.m.zero_i | (uint32_t)(uint8_t)(int8_t)tx.m.zero_q << 8;
		pthread_mutex_unlock(&tx.lock);
		{
			uint32_t r[1][4] = { { WR_C_R32, DSP0 + DSP_DONE, 0, 0 } };

			if (tx_program((const uint32_t (*)[4])r, 1, &done, why, sizeof(why)))
				goto fail;
		}
		{
			uint32_t tab[TXS_NSLOTS][4];

			for (k = 0; k < TXS_NSLOTS; k++) {
				tab[k][0] = WR_C_W32;
				tab[k][1] = DSP0 + DSP_TXS_ADDR + 4 * k;
				tab[k][2] = k < TXS_NSLOTS1 ? DSP_OWN_DTCM + DSP_TXS_RING + k * TXS_SLOT
							    : DSP_TXS_RING2 + (k - TXS_NSLOTS1) * TXS_SLOT;
				tab[k][3] = 0;
			}
			if (tx_program((const uint32_t (*)[4])tab, TXS_NSLOTS, NULL, why, sizeof(why)))
				goto fail;
		}
		if (pattern) {
			if (tx_pattern_setup(band, chain, pat_saved, why, sizeof(why)))
				goto fail;
			pat_have = 1;
		}
		if (banked) {
			/* the banks: TX LO-leakage words 2 and 3 (steps 8..11, 12..15); each step's code for
			 * +0x250 [26:20] from the BN +0xfc30 table (a byte a code: the step it selects) */
			uint32_t r[16 + 5][4], v[16 + 5], sel[8][4], bk[2][4], base;
			const uint32_t a250 = webtx_rfintf(band, chain, 0x250);
			const uint32_t addr[5] = { a250, webtx_rfintf(band, chain, 0x668), webtx_rfintf(band, chain, 0x66c),
						   webtx_rfintf(band, chain, 0x688), webtx_rfintf(band, chain, 0x68c) };

			for (k = 0; k < 16; k++) {
				r[k][0] = WR_C_R32;
				r[k][1] = webtx_bn(band, 0xfc30 + 4 * k);
				r[k][2] = r[k][3] = 0;
			}
			for (k = 0; k < 5; k++) {
				r[16 + k][0] = WR_C_R32;
				r[16 + k][1] = addr[k];
				r[16 + k][2] = r[16 + k][3] = 0;
			}
			if (tx_program((const uint32_t (*)[4])r, 21, v, why, sizeof(why)))
				goto fail;
			memcpy(bank_saved, v + 16, sizeof(bank_saved));
			bank_have = 1;
			base = bank_saved[0] & ~0x07f00000U;
			for (k = 0; k < 8; k++) {
				unsigned c;

				for (c = 0; c < 64; c++)
					if ((v[c / 4] >> (8 * (c % 4)) & 0x1f) == 8 + k)
						break;
				if (c == 64) {
					snprintf(why, sizeof(why), "no +0x250 code selects TX step %u (BN +0xfc30 table)", 8 + k);
					goto fail;
				}
				sel[k][0] = WR_C_W32;
				sel[k][1] = DSP0 + DSP_TXS_SEL + 4 * k;
				sel[k][2] = base | c << 20;
				sel[k][3] = 0;
			}
			for (k = 0; k < 2; k++) {
				bk[k][0] = WR_C_W32;
				bk[k][1] = DSP0 + DSP_TXS_BANK + 4 * k;
				bk[k][2] = addr[1 + k];
				bk[k][3] = 0;
			}
			if (tx_program((const uint32_t (*)[4])sel, 8, NULL, why, sizeof(why)) ||
			    tx_program((const uint32_t (*)[4])bk, 2, NULL, why, sizeof(why)))
				goto fail;
		}
		{
			uint32_t ops[][4] = {
				{ WR_C_W32, DSP0 + DSP_TXS_SLOTS, TXS_NSLOTS, 0 },
				{ WR_C_W32, DSP0 + DSP_TXS_SLOT_BYTES, TXS_SLOT, 0 },
				{ WR_C_W32, DSP0 + DSP_TXS_ZERO, zero, 0 },
				{ WR_C_W32, DSP0 + DSP_TXS_STOP, 0, 0 },
				{ WR_C_W32, DSP0 + DSP_B_ADDR, pattern ? webtx_bn(band, 0xfc08) :
								   webtx_rfintf(band, chain, banked ? 0x250 : 0x660), 0 },
				{ WR_C_W32, DSP0 + DSP_B_ADDR2, webtx_rfintf(band, chain, 0x680), 0 },
				{ WR_C_W32, DSP0 + DSP_B_MODE, pattern ? DSP_B_STREAM_PATTERN :
							       banked ? DSP_B_STREAM_BANKED : DSP_B_STREAM, 0 },
				{ WR_C_W32, DSP0 + DSP_B_VALUE2, period, 0 },
				{ WR_C_W32, DSP0 + DSP_B_COUNT, 0, 0 },
				{ WR_C_W32, DSP0 + DSP_FLAGS, 2, 0 },
				{ WR_C_W32, DSP0 + DSP_REQ, done + 1, 0 },
			};

			if (tx_program((const uint32_t (*)[4])ops, sizeof(ops) / sizeof(ops[0]), NULL, why, sizeof(why)))
				goto fail;
		}
	}
	if (!txq.buf)
		txq.buf = malloc(TXS_RING_BYTES);
	txq.w = txq.r = 0;
	txq.stop = txq.failed = 0;
	txq.why[0] = 0;
	if (!txq.buf || pthread_create(&pusher, NULL, txs_pusher, NULL)) {
		snprintf(why, sizeof(why), "no pusher thread");
		goto fail;
	}
	have_pusher = 1;
	{
		struct sched_param sp = { .sched_priority = 10 };
		cpu_set_t cs;

		pthread_setschedparam(pusher, SCHED_FIFO, &sp);	/* off the CFS queue: ready at once */
		CPU_ZERO(&cs);
		CPU_SET(1, &cs);
		pthread_setaffinity_np(pusher, sizeof(cs), &cs);
	}
	ok = 1;
	say("tx: streaming I/Q from UDP port %u at %.0f S/s (%s, %s)", port, rate, cs16 ? "cs16" : "cs8",
	    pattern ? "pattern generator" : banked ? "banked" : "Q 56 ns ahead");
	t_start = t_last = now();
	for (;;) {
		struct pollfd p = { fd, POLLIN, 0 };
		double t;
		int stop;

		pthread_mutex_lock(&tx.lock);
		stop = !tx.keyed || tx.unkey_posted ? 1 : now() - tx.keyed_at > tx.timeout_s ? 2 : 0;
		pthread_mutex_unlock(&tx.lock);
		if (stop) {
			snprintf(why, sizeof(why), stop == 1 ? "the transmitter unkeyed" : "the transmission reached its time limit");
			break;
		}
		if (__atomic_load_n(&txq.failed, __ATOMIC_ACQUIRE)) {
			snprintf(why, sizeof(why), "%s", txq.why);
			break;
		}
		poll(&p, 1, 2);
		/* take in what came, up to the ring's room */
		for (int budget = 0; budget < 64 &&
		     TXS_RING_BYTES - (txq.w - __atomic_load_n(&txq.r, __ATOMIC_ACQUIRE)) >= sizeof(buf); budget++) {
			char ctl[CMSG_SPACE(sizeof(uint32_t))];
			struct iovec io = { buf, sizeof(buf) };
			struct msghdr m;
			struct cmsghdr *c;
			ssize_t n;
			size_t pairs;

			memset(&m, 0, sizeof(m));
			m.msg_name = &from;
			m.msg_namelen = sizeof(from);
			m.msg_iov = &io;
			m.msg_iovlen = 1;
			m.msg_control = ctl;
			m.msg_controllen = sizeof(ctl);
			n = recvmsg(fd, &m, 0);
			if (n <= 0)
				break;
			for (c = CMSG_FIRSTHDR(&m); c; c = CMSG_NXTHDR(&m, c))
				if (c->cmsg_level == SOL_SOCKET && c->cmsg_type == SO_RXQ_OVFL) {
					uint32_t drops;

					memcpy(&drops, CMSG_DATA(c), sizeof(drops));
					tx.st_drops = drops;
				}
			pairs = (size_t)n / (cs16 ? 4 : 2);
			txs_convert(buf, pairs, cs16, skew_ns > 0, h, xi, xq, conv);
			{
				uint32_t at = txq.w % TXS_RING_BYTES, nb = (uint32_t)(2 * pairs),
					 first = nb < TXS_RING_BYTES - at ? nb : TXS_RING_BYTES - at;

				memcpy(txq.buf + at, conv, first);
				memcpy(txq.buf, conv + first, nb - first);
				__atomic_store_n(&txq.w, txq.w + nb, __ATOMIC_RELEASE);
			}
			t_last = now();
			pthread_mutex_lock(&tx.lock);
			if (t_last > t_poll + 0.05)	/* data after the poll: what it counted was real */
				tx.st_under = under_seen;
			tx.st_rx += (uint64_t)n;
			if (!tx.st_from[0])
				snprintf(tx.st_from, sizeof(tx.st_from), "%s:%u", inet_ntoa(from.sin_addr), ntohs(from.sin_port));
			pthread_mutex_unlock(&tx.lock);
		}
		pthread_mutex_lock(&tx.lock);
		tx.st_pushed = (uint64_t)tx.st_pushed + (uint32_t)(__atomic_load_n(&txq.r, __ATOMIC_ACQUIRE) - (uint32_t)tx.st_pushed);
		pthread_mutex_unlock(&tx.lock);
		t = now();
		if (t - t_last > (tx.st_rx ? timeout_s : timeout_s + 10)) {
			snprintf(why, sizeof(why), "no I/Q for %.0f s", t - t_last);
			break;
		}
		if (t - t_poll > 1.0) {	/* the player's account (every WM request delays its stream: rarely) */
			uint32_t r[2][4] = { { WR_C_R32, DSP0 + DSP_TXS_UNDER, 0, 0 }, { WR_C_R32, DSP0 + DSP_TXS_PLAYED, 0, 0 } },
				 res[2];

			t_poll = t;
			if (!tx_program((const uint32_t (*)[4])r, 2, res, err, len)) {
				pthread_mutex_lock(&tx.lock);
				tx.st_played = res[1];
				pthread_mutex_unlock(&tx.lock);
				under_seen = res[0];
			}
		}
		if (from.sin_port && t - t_report > 0.05) {
			struct txs_report rep = { { 'W', '1', 'T', 'X' }, 1, 0, 0, 0, 0, 0, 0 };
			uint32_t mi[SK_MEMINFO_VARS] = { 0 };
			socklen_t ml = sizeof(mi);

			t_report = t;
			getsockopt(fd, SOL_SOCKET, SO_MEMINFO, mi, &ml);
			pthread_mutex_lock(&tx.lock);
			rep.rx = tx.st_rx;
			rep.pushed = tx.st_pushed;
			rep.under = tx.st_under;
			rep.drops = (uint32_t)tx.st_drops;
			pthread_mutex_unlock(&tx.lock);
			rep.queued = mi[SK_MEMINFO_RMEM_ALLOC] + (txq.w - txq.r);
			rep.rate = (uint32_t)lrint(rate);
			fl = sizeof(from);
			sendto(fd, &rep, sizeof(rep), MSG_DONTWAIT, (struct sockaddr *)&from, fl);
		}
		(void)t_start;
	}
	goto end;
fail:
	if (!why[0])
		snprintf(why, sizeof(why), "%.90s", R.err[0] ? R.err : "the radio did not answer");
end:
	if (have_pusher) {
		__atomic_store_n(&txq.stop, 1, __ATOMIC_RELEASE);
		pthread_join(pusher, NULL);
	}
	tx_stream_halt();
	if (pat_have)
		tx_pattern_restore(band, chain, pat_saved);
	if (bank_have) {
		const uint32_t addr[5] = { webtx_rfintf(band, chain, 0x250), webtx_rfintf(band, chain, 0x668),
					   webtx_rfintf(band, chain, 0x66c), webtx_rfintf(band, chain, 0x688),
					   webtx_rfintf(band, chain, 0x68c) };
		uint32_t back[5][4];
		char e2[WR_ERR];

		for (k = 0; k < 5; k++) {
			back[k][0] = WR_C_W32;
			back[k][1] = addr[k];
			back[k][2] = bank_saved[k];
			back[k][3] = 0;
		}
		tx_program((const uint32_t (*)[4])back, 5, NULL, e2, sizeof(e2));
	}
	close(fd);
	pthread_mutex_lock(&tx.lock);
	tx.streaming = 0;
	pthread_mutex_unlock(&tx.lock);
	if (!ok) {
		snprintf(err, len, "%s", why);
		tx_unkey(why);
		return -1;
	}
	say("tx: the stream ended: %s", why);
	tx_unkey(why);
	return 0;
}

/*
 * {"op":"txloop","rate","subshift","words","samples","f1","a1",.."f4","a4"}: a test of the chain
 * itself, while keyed (and checked) by "tx": the feeder stops, the ring gets the sum of up to four
 * complex tones (f in Hz, rounded to whole cycles in `samples`; a the share of the peak) and the
 * player plays it round and round (probe_page.h TXP_LOOP) at `rate`, 2^subshift steps a sample,
 * into `words` TX LO-leakage words. Up to the player's 1 MHz a sub-step, with no host feeding it.
 * Ends with the transmission (any unkey).
 */
static int tx_loop(const char *json, char *err, size_t len)
{
	static uint16_t ring[TXP_RING_SAMPLES];
	uint32_t w[WR_IOCTL_WORDS][2];
	double rate = 48000, v, f[4] = { 0 }, a[4] = { 0 }, peak = 0, re, im;
	unsigned sub = 0, words = 1, samples = TXP_RING_SAMPLES, i, j, k, n;
	int keyed, playing, band, chain, ok = 0;
	char key[4];

	if (wh_json_number(json, "rate", &v) == 1)
		rate = v;
	if (wh_json_number(json, "subshift", &v) == 1)
		sub = (unsigned)v;
	if (wh_json_number(json, "words", &v) == 1)
		words = (unsigned)v;
	if (wh_json_number(json, "samples", &v) == 1)
		samples = (unsigned)v;
	for (i = 0; i < 4; i++) {
		snprintf(key, sizeof(key), "f%u", i + 1);
		if (wh_json_number(json, key, &v) == 1)
			f[i] = v;
		snprintf(key, sizeof(key), "a%u", i + 1);
		if (wh_json_number(json, key, &v) == 1 && v >= 0 && v <= 1)
			a[i] = v;
	}
	if (!(rate >= 1000 && rate <= 1e6) || sub > 4 || TX_CORE_HZ / rate < (720U << sub) || words < 1 || words > 8 ||
	    samples < 2 || samples > TXP_RING_SAMPLES) {
		snprintf(err, len, "rate 1 k..1 MHz with rate << subshift <= 1 MHz, words 1..8, samples 2..%u", TXP_RING_SAMPLES);
		return -1;
	}
	pthread_mutex_lock(&tx.lock);
	keyed = tx.keyed && !tx.unkey_posted && !tx.checking && !tx.hopping;
	band = tx.band;
	chain = tx.chain;
	if (keyed)
		tx.looping = 1;
	pthread_mutex_unlock(&tx.lock);
	if (!keyed) {
		snprintf(err, len, "key the transmitter first (op tx, mode tone), and wait for its check");
		return -1;
	}
	for (i = 0; i < 100; i++) {	/* the feeder stops its player */
		pthread_mutex_lock(&tx.lock);
		playing = tx.playing;
		pthread_mutex_unlock(&tx.lock);
		if (!playing)
			break;
		nap(0.005);
	}
	for (n = 0; n < samples; n++) {
		re = im = 0;
		for (j = 0; j < 4; j++) {
			double ph = 2 * WEBDSP_PI * llround(f[j] * samples / rate) * n / samples;

			re += a[j] * cos(ph);
			im += a[j] * sin(ph);
		}
		v = sqrt(re * re + im * im);
		peak = v > peak ? v : peak;
		ring[n] = 0;
	}
	for (n = 0; n < samples && peak > 0; n++) {
		re = im = 0;
		for (j = 0; j < 4; j++) {
			double ph = 2 * WEBDSP_PI * llround(f[j] * samples / rate) * n / samples;

			re += a[j] * cos(ph);
			im += a[j] * sin(ph);
		}
		ring[n] = (uint16_t)((uint8_t)(int8_t)lrint(re * 120 / peak) | (uint16_t)(uint8_t)(int8_t)lrint(im * 120 / peak) << 8);
	}
	w[0][0] = TXP_CTL;
	w[0][1] = 0;
	if (tx_io((const uint32_t (*)[2])w, 1, 0, 0, NULL))
		goto out;
	for (n = 0; n < (samples + 1) / 2; ) {
		for (k = 0; k < WR_IOCTL_WORDS && n < (samples + 1) / 2; k++, n++) {
			w[k][0] = TXP_RING + 4 * n;
			w[k][1] = (uint32_t)ring[2 * n] | (2 * n + 1 < samples ? (uint32_t)ring[2 * n + 1] << 16 : 0);
		}
		if (tx_io((const uint32_t (*)[2])w, k, 0, 0, NULL))
			goto out;
	}
	{
		uint32_t setup[][2] = {
			{ TXP_RD, 0 }, { TXP_WR, 0 }, { TXP_PERIOD, (uint32_t)lrint(TX_CORE_HZ / rate) },
			{ TXP_ADDR_I, webtx_rfintf(band, chain, 0x660) }, { TXP_ADDR_Q, webtx_rfintf(band, chain, 0x680) },
			{ TXP_WORDS, words }, { TXP_SUBSHIFT, sub }, { TXP_UNDERRUNS, 0 }, { TXP_LATE, 0 },
			{ TXP_ZERO, 0 }, { TXP_LOOP, samples }, { TXP_CTL, TXP_RUN_MAGIC },
		};

		pthread_mutex_lock(&tx.lock);
		setup[9][1] = (uint32_t)(uint8_t)(int8_t)tx.m.zero_i | (uint32_t)(uint8_t)(int8_t)tx.m.zero_q << 8;
		/* under the lock: an unkey cannot slip in and be overtaken by this start */
		if (tx.keyed && !tx.unkey_posted && !tx_io((const uint32_t (*)[2])setup, sizeof(setup) / sizeof(setup[0]), 0, 0, NULL))
			ok = 1;
		pthread_mutex_unlock(&tx.lock);
	}
	say("tx: loop of %u samples at %.0f Hz, subshift %u, %u words", samples, rate, sub, words);
out:
	if (!ok) {
		snprintf(err, len, "the player could not be set up");
		return -1;
	}
	return 0;
}

#define WR_RF_HOLD 8			/* probe_page.h RF_HOLD: the synthesizer's words alone, no lock */
#define WR_C_DELAY 4			/* probe_page.h CTL_OP_DELAY: arg (bits 12..31) microseconds */
#define WR_RF_HOLD_REACH_HZ 16e6	/* how far from its lock (MT7977; RF_HOLD_REACH_MHZ) */

static int tx_hop(const char *json, char *err, size_t len)
{
	static struct webtx hl;
	char text[WEBTX_HELL_TEXT_MAX + 1] = "";
	double centre, width = 20e6, row_ms = 1000, power = 0, v, df, mid, t0, row_end, hops = 0, fillw = 0.8;
	int band = -1, repeat = 0, flag, stopped = 0, rx = R.band;
	unsigned chars = 8, pa, n, x, k, fill = 8, np, dwell_us = 0;
	int i, dir, holding, locked_centre;
	static int64_t pos[WEBTX_HELL_COLS_MAX * 16];
	int64_t was_lo, park;
	uint8_t row[WEBTX_HELL_COLS_MAX];

	if (wr_require_loaded(&R)) {
		snprintf(err, len, "%s", R.err);
		return -1;
	}
	if (tx_keyed()) {
		snprintf(err, len, "the transmitter is in use");
		return -1;
	}
	centre = (double)R.b[rx].lo_hz;
	wh_json_number(json, "band", &v) == 1 ? (band = (int)v) : (band = rx == 1 ? 2 : 1);
	wh_json_number(json, "center_hz", &centre);
	if (wh_json_number(json, "width_hz", &v) == 1)
		width = v;
	if (wh_json_number(json, "row_ms", &v) == 1)
		row_ms = v;
	if (wh_json_number(json, "chars", &v) == 1 && v >= 1 && v <= WEBTX_HELL_LINE_MAX)
		chars = (unsigned)v;
	if (wh_json_number(json, "power", &v) == 1 && v <= 0 && v >= WEBTX_POWER_MIN_DB)
		power = v;
	if (wh_json_number(json, "dwell_us", &v) == 1 && v >= 0 && v <= 20000)
		dwell_us = (unsigned)v;	/* between two hops in the WM's program (0: as fast as it runs them) */
	if (wh_json_number(json, "fill", &v) == 1 && v >= 1 && v <= 16)
		fill = (unsigned)v;	/* frequencies a column: its stroke that much wider than one carrier */
	if (wh_json_bool(json, "repeat", &flag) == 1)
		repeat = flag;
	wh_json(json, "text", text, sizeof(text));
	if (rx < 1 || band < 1 || band > 2 || band == rx) {
		snprintf(err, len, "a wide HELL needs the receiver on 5 or 6 GHz (an MT7977) and the other of them "
			 "transmitting: band 1 or 2, not the receiver's");
		return -1;
	}
	if (!(width >= 100e3 && width <= 400e6) || !(row_ms >= 20 && row_ms <= 5000)) {
		snprintf(err, len, "width_hz 100 kHz..400 MHz, row_ms 20..5000");
		return -1;
	}
	if (centre - width / 2 < wr_lo_range[band][0] || centre + width / 2 > wr_lo_range[band][1]) {
		snprintf(err, len, "the text (%.3f-%.3f MHz) is outside band %d's synthesizer (%.0f-%.0f MHz)",
			 (centre - width / 2) / 1e6, (centre + width / 2) / 1e6, band, wr_lo_range[band][0] / 1e6,
			 wr_lo_range[band][1] / 1e6);
		return -1;
	}
	/* where it parks: past the receiver's band, on the side with room */
	park = (int64_t)(R.b[rx].lo_hz + R.b[rx].sample_rate * 0.6 + 2e6);
	if (park > wr_lo_range[band][1])
		park = (int64_t)(R.b[rx].lo_hz - R.b[rx].sample_rate * 0.6 - 2e6);
	{
		double a = centre - width / 2 - 1e6, b = centre + width / 2 + 1e6;
		char ranges[400];

		a = park < a ? (double)park - 1e6 : a;
		b = park > b ? (double)park + 1e6 : b;
		if (webtx_allowed(WEBTX_RULES, a, b, ranges, sizeof(ranges))) {
			snprintf(err, len, "%.6f-%.6f MHz (the text and where it parks) is outside the ranges "
				 WEBTX_RULES " allows: %s", a / 1e6, b / 1e6, ranges[0] ? ranges : "none");
			return -1;
		}
	}
	webtx_init(&hl);
	hl.mode = WEBTX_HELL;
	snprintf(hl.hell_text, sizeof(hl.hell_text), "%s", text);
	hl.hell_chars = chars;
	hl.hell_row_ms = row_ms;
	if (webtx_hell_start(&hl)) {
		snprintf(err, len, "HELL: no text, or more than %u lines of it", WEBTX_HELL_LINES_MAX);
		return -1;
	}
	df = width / hl.hell_ncols;
	mid = (hl.hell_ncols - 1) / 2.0;
	was_lo = R.b[band].lo_hz;
	/* key the band: a carrier (a constant on the DAC) */
	pthread_mutex_lock(&tx.lock);
	pa = tx_power_locked(band, power);
	webtx_flush(&tx.m);
	tx.m.mode = WEBTX_TONE;
	tx.m.tone_hz = 0;
	tx.m.offset_hz = 0;
	tx.m.zero_i = tx.m.zero_q = 0;
	tx.m.forced = 0;
	tx.band = band;
	tx.pa = pa;
	pthread_mutex_unlock(&tx.lock);
	if (wr_rf_tune(&R, band, wr_hw_hz(&R, park), NULL) < 0 || tx_key(band, tx.chain, pa, err, len)) {
		tx_restore();
		wr_rf_tune(&R, band, wr_hw_hz(&R, was_lo), NULL);
		if (!err[0])
			snprintf(err, len, "band %d's synthesizer did not answer", band);
		return -1;
	}
	pthread_mutex_lock(&tx.lock);
	tx.keyed = 1;
	tx.checking = 0;
	tx.verified = 0;
	tx.playing = 0;
	tx.unkey_posted = 0;
	tx.owner = worker_client;
	tx.owner_gen = worker_gen;
	tx.why[0] = 0;
	tx.hopping = 1;
	tx.hops_s = 0;
	tx.hop_status = 0;
	tx.hop_lo = centre - width / 2;
	tx.hop_hi = centre + width / 2;
	tx.keyed_at = tx.last_input = now();
	tx.m.hell_rows_total = hl.hell_rows_total;
	tx.m.hell_row_ms = row_ms;
	tx.m.hell_chars = chars;
	tx.m.hell_width = width;
	tx.m.hell_ncols = hl.hell_ncols;
	tx.m.hell_rows_sent = 0;
	tx.m.hell_done = 0;
	pthread_mutex_unlock(&tx.lock);
	say("tx: wide HELL on band %d, %.3f MHz +- %.3f MHz, %u columns, %u rows", band, centre / 1e6, width / 2e6,
	    hl.hell_ncols, hl.hell_rows_total);
	event("{\"event\":\"tx\",\"keyed\":true}");
	t0 = now();
	/* the hops move the synthesizer's words alone (HOLD: no new lock, a few MHz settle at once)
	 * while the text is within HOLD's reach of a lock on its centre; a full tune otherwise */
	holding = width / 2 + df < WR_RF_HOLD_REACH_HZ;
	locked_centre = 0;
	for (n = 0; !stopped; n++) {
		if (n == hl.hell_rows_total) {
			if (!repeat)
				break;
			n = 0;
		}
		webtx_hell_row(&hl, n, row);
		/* the row's frequencies: fill a lit column, left to right */
		for (x = 0, np = 0; x < hl.hell_ncols; x++)
			for (k = 0; row[x] && k < fill; k++)
				pos[np++] = (int64_t)llround(centre + (x - mid) * df +
							     (fill > 1 ? ((double)k / (fill - 1) - 0.5) * fillw * df : 0));
		row_end = now() + row_ms / 1000;
		if (!np) {
			wr_rf_tune(&R, band, wr_hw_hz(&R, park), NULL);
			locked_centre = 0;
		} else if (holding && !locked_centre) {
			wr_rf_tune(&R, band, wr_hw_hz(&R, (int64_t)llround(centre)), NULL);
			locked_centre = 1;
		}
		for (dir = 1, i = 0; !stopped && now() < row_end; ) {
			if (np && holding) {
				/* a program of HOLDs back to back (dwell_us apart): the WM runs them without
				 * waiting on the host, the loop gliding over the row's lit columns */
				static uint32_t prog[WR_CTL_MAX][4];
				uint32_t res, status;
				unsigned m = 0;

				while (m + (dwell_us ? 2 : 1) <= WR_CTL_MAX) {
					int64_t hz = wr_hw_hz(&R, pos[i]);

					prog[m][0] = WR_C_RF;
					prog[m][1] = WR_RF_HOLD | (uint32_t)band << 8;
					prog[m][2] = (uint32_t)hz;
					prog[m][3] = (uint32_t)((uint64_t)hz >> 32);
					m++;
					if (dwell_us) {
						prog[m][0] = WR_C_DELAY | (uint32_t)dwell_us << 12;
						prog[m][1] = prog[m][2] = prog[m][3] = 0;
						m++;
					}
					if (np > 1 && (i + dir < 0 || i + dir >= (int)np))
						dir = -dir;
					i = np > 1 ? i + dir : 0;
					hops++;
				}
				status = 0;
				if (wr_program(&R, (const uint32_t (*)[4])prog, m, &res, 1, &status, 2.0) || status) {
					holding = 0;	/* refused: full tunes from here */
					pthread_mutex_lock(&tx.lock);
					tx.hop_status = status ? status : 0xffffffffU;
					pthread_mutex_unlock(&tx.lock);
					say("tx: wide HELL: the HOLD program failed (status %#x): tuning instead", status);
				}
			} else if (np) {
				int64_t hz = wr_hw_hz(&R, pos[i]);

				wr_rf_tune(&R, band, hz, NULL);
				locked_centre = 0;
				hops++;
				if (np > 1 && (i + dir < 0 || i + dir >= (int)np))
					dir = -dir;
				i = np > 1 ? i + dir : 0;
			} else
				nap(0.01);
			pthread_mutex_lock(&tx.lock);
			stopped = !tx.keyed || tx.unkey_posted;
			pthread_mutex_unlock(&tx.lock);
		}
		pthread_mutex_lock(&tx.lock);
		tx.m.hell_rows_sent = n + 1;
		tx.hop_hold = holding;
		tx.hops_s = hops / (now() - t0);
		pthread_mutex_unlock(&tx.lock);
	}
	wr_rf_tune(&R, band, wr_hw_hz(&R, park), NULL);
	pthread_mutex_lock(&tx.lock);
	tx.hopping = 0;
	pthread_mutex_unlock(&tx.lock);
	tx_unkey(stopped ? "the page unkeyed" : "the HELL text was sent");
	wr_rf_tune(&R, band, wr_hw_hz(&R, was_lo), NULL);	/* the band's LO as it was */
	say("tx: wide HELL done, %.0f hops a second", hops / (now() - t0));
	return 0;
}

/* {"op":"txset", ...}: the DSP settings alone, no registers: at once, from any thread. */
static void tx_quick(const char *json, char *err, size_t len, const struct client *c)
{
	double v, offset;
	int mode, idx = c ? (int)(c - clients) : -1;
	double tone, dev;

	pthread_mutex_lock(&tx.lock);
	if (tx.keyed && tx.owner >= 0 && (idx != tx.owner || clients[idx].gen != tx.owner_gen)) {
		pthread_mutex_unlock(&tx.lock);
		snprintf(err, len, "another page holds the transmitter");
		return;
	}
	mode = tx.m.mode;
	tone = tx.m.tone_hz;
	dev = tx.m.fm_dev;
	offset = tx.m.offset_hz;
	tx_settings_locked(json, err, len);
	if (!err[0] && wh_json_number(json, "offset", &v) == 1 && fabs(v) <= 20000)
		offset = v;
	if (!err[0] && tx.keyed && tx_check(&tx.m, R.b[tx.band].lo_hz, offset, err, len)) {
		/* not there: what the request changed that moves the signal goes back */
		if (tx.m.mode != mode) {
			tx.m.mode = mode;
			webtx_flush(&tx.m);
		}
		tx.m.tone_hz = tone;
		tx.m.fm_dev = dev;
	} else if (!err[0]) {
		tx.m.offset_hz = offset;
	}
	pthread_mutex_unlock(&tx.lock);
}

/* A binary frame from a page: [type, 0, samples...]: 1 audio (int16 mono, TX_AUDIO_RATE), 2 I/Q
 * (int16 pairs, TX_RATE). Taken only from the page that keyed. */
static void tx_input(int index, const uint8_t *p, size_t n)
{
	static __thread int16_t s[WH_WS_IN_MAX / 2];
	size_t k = (n - 2) / 2;

	if (n < 4)
		return;
	memcpy(s, p + 2, k * 2);
	pthread_mutex_lock(&tx.lock);
	if (tx.keyed && tx.owner == index && clients[index].gen == tx.owner_gen) {
		if (p[0] == 1) {
			webtx_audio_push(&tx.m, s, (unsigned)k);
			if (webtx_wants_audio(tx.m.mode))
				tx.last_input = now();
		} else if (p[0] == 2) {
			webtx_iq_push(&tx.m, s, (unsigned)(k / 2));
			if (tx.m.mode == WEBTX_IQ)
				tx.last_input = now();
		}
	}
	pthread_mutex_unlock(&tx.lock);
}

static void tx_client_gone(int index, unsigned gen)
{
	int gone;

	pthread_mutex_lock(&tx.lock);
	gone = tx.keyed && tx.owner == index && tx.owner_gen == gen;
	pthread_mutex_unlock(&tx.lock);
	if (gone)
		tx_request_unkey("the page that keyed closed");
}

/* Feed the player: start it once keyed, keep TX_TARGET samples ahead of it, stop it once unkeyed;
 * and the watchdogs. */
static void *tx_thread(void *arg)
{
	static uint16_t buf[TXP_RING_SAMPLES];
	static uint32_t w[WR_IOCTL_WORDS][2];
	static unsigned rate = TX_RATE;

	(void)arg;
	for (;;) {
		uint32_t st[TXP_WORDS_READ], fill, want, i, target;
		int keyed, playing, chain, band;
		const char *stop = NULL;
		double t;

		nap(rate > 2 * TX_RATE ? 0.001 : 0.004);	/* a fast player's ring holds less time */
		pthread_mutex_lock(&tx.lock);
		if (tx.restore_due && !tx.keyed && now() > tx.restore_at) {
			tx.restore_at = now() + 2;
			pthread_mutex_unlock(&tx.lock);
			tx_restore();
			continue;
		}
		keyed = tx.keyed && !tx.unkey_posted && !tx.looping;
		playing = tx.playing;
		chain = tx.chain;
		band = tx.band;
		t = now();
		if (tx.checking)
			;
		else if (keyed && t - tx.keyed_at > tx.timeout_s)
			stop = "the transmission reached its time limit";
		else if (keyed && webtx_wants_audio(tx.m.mode) && t - tx.last_input > TX_NO_INPUT_S)
			stop = "no audio came from the page";
		else if (keyed && tx.m.mode == WEBTX_IQ && t - tx.last_input > TX_NO_INPUT_S)
			stop = "no I/Q came from the page";
		else if (keyed && tx.m.mode == WEBTX_HELL && tx.m.hell_done)
			stop = "the HELL text was sent";
		pthread_mutex_unlock(&tx.lock);
		if (stop) {
			tx_request_unkey(stop);
			keyed = 0;
		}
		if (!keyed) {
			if (playing) {
				w[0][0] = TXP_CTL;
				w[0][1] = 0;
				tx_io((const uint32_t (*)[2])w, 1, 0, 0, NULL);
				pthread_mutex_lock(&tx.lock);
				tx.playing = 0;
				pthread_mutex_unlock(&tx.lock);
			}
			continue;
		}
		if (!playing) {
			uint32_t setup[][2] = {
				{ TXP_CTL, 0 }, { TXP_RD, 0 }, { TXP_WR, 0 }, { TXP_PERIOD, 0 },
				{ TXP_ADDR_I, webtx_rfintf(band, chain, 0x660) }, { TXP_ADDR_Q, webtx_rfintf(band, chain, 0x680) },
				{ TXP_WORDS, 8 }, { TXP_SUBSHIFT, 0 }, { TXP_UNDERRUNS, 0 }, { TXP_LATE, 0 },
				{ TXP_ZERO, 0 }, { TXP_LOOP, 0 },
			};

			pthread_mutex_lock(&tx.lock);
			setup[10][1] = (uint32_t)(uint8_t)(int8_t)tx.m.zero_i | (uint32_t)(uint8_t)(int8_t)tx.m.zero_q << 8;
			rate = webtx_rate(&tx.m);	/* the mode's rate (HELL's own), kept for this playing */
			setup[3][1] = TX_CORE_HZ / rate;
			setup[7][1] = webtx_subshift(&tx.m);
			pthread_mutex_unlock(&tx.lock);
			if (tx_io((const uint32_t (*)[2])setup, sizeof(setup) / sizeof(setup[0]), 0, 0, NULL))
				continue;
			tx.wr = 0;
			st[5] = 0;
		} else if (tx_io(NULL, 0, TXP_BASE, TXP_WORDS_READ, st)) {
			continue;
		} else {
			pthread_mutex_lock(&tx.lock);
			tx.fw_underruns = st[6];
			tx.fw_state = st[7];
			tx.fw_late = st[10];
			pthread_mutex_unlock(&tx.lock);
			if (st[7] == TXP_ST_REFUSED) {
				tx_request_unkey("the firmware refused to play: its transmit unlock is not set");
				continue;
			}
		}
		fill = tx.wr - st[5];
		if (fill > TXP_RING_SAMPLES)
			fill = TXP_RING_SAMPLES;
		/* TX_TARGET is 40 ms at TX_RATE; a faster player keeps as much time ahead as the ring holds */
		target = (uint32_t)((uint64_t)TX_TARGET * rate / TX_RATE);
		if (target > TXP_RING_SAMPLES - 256)
			target = TXP_RING_SAMPLES - 256;
		want = fill < target ? (target - fill) & ~1U : 0;
		if (!want)
			continue;
		pthread_mutex_lock(&tx.lock);
		webtx_generate(&tx.m, buf, want);
		pthread_mutex_unlock(&tx.lock);
		for (i = 0; i < want;) {
			unsigned k = 0, j = i;

			while (k < WR_IOCTL_WORDS - 1 && j < want) {
				uint32_t at = (tx.wr + j) % TXP_RING_SAMPLES;	/* even: whole words */

				w[k][0] = TXP_RING + 2 * at;
				w[k][1] = (uint32_t)buf[j] | (uint32_t)buf[j + 1] << 16;
				k++;
				j += 2;
			}
			w[k][0] = TXP_WR;
			w[k][1] = tx.wr + j;
			if (tx_io((const uint32_t (*)[2])w, k + 1, 0, 0, NULL))
				break;
			i = j;		/* only what reached the ring counts */
		}
		tx.wr += i;
		if (!playing) {
			w[0][0] = TXP_CTL;
			w[0][1] = TXP_RUN_MAGIC;
			/* under the lock: an unkey cannot slip in between and have its restore run first */
			pthread_mutex_lock(&tx.lock);
			if (tx.keyed && !tx.unkey_posted && !tx_io((const uint32_t (*)[2])w, 1, 0, 0, NULL))
				tx.playing = 1;
			pthread_mutex_unlock(&tx.lock);
		}
	}
	return NULL;
}

/* The transmitter's state, a JSON member. */
static void tx_json(struct wr_text *t)
{
	char ranges[400];
	int allowed;
	double fifo;

	allowed = webtx_allowed(WEBTX_RULES, 0, 0, ranges, sizeof(ranges)) >= 0;
	pthread_mutex_lock(&tx.lock);
	fifo = webtx_wants_audio(tx.m.mode) ? (tx.m.a_wr - tx.m.a_rd) * 1000.0 / TX_AUDIO_RATE
	       : tx.m.mode == WEBTX_IQ ? (tx.m.q_wr - tx.m.q_rd) * 1000.0 / TX_RATE : 0;
	wr_put(t, ",\"tx\":{\"allowed\":%s,\"ranges\":\"%s\",\"keyed\":%s,\"playing\":%s,\"band\":%d,\"chain\":%d,"
	       "\"mode\":\"%s\",\"offset_hz\":%.1f,\"lo_hz\":%lld,\"power_db\":%.1f,\"pa\":%u,\"secs\":%.1f,"
	       "\"peak\":%.3f,\"mic_peak\":%.3f,\"fifo_ms\":%.0f,\"underruns\":%u,\"late\":%u,\"short\":%u,"
	       "\"limit_s\":%.0f,\"checking\":%s,\"verified\":%s,\"tries\":%d,\"carrier_db\":%.1f,"
	       "\"null_db\":%.1f,\"zero\":[%d,%d],\"dither\":%s,\"rate_ppm\":%.0f,\"iq_gain\":%.2f,\"iq_phase\":%.2f,\"restore_due\":%s,\"why\":",
	       allowed ? "true" : "false", ranges, tx.keyed ? "true" : "false", tx.playing ? "true" : "false",
	       tx.keyed ? tx.band : R.band, tx.chain, webtx_mode_names[tx.m.mode], tx.m.offset_hz,
	       (long long)R.b[tx.keyed ? tx.band : R.band].lo_hz, tx.power_db, tx.pa,
	       tx.keyed ? now() - tx.keyed_at : 0.0, tx.m.peak, tx.m.audio_peak, fifo, tx.fw_underruns, tx.fw_late,
	       tx.m.audio_short + tx.m.iq_short, tx.timeout_s, tx.checking ? "true" : "false",
	       tx.verified ? "true" : "false", tx.tries, tx.carrier_db, tx.null_db, tx.m.zero_i, tx.m.zero_q,
	       tx.m.dither ? "true" : "false", tx.m.a_ratio ? (tx.m.a_ratio - 1) * 1e6 : 0.0, tx.m.iq_gain_db, tx.m.iq_phase_deg,
	       tx.restore_due ? "true" : "false");
	wr_put_string(t, tx.why);
	wr_put(t, ",\"stream\":{\"on\":%s,\"rate\":%.0f,\"port\":%u,\"rx\":%llu,\"pushed\":%llu,\"drops\":%llu,"
	       "\"under\":%u,\"played\":%u,\"from\":", tx.streaming ? "true" : "false", tx.st_rate, tx.st_port,
	       (unsigned long long)tx.st_rx, (unsigned long long)tx.st_pushed, (unsigned long long)tx.st_drops, tx.st_under,
	       tx.st_played);
	wr_put_string(t, tx.st_from);
	wr_put(t, "}");
	wr_put(t, ",\"hell\":{\"rate\":%u,\"width\":%.0f,\"row_ms\":%.0f,\"chars\":%u,\"rows\":%u,\"sent\":%u,"
	       "\"left_s\":%.1f,\"col_hz\":%.1f,\"hopping\":%s,\"hops_s\":%.0f,\"lo\":%.0f,\"hi\":%.0f,\"hold\":%d,\"hold_status\":%u}}", tx.m.hell_rate, tx.m.hell_width, tx.m.hell_row_ms, tx.m.hell_chars,
	       tx.m.hell_rows_total, tx.m.hell_rows_sent,
	       (tx.m.mode == WEBTX_HELL || tx.hopping) && tx.keyed && !tx.m.hell_done
	       ? (tx.m.hell_rows_total + 1.0 - tx.m.hell_rows_sent) * tx.m.hell_row_ms / 1000 : 0.0,
	       tx.m.hell_ncols ? tx.m.hell_width / tx.m.hell_ncols : 0.0, tx.hopping ? "true" : "false", tx.hops_s, tx.hop_lo, tx.hop_hi, tx.hop_hold, tx.hop_status);
	tx.m.peak = 0;
	tx.m.audio_peak = 0;
	pthread_mutex_unlock(&tx.lock);
}

/* One request on the radio's worker: its reply into t. */
static void worker_command(const char *json, struct wr_text *t)
{
	static char extra[REPLY_MAX - 6000];
	struct wr_text x = { extra, sizeof(extra), 0 };
	struct wr_request q;
	char op[24] = "", err[WR_ERR] = "";
	double v, w, u;
	int flag, rc = 0;

	memset(&q, 0, sizeof(q));
	extra[0] = 0;
	wh_json(json, "op", op, sizeof(op));
	if (tx_keyed() && (!strcmp(op, "load") || !strcmp(op, "configure") || !strcmp(op, "tune") || !strcmp(op, "ppm") ||
			   !strcmp(op, "restart")))
		tx_unkey("the radio was retuned or reloaded");
	if (!strcmp(op, "tx")) {
		if (tx_command(json, err, sizeof(err)))
			reply_error(t, json, err);
		else
			reply_ok(t, json, NULL);
		return;
	}
	if (!strcmp(op, "txstream")) {
		if (tx_stream(json, err, sizeof(err)))
			reply_error(t, json, err);
		else
			reply_ok(t, json, NULL);
		return;
	}
	if (!strcmp(op, "txloop")) {
		if (tx_loop(json, err, sizeof(err)))
			reply_error(t, json, err);
		else
			reply_ok(t, json, NULL);
		return;
	}
	if (!strcmp(op, "txhop")) {
		if (tx_hop(json, err, sizeof(err)))
			reply_error(t, json, err);
		else
			reply_ok(t, json, NULL);
		return;
	}
	if (!strcmp(op, "load")) {
		q.what = WR_LOAD;
		q.band = wh_json_number(json, "band", &v) == 1 ? (int)v : -1;
		rc = wr_run(&R, &q);
	} else if (!strcmp(op, "configure")) {
		q.what = WR_CONFIGURE;
		q.band = wh_json_number(json, "band", &v) == 1 ? (int)v : R.band;
		q.sample_rate = wh_json_number(json, "sample_rate", &v) == 1 ? (uint32_t)v : 0;
		q.hz = wh_json_number(json, "lo_hz", &v) == 1 ? (int64_t)llround(v) : 0;
		rc = wr_run(&R, &q);
	} else if (!strcmp(op, "start") || !strcmp(op, "stop")) {
		q.what = op[2] == 'a' ? WR_START : WR_STOP;
		rc = wr_run(&R, &q);
	} else if (!strcmp(op, "ppm")) {
		/* the radio's crystal error, ppm (+: it runs fast): kept in WEB_PPM_FILE; the active
		 * band's LO set again for it */
		FILE *f;

		if (wh_json_number(json, "ppm", &v) != 1 || fabs(v) > 50) {
			reply_error(t, json, "ppm: a number, -50..50");
			return;
		}
		R.ppm = v;
		if ((f = fopen(WEB_PPM_FILE, "w"))) {
			fprintf(f, "%.3f\n", v);
			fclose(f);
		}
		if (R.loaded > 0) {
			q.what = WR_TUNE;
			q.hz = R.b[R.band].lo_hz;
			rc = wr_run(&R, &q);
		}
	} else if (!strcmp(op, "tune")) {
		q.what = WR_TUNE;
		if (wh_json_number(json, "hz", &v) != 1) {
			reply_error(t, json, "tune: hz");
			return;
		}
		q.hz = (int64_t)llround(v);
		rc = wr_run(&R, &q);
	} else if (!strcmp(op, "gain")) {
		q.what = WR_GAIN;
		q.agc = wh_json_bool(json, "agc", &flag) == 1 && flag;
		q.lna = wh_json_number(json, "lna", &v) == 1 ? (int)v : -1;
		q.lpf = wh_json_number(json, "lpf", &v) == 1 ? (int)v : -1;
		rc = wr_run(&R, &q);
	} else if (!strcmp(op, "filter")) {
		q.what = WR_FILTER;
		q.mhz = wh_json_number(json, "mhz", &v) == 1 ? (int)v : 0;	/* 0: follow the sample rate */
		rc = wr_run(&R, &q);
	} else if (!strcmp(op, "occupancy")) {
		wr_put(&x, "\"occupancy\":");
		R.err[0] = 0;
		rc = wr_occupancy(&R, wh_json_number(json, "seconds", &v) == 1 ? v : 1.0,
				  wh_json_number(json, "per_second", &w) == 1 ? (unsigned)w : 100,
				  wh_json_number(json, "threshold_db", &u) == 1 ? u : 6.0, &x);
	} else if (!strcmp(op, "poll")) {
		wr_poll(&R);
		return;
	} else if (!strcmp(op, "parts")) {
		parts_json(&x);
	} else if (!strcmp(op, "gps") || !strcmp(op, "efr32")) {
		rc = switch_part(op[0] == 'g' ? "w1700k-gps" : "w1700k-efr32", json, err, sizeof(err));
		if (rc) {
			reply_error(t, json, err);
			return;
		}
		parts_json(&x);
	} else if (!strcmp(op, "efr32_identify")) {
		wr_put(&x, "\"efr32\":");
		if (efr32_identify(&x, err, sizeof(err))) {
			reply_error(t, json, err);
			return;
		}
	} else if (!strcmp(op, "restart")) {
		char *argv[] = { "/sbin/reboot", NULL };
		char out[256];

		/* the stream is wound down first, so that the radio is left at rest */
		q.what = WR_STOP;
		wr_run(&R, &q);
		reply_ok(t, json, "\"restarting\":true");
		event("{\"event\":\"restarting\"}");
		nap(1);
		run_capture(argv, out, sizeof(out), 20);
		return;
	} else {
		reply_error(t, json, "unknown op");
		return;
	}
	if (rc)
		reply_error(t, json, R.err[0] ? R.err : "failed");
	else
		reply_ok(t, json, extra[0] ? extra : NULL);
}

struct job {
	struct job *next;
	char json[WH_WS_IN_MAX + 1];
	int client;		/* the page that asked, or -1: somebody waits for `done` */
	unsigned gen;
	char *reply;
	int done;
};

static struct job *jobs, *jobs_tail;
static pthread_mutex_t jobs_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t jobs_new = PTHREAD_COND_INITIALIZER, jobs_done = PTHREAD_COND_INITIALIZER;

static void job_post(struct job *j)
{
	pthread_mutex_lock(&jobs_lock);
	j->next = NULL;
	if (jobs_tail)
		jobs_tail->next = j;
	else
		jobs = j;
	jobs_tail = j;
	pthread_cond_signal(&jobs_new);
	pthread_mutex_unlock(&jobs_lock);
}

static void tx_request_unkey(const char *why)
{
	struct job *j;
	int posted;

	uint32_t quiet[2][2] = { { TXP_CTL, 0 }, { 0, 0 } };
	int keyed;

	pthread_mutex_lock(&tx.lock);
	posted = tx.unkey_posted;
	tx.unkey_posted = 1;
	keyed = tx.keyed;
	quiet[1][0] = webtx_bn(tx.band, 0xa004);
	pthread_mutex_unlock(&tx.lock);
	/* At once, not behind whatever the worker is doing: the player stopped and the generator's
	 * datapath down (the TX LO-leakage words then reach nothing). The worker puts the rest back. */
	if (keyed && !posted)
		tx_io((const uint32_t (*)[2])quiet, 2, 0, 0, NULL);
	if (posted || !(j = calloc(1, sizeof(*j))))
		return;
	snprintf(j->json, sizeof(j->json), "{\"op\":\"tx\",\"on\":false,\"why\":\"%.120s\"}", why);
	j->client = -2;		/* nobody waits: the worker frees it */
	job_post(j);
}

static void *worker_thread(void *arg)
{
	static char reply[REPLY_MAX];

	(void)arg;
	pin_to(-1);
	for (;;) {
		struct wr_text t = { reply, sizeof(reply), 0 };
		struct job *j;

		pthread_mutex_lock(&jobs_lock);
		while (!jobs)
			pthread_cond_wait(&jobs_new, &jobs_lock);
		j = jobs;
		jobs = j->next;
		if (!jobs)
			jobs_tail = NULL;
		pthread_mutex_unlock(&jobs_lock);
		reply[0] = 0;
		worker_client = j->client;
		worker_gen = j->gen;
		worker_command(j->json, &t);
		if (j->client == -2) {
			free(j);
			continue;
		}
		if (t.overflow)
			snprintf(reply, sizeof(reply), "{\"ok\":false,\"error\":\"the reply did not fit\"}");
		if (j->client >= 0) {
			pthread_mutex_lock(&clients_lock);
			if (reply[0] && clients[j->client].used && clients[j->client].gen == j->gen)
				client_queue(&clients[j->client], K_TEXT, WH_WS_TEXT, reply, strlen(reply), NULL, 0);
			pthread_mutex_unlock(&clients_lock);
			free(j);
		} else {
			pthread_mutex_lock(&jobs_lock);
			j->reply = strdup(reply);
			j->done = 1;
			pthread_cond_broadcast(&jobs_done);
			pthread_mutex_unlock(&jobs_lock);
		}
	}
	return NULL;
}

/* A request from client `index` (or -1: over plain HTTP, waited for): the reply to send now, or
 * NULL when the worker will send it to the page. The caller frees it. */
static char *command(const char *json, int index)
{
	char op[24] = "", *reply = malloc(REPLY_MAX);
	struct wr_text t = { reply, REPLY_MAX, 0 };
	struct job *j;

	if (!reply)
		return NULL;
	if (wh_json(json, "op", op, sizeof(op)) != 's') {
		reply_error(&t, json, "a request is a JSON object with an op");
		return reply;
	}
	if (quick_command(json, op, index >= 0 ? &clients[index] : NULL, &t))
		return reply;
	j = calloc(1, sizeof(*j));
	if (!j || strlen(json) > WH_WS_IN_MAX) {
		free(j);
		reply_error(&t, json, "the request is too long");
		return reply;
	}
	strcpy(j->json, json);
	j->client = index;
	if (index >= 0) {
		j->gen = clients[index].gen;
		job_post(j);
		free(reply);
		return NULL;
	}
	job_post(j);
	pthread_mutex_lock(&jobs_lock);
	while (!j->done)
		pthread_cond_wait(&jobs_done, &jobs_lock);
	pthread_mutex_unlock(&jobs_lock);
	free(reply);
	reply = j->reply;
	free(j);
	return reply;
}

/* ---- statistics, once a second, to every page ---- */

/* ---- the board monitor (NCT7802 on I2C0, include/hw/an7581/w1700k_board.h) and the SoC sensor ---- */

/* An integer from a sysfs file; -1 if it cannot be read. */
static long read_long(const char *path)
{
	FILE *f = fopen(path, "r");
	long v = -1;

	if (f) {
		if (fscanf(f, "%ld", &v) != 1)
			v = -1;
		fclose(f);
	}
	return v;
}

/* The board monitor's hwmon directory ("" when there is none), looked up by its driver's name. */
static void board_hwmon(char *dir, size_t size)
{
	DIR *d = opendir("/sys/class/hwmon");
	struct dirent *e;

	dir[0] = 0;
	while (d && (e = readdir(d))) {
		char path[256], name[32] = "";
		FILE *f;

		if (e->d_name[0] == '.' || strlen(e->d_name) > 32)
			continue;
		snprintf(path, sizeof(path), "/sys/class/hwmon/%.32s/name", e->d_name);
		if (!(f = fopen(path, "r")))
			continue;
		if (fgets(name, sizeof(name), f) && !strncmp(name, "nct7802", 7))
			snprintf(dir, size, "/sys/class/hwmon/%.32s", e->d_name);
		fclose(f);
		if (dir[0])
			break;
	}
	if (d)
		closedir(d);
}

/* The fan's speed and the temperatures, as JSON members (null for what is not there): the board
 * monitor's fan 1 and its local sensor (temp1; its second remote sensor is not connected and reads
 * 127 C), and the SoC's own sensor (thermal zone 0). */
static void board_json(struct wr_text *t)
{
	static char dir[128];
	static int looked;
	char path[192];
	long rpm = -1, board = -1, soc;

	if (!looked) {
		board_hwmon(dir, sizeof(dir));
		looked = 1;
	}
	if (dir[0]) {
		snprintf(path, sizeof(path), "%s/fan1_input", dir);
		rpm = read_long(path);
		snprintf(path, sizeof(path), "%s/temp1_input", dir);
		board = read_long(path);
	}
	soc = read_long("/sys/class/thermal/thermal_zone0/temp");
	wr_put(t, ",\"board\":{");
	if (rpm >= 0)
		wr_put(t, "\"fan_rpm\":%ld", rpm);
	else
		wr_put(t, "\"fan_rpm\":null");
	if (board > -100000)
		wr_put(t, ",\"board_c\":%.1f", board / 1000.0);
	else
		wr_put(t, ",\"board_c\":null");
	if (soc > -100000)
		wr_put(t, ",\"soc_c\":%.1f}", soc / 1000.0);
	else
		wr_put(t, ",\"soc_c\":null}");
}

static void *stats_thread(void *arg)
{
	unsigned long long last[8][2] = { { 0 } };
	uint64_t last_completed = 0;
	double last_time = now();
	unsigned tick = 0;

	(void)arg;
	pin_to(-1);
	for (;;) {
		char json[4096], line[256];	/* the transmitter alone is ~1 KiB */
		struct wr_text t = { json, sizeof(json), 0 };
		FILE *f = fopen("/proc/stat", "r");
		uint64_t completed = 0;
		struct live at;
		double tnow, msps;
		int cpu;

		nap(1);
		wr_put(&t, "{\"event\":\"stats\",\"cpu\":[");
		while (f && fgets(line, sizeof(line), f)) {
			unsigned long long v[8] = { 0 }, total = 0, idle;
			int k;

			if (sscanf(line, "cpu%d %llu %llu %llu %llu %llu %llu %llu %llu", &cpu, &v[0], &v[1], &v[2], &v[3],
				   &v[4], &v[5], &v[6], &v[7]) < 5 || cpu < 0 || cpu >= 8)
				continue;
			for (k = 0; k < 8; k++)
				total += v[k];
			idle = v[3] + v[4];
			wr_put(&t, "%s%.0f", cpu ? "," : "", total > last[cpu][0]
			       ? 100.0 * (1 - (double)(idle - last[cpu][1]) / (double)(total - last[cpu][0])) : 0.0);
			last[cpu][0] = total;
			last[cpu][1] = idle;
		}
		if (f)
			fclose(f);
		pthread_mutex_lock(&state_lock);
		at = live;
		pthread_mutex_unlock(&state_lock);
		pthread_rwlock_rdlock(&ring_lock);
		if (ring.h)
			completed = ring_completed();
		pthread_rwlock_unlock(&ring_lock);
		tnow = now();
		msps = at.streaming && completed >= last_completed
		     ? (double)(completed - last_completed) * WEBDSP_SLICE_SAMPLES / (tnow - last_time) / 1e6 : 0;
		last_completed = completed;
		last_time = tnow;
		pthread_mutex_lock(&stats_lock);
		wr_put(&t, "],\"stream_msps\":%.2f,\"spectrum\":{\"fps\":%.1f,\"fft_ms\":%.3f,\"per_frame\":%u,\"cpu\":%.3f},"
		       "\"demod\":{\"running\":%s,\"cpu\":%.3f,\"helper_cpu\":%.3f,\"realtime\":%.4f,\"lag_ms\":%.1f,"
		       "\"gaps\":%llu,"
		       "\"slices\":%llu,\"skipped\":%llu,\"level_db\":%.1f,\"tuned_hz\":%.1f}", msps,
		       at.streaming ? stats.fps : 0.0, stats.fft_ms, stats.blocks, at.streaming ? stats.spectrum_cpu : 0.0,
		       wr_tri(stats.running), stats.cpu, stats.mix_cpu,
		       stats.realtime, stats.lag_ms, (unsigned long long)stats.gaps, (unsigned long long)stats.slices,
		       (unsigned long long)stats.skipped, stats.level_db, stats.tuned_hz);
		pthread_mutex_unlock(&stats_lock);
		board_json(&t);
		tx_json(&t);
		wr_put(&t, "}");
		broadcast_text(json, 0);
		/* a stream that ended by itself is noticed here */
		if (!(++tick % 2) && at.streaming) {
			struct job *j = calloc(1, sizeof(*j));

			if (j) {
				strcpy(j->json, "{\"op\":\"poll\"}");
				j->client = 0;
				j->gen = ~0U;	/* nobody's: no reply is sent */
				job_post(j);
			}
		}
	}
	return NULL;
}

/* ---- the unit's identity: token, key and certificate out of its ssh host key ---- */

static mbedtls_entropy_context entropy;
static mbedtls_ctr_drbg_context drbg;
static mbedtls_pk_context tls_key;
static mbedtls_x509_crt tls_cert;
static mbedtls_ssl_config tls_conf;
static char fingerprint[3 * 32 + 1];
static int identity_lasting;

static int derive(const uint8_t *secret, size_t len, const char *label, uint8_t out[32])
{
	return mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), secret, len, (const uint8_t *)label,
			       strlen(label), out);
}

static int identity(void)
{
	static uint8_t der[2048];
	uint8_t secret[4096], out[32], digest[32];
	mbedtls_x509write_cert crt;
	mbedtls_x509_san_list san;
	size_t len = 0;
	char label[48];
	int fd, n, i, rc;

	mbedtls_entropy_init(&entropy);
	mbedtls_ctr_drbg_init(&drbg);
	mbedtls_pk_init(&tls_key);
	mbedtls_x509_crt_init(&tls_cert);
	psa_crypto_init();
	if (mbedtls_ctr_drbg_seed(&drbg, mbedtls_entropy_func, &entropy, (const uint8_t *)"w1700k-web", 10))
		return -1;
	fd = open(cfg.host_key, O_RDONLY | O_CLOEXEC);
	if (fd >= 0) {
		ssize_t got = read(fd, secret, sizeof(secret));

		len = got > 0 ? (size_t)got : 0;
		close(fd);
	}
	identity_lasting = len >= 32;
	if (!identity_lasting) {	/* no host key in this root: an identity for this run only */
		len = 64;
		if (mbedtls_ctr_drbg_random(&drbg, secret, len))
			return -1;
	}
	if (derive(secret, len, "w1700k-web token 1", out))
		return -1;
	for (i = 0; i < (int)WH_TOKEN_CHARS / 2; i++)
		snprintf(token + 2 * i, 3, "%02x", out[i]);
	if (mbedtls_pk_setup(&tls_key, mbedtls_pk_info_from_type(MBEDTLS_PK_ECKEY)))
		return -1;
	for (n = 0;; n++) {	/* the first candidate that is a valid P-256 scalar: nearly always the first */
		snprintf(label, sizeof(label), "w1700k-web tls key %d", n);
		if (derive(secret, len, label, out))
			return -1;
		if (!mbedtls_ecp_read_key(MBEDTLS_ECP_DP_SECP256R1, mbedtls_pk_ec(tls_key), out, sizeof(out)))
			break;
		if (n > 16)
			return -1;
	}
	if (mbedtls_ecp_keypair_calc_public(mbedtls_pk_ec(tls_key), mbedtls_ctr_drbg_random, &drbg) ||
	    derive(secret, len, "w1700k-web certificate serial 1", out))
		return -1;
	mbedtls_platform_zeroize(secret, sizeof(secret));
	out[0] = (uint8_t)((out[0] & 0x7f) | 0x40);
	memset(&san, 0, sizeof(san));
	san.node.type = MBEDTLS_X509_SAN_DNS_NAME;
	san.node.san.unstructured_name.p = (unsigned char *)"w1700k-sdr";
	san.node.san.unstructured_name.len = 10;
	mbedtls_x509write_crt_init(&crt);
	mbedtls_x509write_crt_set_version(&crt, MBEDTLS_X509_CRT_VERSION_3);
	mbedtls_x509write_crt_set_md_alg(&crt, MBEDTLS_MD_SHA256);
	mbedtls_x509write_crt_set_subject_key(&crt, &tls_key);
	mbedtls_x509write_crt_set_issuer_key(&crt, &tls_key);
	/* The unit has no clock that holds the date: the certificate is valid for a span that is
	 * fixed, not counted from a start-up's idea of today. The signature is deterministic
	 * (RFC 6979), so every start makes the same certificate. */
	rc = mbedtls_x509write_crt_set_subject_name(&crt, "CN=w1700k-sdr,O=W1700K SDR") ||
	     mbedtls_x509write_crt_set_issuer_name(&crt, "CN=w1700k-sdr,O=W1700K SDR") ||
	     mbedtls_x509write_crt_set_serial_raw(&crt, out, 16) ||
	     mbedtls_x509write_crt_set_validity(&crt, "20240101000000", "20491231235959") ||
	     mbedtls_x509write_crt_set_basic_constraints(&crt, 0, -1) ||
	     mbedtls_x509write_crt_set_subject_alternative_name(&crt, &san);
	n = rc ? -1 : mbedtls_x509write_crt_der(&crt, der, sizeof(der), mbedtls_ctr_drbg_random, &drbg);
	mbedtls_x509write_crt_free(&crt);
	if (n <= 0 || mbedtls_x509_crt_parse_der(&tls_cert, der + sizeof(der) - n, (size_t)n))
		return -1;
	mbedtls_sha256(der + sizeof(der) - n, (size_t)n, digest, 0);
	for (i = 0; i < 32; i++)
		snprintf(fingerprint + 3 * i, 4, "%02X%s", digest[i], i < 31 ? ":" : "");
	mbedtls_ssl_config_init(&tls_conf);
	if (mbedtls_ssl_config_defaults(&tls_conf, MBEDTLS_SSL_IS_SERVER, MBEDTLS_SSL_TRANSPORT_STREAM,
					MBEDTLS_SSL_PRESET_DEFAULT))
		return -1;
	mbedtls_ssl_conf_rng(&tls_conf, mbedtls_ctr_drbg_random, &drbg);
	/* TLS 1.2 alone: one thread reads and writes a connection, with nothing after the handshake
	 * but the page's data. */
	mbedtls_ssl_conf_min_tls_version(&tls_conf, MBEDTLS_SSL_VERSION_TLS1_2);
	mbedtls_ssl_conf_max_tls_version(&tls_conf, MBEDTLS_SSL_VERSION_TLS1_2);
	return mbedtls_ssl_conf_own_cert(&tls_conf, &tls_cert, &tls_key) ? -1 : 0;
}

/* ---- connections ---- */

struct conn {
	int fd;
	mbedtls_ssl_context ssl;
};

static int bio_send(void *ctx, const unsigned char *buf, size_t len)
{
	ssize_t n = send(((struct conn *)ctx)->fd, buf, len, MSG_NOSIGNAL);

	if (n < 0)
		return errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR ? MBEDTLS_ERR_SSL_WANT_WRITE
									       : MBEDTLS_ERR_SSL_INTERNAL_ERROR;
	return (int)n;
}

static int bio_recv(void *ctx, unsigned char *buf, size_t len)
{
	ssize_t n = recv(((struct conn *)ctx)->fd, buf, len, 0);

	if (n < 0)
		return errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR ? MBEDTLS_ERR_SSL_WANT_READ
									       : MBEDTLS_ERR_SSL_INTERNAL_ERROR;
	return (int)n;
}

static int wait_fd(int fd, short events, int timeout_ms)
{
	struct pollfd p = { fd, events, 0 };

	return poll(&p, 1, timeout_ms) > 0;
}

/* Bytes read (at least one); 0 when none came in timeout_ms; -1 when the connection is over. */
static int tls_read(struct conn *c, uint8_t *buf, size_t len, int timeout_ms)
{
	double deadline = now() + timeout_ms / 1e3;

	for (;;) {
		int n = mbedtls_ssl_read(&c->ssl, buf, len), left = (int)((deadline - now()) * 1e3);

		if (n > 0)
			return n;
		if (n != MBEDTLS_ERR_SSL_WANT_READ && n != MBEDTLS_ERR_SSL_WANT_WRITE)
			return -1;
		if (left <= 0)
			return 0;
		wait_fd(c->fd, n == MBEDTLS_ERR_SSL_WANT_READ ? POLLIN : POLLOUT, left);
	}
}

static int tls_write(struct conn *c, const uint8_t *buf, size_t len)
{
	double deadline = now() + 10;

	while (len) {
		int n = mbedtls_ssl_write(&c->ssl, buf, len);

		if (n > 0) {
			buf += n;
			len -= (size_t)n;
			deadline = now() + 10;
			continue;
		}
		if ((n != MBEDTLS_ERR_SSL_WANT_READ && n != MBEDTLS_ERR_SSL_WANT_WRITE) || now() > deadline)
			return -1;
		wait_fd(c->fd, n == MBEDTLS_ERR_SSL_WANT_READ ? POLLIN : POLLOUT, 1000);
	}
	return 0;
}

static int respond(struct conn *c, int status, const char *type, const char *extra, const void *body, size_t len)
{
	const char *reason = status == 200 ? "OK" : status == 204 ? "No Content" : status == 400 ? "Bad Request"
			   : status == 401 ? "Unauthorized" : status == 403 ? "Forbidden" : status == 404 ? "Not Found" : status == 503 ? "Service Unavailable"
			   : status == 405 ? "Method Not Allowed" : "Error";
	char head[640];
	int n = snprintf(head, sizeof(head),
			 "HTTP/1.1 %d %s\r\nContent-Type: %s\r\nContent-Length: %zu\r\nCache-Control: no-store\r\n"
			 "X-Content-Type-Options: nosniff\r\nX-Frame-Options: DENY\r\nReferrer-Policy: no-referrer\r\n"
			 "Content-Security-Policy: default-src 'self'; connect-src 'self' wss:; img-src 'self' data:; "
			 "style-src 'self' 'unsafe-inline'\r\n%s\r\n", status, reason, type, len, extra ? extra : "");

	if (n <= 0 || (size_t)n >= sizeof(head) || tls_write(c, (const uint8_t *)head, (size_t)n))
		return -1;
	return len ? tls_write(c, body, len) : 0;
}

static int respond_json(struct conn *c, int status, const char *json)
{
	return respond(c, status, "application/json", NULL, json, strlen(json));
}

static int serve_file(struct conn *c, const char *name, const char *type)
{
	char path[256];
	struct stat st;
	uint8_t *data;
	int fd, rc;

	snprintf(path, sizeof(path), "%s/%s", cfg.web, name);
	fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0 || fstat(fd, &st) || st.st_size > (4 << 20) || !(data = malloc((size_t)st.st_size + 1))) {
		if (fd >= 0)
			close(fd);
		return respond(c, 404, "text/plain", NULL, "not found\n", 10);
	}
	rc = read(fd, data, (size_t)st.st_size) == st.st_size ? respond(c, 200, type, NULL, data, (size_t)st.st_size)
							       : -1;
	close(fd);
	free(data);
	return rc;
}

/* The page's socket, until either side closes it. */
static void websocket(struct conn *c, const struct wh_request *q)
{
	static const char guid[] = WH_WS_GUID;
	uint8_t sha[20], in[WH_WS_IN_MAX + 16];
	char joined[128], accept[40], head[256];
	size_t alen = 0, have = 0;
	struct client *me = NULL;
	int index, n;

	snprintf(joined, sizeof(joined), "%s%s", q->ws_key, guid);
	mbedtls_sha1((const uint8_t *)joined, strlen(joined), sha);
	mbedtls_base64_encode((unsigned char *)accept, sizeof(accept), &alen, sha, sizeof(sha));
	accept[alen] = 0;
	pthread_mutex_lock(&clients_lock);
	for (index = 0; index < CLIENTS_MAX; index++)
		if (!clients[index].used) {
			me = &clients[index];
			me->used = 1;
			me->gen++;
			me->want_spectrum = me->want_audio = me->want_gps = 0;
			me->texts = me->audios = 0;
			break;
		}
	pthread_mutex_unlock(&clients_lock);
	if (!me) {
		respond(c, 403, "text/plain", NULL, "too many pages are open\n", 24);
		return;
	}
	n = snprintf(head, sizeof(head), "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
		     "Connection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n", accept);
	if (tls_write(c, (const uint8_t *)head, (size_t)n))
		goto out;
	{
		char *hello = command("{\"op\":\"status\"}", -1);

		if (hello) {
			pthread_mutex_lock(&clients_lock);
			client_queue(me, K_TEXT, WH_WS_TEXT, hello, strlen(hello), NULL, 0);
			pthread_mutex_unlock(&clients_lock);
			free(hello);
		}
	}
	for (;;) {
		struct pollfd p[2] = { { c->fd, POLLIN, 0 }, { me->efd, POLLIN, 0 } };
		struct msg *m;
		uint64_t count;
		int got;

		if (!mbedtls_ssl_check_pending(&c->ssl) && poll(p, 2, 30000) == 0) {
			uint8_t ping[2];

			wh_ws_head(ping, WH_WS_PING, 0);
			if (tls_write(c, ping, 2))
				break;
			continue;
		}
		if (p[1].revents & POLLIN) {
			if (read(me->efd, &count, sizeof(count)) < 0) {
			}
		}
		for (;;) {
			pthread_mutex_lock(&me->lock);
			m = me->head;
			if (m) {
				me->head = m->next;
				if (!me->head)
					me->tail = NULL;
				me->audios -= m->kind == K_AUDIO;
				me->texts -= m->kind == K_TEXT;
			}
			pthread_mutex_unlock(&me->lock);
			if (!m)
				break;
			got = tls_write(c, m->data, m->len);
			free(m);
			if (got)
				goto out;
		}
		if (!(p[0].revents & (POLLIN | POLLHUP | POLLERR)) && !mbedtls_ssl_check_pending(&c->ssl))
			continue;
		got = tls_read(c, in + have, sizeof(in) - have, 0);
		if (got < 0)
			break;
		have += (size_t)got;
		for (;;) {
			uint8_t *payload;
			size_t plen;
			int opcode;
			long used = wh_ws_frame(in, have, &opcode, &payload, &plen);

			if (used < 0)
				goto out;
			if (!used)
				break;
			if (opcode == WH_WS_CLOSE)
				goto out;
			if (opcode == WH_WS_PING) {
				uint8_t pong[WH_WS_HEAD_MAX + 125];
				size_t hl = wh_ws_head(pong, WH_WS_PONG, plen > 125 ? 0 : plen);

				memcpy(pong + hl, payload, plen > 125 ? 0 : plen);
				if (tls_write(c, pong, hl + (plen > 125 ? 0 : plen)))
					goto out;
			} else if (opcode == WH_WS_TEXT) {
				char text[WH_WS_IN_MAX + 1], *reply;

				memcpy(text, payload, plen);
				text[plen] = 0;
				reply = command(text, index);
				if (reply) {
					pthread_mutex_lock(&clients_lock);
					client_queue(me, K_TEXT, WH_WS_TEXT, reply, strlen(reply), NULL, 0);
					pthread_mutex_unlock(&clients_lock);
					free(reply);
				}
			} else if (opcode == WH_WS_BINARY) {
				tx_input(index, payload, plen);
			}
			memmove(in, in + used, have - (size_t)used);
			have -= (size_t)used;
		}
	}
out:
	tx_client_gone(index, me->gen);
	pthread_mutex_lock(&clients_lock);
	me->used = 0;
	pthread_mutex_lock(&me->lock);
	while (me->head) {
		struct msg *m = me->head;

		me->head = m->next;
		free(m);
	}
	me->tail = NULL;
	pthread_mutex_unlock(&me->lock);
	pthread_mutex_unlock(&clients_lock);
}

/* GET /api/iq/N: the N (1..256) latest consecutive whole slices of the ring as they came from the
 * radio, for measurements made off the unit: a 32-byte header ("W1IQ", u32 version 1, f64 centre
 * Hz, u32 sample rate, u32 samples, u64 the first slice's completion number), then the samples as
 * int16 I, Q pairs (14-bit, sign-extended). 503 while no stream runs. */
static int serve_iq(struct conn *c, const char *arg)
{
	unsigned n = (unsigned)strtoul(arg, NULL, 10), i, k;
	size_t samples, len;
	uint8_t *out;
	int16_t *iq;
	struct live at;
	uint64_t first = 0;
	int ok = 0, rc;

	if (n < 1 || n > 256)
		return respond(c, 400, "text/plain", NULL, "1..256 slices\n", 14);
	samples = (size_t)n * WEBDSP_SLICE_SAMPLES;
	len = 32 + samples * 4;
	if (!(out = malloc(len)))
		return -1;
	pthread_mutex_lock(&state_lock);
	at = live;
	pthread_mutex_unlock(&state_lock);
	iq = (int16_t *)(out + 32);
	pthread_rwlock_rdlock(&ring_lock);
	if (ring.h && at.streaming) {
		uint64_t done = ring_completed();

		if (done > n + 2 && n < ring.slices) {
			first = done - n - 1;
			ok = 1;
			for (i = 0; i < n; i++)
				ok = ok && ring_full(first + i);
			for (i = 0; ok && i < n; i++) {
				const uint16_t *w = ring_slice(first + i);

				for (k = 0; k < WEBDSP_SLICE_SAMPLES; k++) {
					iq[2 * ((size_t)i * WEBDSP_SLICE_SAMPLES + k)] = (int16_t)webdsp_sext14(w[2 * k + 1]);
					iq[2 * ((size_t)i * WEBDSP_SLICE_SAMPLES + k) + 1] = (int16_t)webdsp_sext14(w[2 * k]);
				}
			}
			/* the slices must not have been overwritten while they were copied */
			ok = ok && ring_completed() < first + ring.slices;
		}
	}
	pthread_rwlock_unlock(&ring_lock);
	if (!ok) {
		free(out);
		return respond(c, 503, "text/plain", NULL, "no stream\n", 10);
	}
	{
		double centre = (double)at.lo_hz;
		uint32_t version = 1, rate = at.rate, count = (uint32_t)samples;

		memcpy(out, "W1IQ", 4);
		memcpy(out + 4, &version, 4);
		memcpy(out + 8, &centre, 8);
		memcpy(out + 16, &rate, 4);
		memcpy(out + 20, &count, 4);
		memcpy(out + 24, &first, 8);
	}
	rc = respond(c, 200, "application/octet-stream", NULL, out, len);
	free(out);
	return rc;
}

/* One request; 0 to go on with the connection, -1 to close it. */
static int serve(struct conn *c, const struct wh_request *q, const char *body)
{
	int get = !strcmp(q->method, "GET"), post = !strcmp(q->method, "POST");
	char text[64], cookie[200];

	if (get && (!strcmp(q->path, "/") || !strcmp(q->path, "/index.html")))
		return serve_file(c, "index.html", "text/html; charset=utf-8");
	if (get && !strcmp(q->path, "/app.js"))
		return serve_file(c, "app.js", "text/javascript; charset=utf-8");
	if (get && !strcmp(q->path, "/tx.js"))
		return serve_file(c, "tx.js", "text/javascript; charset=utf-8");
	if (get && !strcmp(q->path, "/app.css"))
		return serve_file(c, "app.css", "text/css; charset=utf-8");
	if (get && !strcmp(q->path, "/favicon.ico"))
		return respond(c, 204, "image/x-icon", NULL, NULL, 0);
	if (get && !strcmp(q->path, "/api/login"))
		return respond_json(c, 200, login_required ? "{\"ok\":true,\"required\":true}" :
				    "{\"ok\":true,\"required\":false}");
	if (post && !strcmp(q->path, "/api/login")) {
		if (wh_json(body, "token", text, sizeof(text)) == 's' && strlen(text) == WH_TOKEN_CHARS &&
		    wh_same(text, token, WH_TOKEN_CHARS)) {
			snprintf(cookie, sizeof(cookie),
				 "Set-Cookie: w1700k=%s; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=31536000\r\n", token);
			return respond(c, 200, "application/json", cookie, "{\"ok\":true}", 11);
		}
		nap(1);		/* a wrong token costs its sender a second */
		respond_json(c, 401, "{\"ok\":false,\"error\":\"that is not this unit's token\"}");
		return -1;
	}
	if (post && !strcmp(q->path, "/api/logout"))
		return respond(c, 200, "application/json",
			       "Set-Cookie: w1700k=; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=0\r\n", "{\"ok\":true}", 11);
	if (strncmp(q->path, "/api/", 5) && strcmp(q->path, "/ws"))
		return respond(c, 404, "text/plain", NULL, "not found\n", 10);
	/* everything from here reads or changes the receiver: with --login it wants the token; a
	 * browser's request from another site's page is refused either way */
	if (login_required && !wh_authorized(q, token))
		return respond_json(c, 401, "{\"ok\":false,\"error\":\"log in with this unit's token\"}");
	if (!wh_same_origin(q))
		return respond(c, 403, "text/plain", NULL, "another site's page\n", 20);
	if (get && !strcmp(q->path, "/ws")) {
		if (strcasecmp(q->upgrade, "websocket") || !q->ws_key[0])
			return respond(c, 400, "text/plain", NULL, "a WebSocket is expected here\n", 29);
		if (!wh_same_origin(q))
			return respond(c, 403, "text/plain", NULL, "another site's page\n", 20);
		websocket(c, q);
		return -1;
	}
	if (get && !strncmp(q->path, "/api/iq/", 8))
		return serve_iq(c, q->path + 8);
	if ((get && !strcmp(q->path, "/api/status")) || (post && !strcmp(q->path, "/api/cmd"))) {
		char *reply = command(get ? "{\"op\":\"status\"}" : body, -1);
		int rc = reply ? respond_json(c, 200, reply) : -1;

		free(reply);
		return rc;
	}
	return respond(c, 404, "text/plain", NULL, "not found\n", 10);
}

static int connections;
static pthread_mutex_t connections_lock = PTHREAD_MUTEX_INITIALIZER;

static void *connection_thread(void *arg)
{
	struct conn c = { .fd = (int)(intptr_t)arg };
	static __thread char buf[WH_HEAD_MAX + WH_BODY_MAX + 1];
	double deadline = now() + 10;
	size_t have = 0;
	int rc;

	pin_to(-1);
	mbedtls_ssl_init(&c.ssl);
	if (mbedtls_ssl_setup(&c.ssl, &tls_conf))
		goto out;
	mbedtls_ssl_set_bio(&c.ssl, &c, bio_send, bio_recv, NULL);
	while ((rc = mbedtls_ssl_handshake(&c.ssl))) {
		if ((rc != MBEDTLS_ERR_SSL_WANT_READ && rc != MBEDTLS_ERR_SSL_WANT_WRITE) || now() > deadline)
			goto out;
		wait_fd(c.fd, rc == MBEDTLS_ERR_SSL_WANT_READ ? POLLIN : POLLOUT, 1000);
	}
	for (;;) {
		struct wh_request q;
		size_t head, total;
		int n;

		while (!(head = wh_head_end(buf, have))) {
			if (have >= WH_HEAD_MAX)
				goto out;
			n = tls_read(&c, (uint8_t *)buf + have, WH_HEAD_MAX - have, 30000);
			if (n <= 0)
				goto out;
			have += (size_t)n;
		}
		if (wh_parse(buf, head, &q) || q.content_length > WH_BODY_MAX) {
			respond(&c, 400, "text/plain", NULL, "bad request\n", 12);
			goto out;
		}
		total = head + q.content_length;
		while (have < total) {
			n = tls_read(&c, (uint8_t *)buf + have, total - have, 10000);
			if (n <= 0)
				goto out;
			have += (size_t)n;
		}
		{
			char body[WH_BODY_MAX + 1];

			memcpy(body, buf + head, q.content_length);
			body[q.content_length] = 0;
			if (serve(&c, &q, body) || !q.keep_alive)
				break;
		}
		memmove(buf, buf + total, have - total);
		have -= total;
	}
	mbedtls_ssl_close_notify(&c.ssl);
out:
	mbedtls_ssl_free(&c.ssl);
	close(c.fd);
	pthread_mutex_lock(&connections_lock);
	connections--;
	pthread_mutex_unlock(&connections_lock);
	return NULL;
}

static int listen_on(int port)
{
	struct sockaddr_in6 addr = { .sin6_family = AF_INET6, .sin6_port = htons((uint16_t)port) };
	int fd = socket(AF_INET6, SOCK_STREAM | SOCK_CLOEXEC, 0), one = 1, zero = 0;

	if (fd < 0) {	/* a kernel without IPv6 */
		struct sockaddr_in a4 = { .sin_family = AF_INET, .sin_port = htons((uint16_t)port) };

		fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
		if (fd < 0)
			return -1;
		setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
		if (bind(fd, (struct sockaddr *)&a4, sizeof(a4)) || listen(fd, 16)) {
			close(fd);
			return -1;
		}
		return fd;
	}
	setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
	setsockopt(fd, IPPROTO_IPV6, IPV6_V6ONLY, &zero, sizeof(zero));
	if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) || listen(fd, 16)) {
		close(fd);
		return -1;
	}
	return fd;
}

/* ---- the checks a unit can run on itself ---- */

static void fill_noise(uint16_t *words, unsigned samples, unsigned seed)
{
	unsigned i;

	for (i = 0; i < 2 * samples; i++) {
		seed = seed * 1103515245U + 12345U;
		words[i] = (uint16_t)((seed >> 12) & 0x3fff);
	}
}

/* The NEON steps against their C twins, on every decimation: the mixer's sums bit for bit, the
 * low-pass to the rounding of its additions' order. */
static int selftest(void)
{
	static uint16_t words[2 * WEBDSP_SLICE_SAMPLES];
	static int32_t want[2][DDC_GROUPS_MAX];
	unsigned r, bad = 0, loose = 0, b, j, g;

	fill_noise(words, WEBDSP_SLICE_SAMPLES, 1);
	for (r = 64; r <= 512; r *= 2) {
		struct webdsp_ddc d;

		if (webdsp_ddc_init(&d, r, 1234567 % (int)(DDC_ROT * r / 2)))
			return 1;
		for (b = 0; b < WEBDSP_SLICE_SAMPLES / r; b++) {
			float p[DDC_SEGS][2], q[DDC_SEGS][2];

			webdsp_ddc_sums(&d, words + 2 * b * r, d.box, p);
			webdsp_ddc_box_c(&d, words + 2 * b * r, want);
			webdsp_ddc_sums_c(&d, want, q);
			for (g = 0; g < d.groups; g++)
				bad += d.box[0][g] != want[0][g] || d.box[1][g] != want[1][g];
			for (j = 0; j < DDC_SEGS; j++)
				loose += fabsf(p[j][0] - q[j][0]) > 1e-4f * (fabsf(q[j][0]) + 1e6f) ||
					 fabsf(p[j][1] - q[j][1]) > 1e-4f * (fabsf(q[j][1]) + 1e6f);
		}
		webdsp_ddc_free(&d);
	}
	printf("{\"at\":\"selftest\",\"neon\":%s,\"mixer_mismatches\":%u,\"lowpass_mismatches\":%u}\n",
#ifdef WEBDSP_NEON
	       "true",
#else
	       "false",
#endif
	       bad, loose);
	return bad || loose ? 1 : 0;
}

/* What one core does of each step, on samples in memory (no radio, no ring). */
static int bench(void)
{
	static uint16_t words[64][2 * WEBDSP_SLICE_SAMPLES];
	static float iq[64], x[2 * 8192];
	static int16_t audio[4096];
	unsigned r, i, n, mode;

	for (i = 0; i < 64; i++)
		fill_noise(words[i], WEBDSP_SLICE_SAMPLES, i + 1);
	for (r = 64; r <= 512; r *= 2) {
		struct webdsp_ddc d;
		double t0, t;
		unsigned rounds = 0;

		webdsp_ddc_init(&d, r, 777);
		t0 = now();
		do {
			for (i = 0; i < 64; i++)
				webdsp_ddc_slice(&d, words[i], iq);
			rounds++;
		} while ((t = now() - t0) < 0.5);
		printf("{\"at\":\"bench\",\"step\":\"ddc\",\"sample_rate\":%u,\"msps_per_core\":%.1f}\n", r * DDC_OUT_HZ,
		       rounds * 64.0 * WEBDSP_SLICE_SAMPLES / t / 1e6);
		webdsp_ddc_free(&d);
	}
	for (mode = 0; mode < WEBDSP_MODES; mode++) {
		struct webdsp_demod m;
		double t0 = now(), t;
		unsigned rounds = 0;

		webdsp_demod_init(&m, (int)mode, 0, 1234.5);
		for (i = 0; i < 64; i++)
			iq[i] = (float)((i * 37 % 64) - 32) / 64;
		do {
			webdsp_demod_push(&m, iq, 32, audio);
			rounds++;
		} while ((t = now() - t0) < 0.3);
		printf("{\"at\":\"bench\",\"step\":\"demod\",\"mode\":\"%s\",\"core_share_at_625k\":%.3f}\n",
		       webdsp_mode_name((int)mode), DDC_OUT_HZ / (rounds * 32.0 / t));
		webdsp_demod_free(&m);
	}
	for (n = 1024; n <= 8192; n *= 2) {
		struct webdsp_fft f;
		double t0, t;
		unsigned rounds = 0;

		webdsp_fft_init(&f, n);
		t0 = now();
		do {
			webdsp_fft_load(&f, words[rounds % 16], x);
			webdsp_fft_run(&f, x);
			rounds++;
		} while ((t = now() - t0) < 0.3);
		printf("{\"at\":\"bench\",\"step\":\"fft\",\"points\":%u,\"ms\":%.3f}\n", n, t / rounds * 1e3);
		webdsp_fft_free(&f);
	}
	return 0;
}

int main(int argc, char **argv)
{
	struct wr_io io = { NULL, io_ctl, io_sleep, io_now };
	struct wr_hooks hooks = { NULL, hook_firmware, hook_eeprom, hook_pump_start, hook_pump_stop,
				  hook_pump_finished, hook_progress, hook_changed };
	void *(*const threads[])(void *) = { worker_thread, tx_thread, spectrum_thread, demod_thread, mix_thread, mix_thread,
					     gps_thread, stats_thread };
	unsigned helper = 0;
	char boot_id[48] = "";
	int show_token = 0, listener, i, fd;
	pthread_attr_t attr;
	pthread_t tid;

	for (i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "--port") && i + 1 < argc)
			cfg.port = atoi(argv[++i]);
		else if (!strcmp(argv[i], "--web") && i + 1 < argc)
			cfg.web = argv[++i];
		else if (!strcmp(argv[i], "--device") && i + 1 < argc)
			cfg.device = argv[++i];
		else if (!strcmp(argv[i], "--bin") && i + 1 < argc)
			cfg.bin = argv[++i];
		else if (!strcmp(argv[i], "--host-key") && i + 1 < argc)
			cfg.host_key = argv[++i];
		else if (!strcmp(argv[i], "--token"))
			show_token = 1;
		else if (!strcmp(argv[i], "--login"))
			login_required = 1;
		else if (!strcmp(argv[i], "--selftest"))
			return selftest();
		else if (!strcmp(argv[i], "--bench"))
			return bench();
		else {
			fprintf(stderr, "usage: w1700k-web [--port N] [--web DIR] [--device DEV] [--bin DIR] [--host-key FILE] [--login]\n"
				"       w1700k-web --token | --selftest | --bench\n");
			return 2;
		}
	}
	if (identity()) {
		say("cannot make the unit's key and certificate");
		nap(5);
		return 1;
	}
	if (show_token) {
		printf("token=%s\ncertificate_sha256=%s\nlasting=%s\n", token, fingerprint, identity_lasting ? "yes" : "no");
		return 0;
	}
	signal(SIGPIPE, SIG_IGN);
	fd = open("/proc/sys/kernel/random/boot_id", O_RDONLY | O_CLOEXEC);
	if (fd >= 0) {
		ssize_t got = read(fd, boot_id, sizeof(boot_id) - 1);

		boot_id[got > 0 ? got : 0] = 0;
		boot_id[strcspn(boot_id, "\n")] = 0;
		close(fd);
	}
	wr_init(&R, &io, &hooks, boot_id);
	{
		static char json[4096];
		struct wr_text t = { json, sizeof(json), 0 };

		wr_state_json(&R, &t);
		snprintf(state_text, sizeof(state_text), "%s", json);
		live.band = R.band;
		live.lo_hz = R.b[R.band].lo_hz;
		live.rate = R.b[R.band].sample_rate;
	}
	webtx_init(&tx.m);
	{
		/* a player left running by a web server that went away: stopped (the chain stays as it
		 * was keyed, playing its null; reloading the radio puts it back) */
		uint32_t st = 0, stop[1][2] = { { TXP_CTL, 0 } };

		if (!dev_open() && !tx_io(NULL, 0, TXP_CTL, 1, &st) && st == TXP_RUN_MAGIC) {
			tx_io((const uint32_t (*)[2])stop, 1, 0, 0, NULL);
			say("tx: a transmitter was left playing; stopped");
		}
	}
	{
		FILE *f = fopen(WEB_PPM_FILE, "r");
		double v;

		if (f) {
			if (fscanf(f, "%lf", &v) == 1 && fabs(v) <= 50)
				R.ppm = v;
			fclose(f);
		}
	}
	if (tx_adopt())
		say("tx: the last web server left chain %d keyed; unkeying it", tx.chain);
	for (i = 0; i < CLIENTS_MAX; i++) {
		pthread_mutex_init(&clients[i].lock, NULL);
		clients[i].efd = eventfd(0, EFD_NONBLOCK | EFD_CLOEXEC);
	}
	listener = listen_on(cfg.port);
	if (listener < 0) {
		say("cannot listen on port %d: %s", cfg.port, strerror(errno));
		nap(5);
		return 1;
	}
	pthread_attr_init(&attr);
	pthread_attr_setstacksize(&attr, 512 * 1024);
	pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
	for (i = 0; i < (int)(sizeof(threads) / sizeof(threads[0])); i++)
		if (pthread_create(&tid, &attr, threads[i], threads[i] == mix_thread ? (void *)(uintptr_t)helper++ : NULL)) {
			say("cannot start a thread");
			return 1;
		}
	say("listening on port %d (%s identity)", cfg.port, identity_lasting ? "the unit's" : "a passing");
	if (tx_keyed()) {	/* tx_adopt left unkey_posted set: the feeder keeps off it */
		struct job *j = calloc(1, sizeof(*j));

		if (j) {
			snprintf(j->json, sizeof(j->json), "{\"op\":\"tx\",\"on\":false,\"why\":\"the last web server left the chain keyed\"}");
			j->client = -2;
			job_post(j);
		}
	}
	for (;;) {
		int one = 1, conn = accept4(listener, NULL, NULL, SOCK_NONBLOCK | SOCK_CLOEXEC), full;

		if (conn < 0) {
			nap(0.05);
			continue;
		}
		setsockopt(conn, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
		pthread_mutex_lock(&connections_lock);
		full = connections >= CONNECTIONS_MAX;
		connections += !full;
		pthread_mutex_unlock(&connections_lock);
		if (full || pthread_create(&tid, &attr, connection_thread, (void *)(intptr_t)conn)) {
			close(conn);
			if (!full) {
				pthread_mutex_lock(&connections_lock);
				connections--;
				pthread_mutex_unlock(&connections_lock);
			}
		}
	}
}
