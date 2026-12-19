// SPDX-License-Identifier: MIT
/*
 * The parts of the unit's own web page (kernel/w1700k_sdr/web*.h) that are plain functions, built
 * for the host: for tests/test_web_dsp.py, test_web_http.py and test_web_gps.py.
 *
 * web_check spectrum N BIN AMPLITUDE BLOCKS
 *     a tone at BIN (of N, counted from the LO, may be negative or fractional) of AMPLITUDE (1.0
 *     fills the converter) over a little noise, through BLOCKS transforms:
 *     "peak INDEX MEAN_DB PEAK_DB median DB"
 * web_check demod MODE RATE_MSPS OFFSET_HZ SECONDS PART...
 *     a band sampled at RATE with the listed parts in it, through the down-converter tuned
 *     OFFSET_HZ from the LO and MODE's demodulator. The parts, with F in Hz from the LO and
 *     A an amplitude:
 *       tone:F:A              a carrier
 *       am:F:A:FMOD:DEPTH     a carrier with a tone on its amplitude
 *       fm:F:A:FMOD:DEVIATION a carrier with a tone on its frequency
 *       probe:F               (not a signal) the audio's amplitude at F Hz is reported
 *     Prints "grid HZ rest HZ", "audio SAMPLES", "level DBFS", then "probe F AMPLITUDE" for each
 *     (of the audio's second half, 1.0 full scale), and "rms AMPLITUDE".
 * web_check twin
 *     the down-converter's first step as the build's vector code does it against the plain C
 *     (the same code where the build has none): "mismatches N"
 * web_check http FILE [TOKEN]    a request head: its fields, and whether it carries TOKEN
 * web_check json KEY TEXT        the key's value in a flat object: "KIND VALUE"
 * web_check ws-head OPCODE LENGTH    a frame's head as a server sends it, in hex
 * web_check ws-frame HEX         a browser's frame: "LENGTH OPCODE PAYLOAD-HEX", "more" or "bad"
 * web_check gps FILE             what the receiver said, line by line: the state as lines
 * web_check bgapi HEX            a BGAPI message: "LENGTH KIND CLASS COMMAND" and a version it holds
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "webdsp.h"
#include "webgps.h"
#include "webhttp.h"

static uint32_t seed = 12345;

static double noise(void)
{
	seed = seed * 1664525U + 1013904223U;
	return ((double)(seed >> 8) / (1 << 24)) - 0.5;
}

static uint16_t word(double v)
{
	long q = lround(v * WEBDSP_FULL_SCALE);

	if (q > 8191)
		q = 8191;
	if (q < -8192)
		q = -8192;
	return (uint16_t)(q & 0x3fff);
}

static size_t unhex(const char *hex, uint8_t *out, size_t size)
{
	size_t n = 0;
	unsigned v;

	for (; hex[0] && hex[1] && n < size && sscanf(hex, "%2x", &v) == 1; hex += 2)
		out[n++] = (uint8_t)v;
	return n;
}

static char *slurp(const char *path, size_t *len)
{
	static char text[65536];
	FILE *f = fopen(path, "rb");

	if (!f) {
		perror(path);
		exit(2);
	}
	*len = fread(text, 1, sizeof(text) - 1, f);
	text[*len] = 0;
	fclose(f);
	return text;
}

static int spectrum(int n, double bin, double amplitude, int blocks)
{
	static uint16_t words[2 * 8192];
	static uint8_t mean[8192], peak[8192], sorted[8192];
	struct webdsp_spectrum s;
	int i, b, top = 0, c;

	if (webdsp_spectrum_init(&s, (unsigned)n))
		return 2;
	for (b = 0; b < blocks; b++) {
		for (i = 0; i < n; i++) {
			double ph = 2 * WEBDSP_PI * bin * (i + b * n) / n;

			words[2 * i + 1] = word(amplitude * cos(ph) + 2e-4 * noise());
			words[2 * i] = word(amplitude * sin(ph) + 2e-4 * noise());
		}
		webdsp_spectrum_add(&s, words);
	}
	webdsp_spectrum_take(&s, mean, peak);
	for (i = 0; i < n; i++)
		if (mean[i] > mean[top])
			top = i;
	memcpy(sorted, mean, (size_t)n);
	for (i = 1; i < n; i++)		/* an insertion sort: n is small */
		for (c = i; c > 0 && sorted[c - 1] > sorted[c]; c--) {
			uint8_t t = sorted[c];

			sorted[c] = sorted[c - 1];
			sorted[c - 1] = t;
		}
	printf("peak %d %.1f %.1f median %.1f\n", top, WEBDSP_DB_FLOOR + 0.5 * mean[top], WEBDSP_DB_FLOOR + 0.5 * peak[top],
	       WEBDSP_DB_FLOOR + 0.5 * sorted[n / 2]);
	return 0;
}

struct part {
	char kind;
	double f, a, fmod, x, phase, mphase;
};

static int demod(int argc, char **argv)
{
	static uint16_t words[2 * WEBDSP_SLICE_SAMPLES];
	static float iq[2 * (WEBDSP_SLICE_SAMPLES / 64)];
	static int16_t audio[1 << 20];
	struct part parts[8];
	double probes[8], rate = atof(argv[1]) * 1e6, offset = atof(argv[2]), seconds = atof(argv[3]), grid, rms = 0;
	int mode = webdsp_mode_of(argv[0]), np = 0, nprobes = 0, i, k, p;
	unsigned r = (unsigned)(rate / DDC_OUT_HZ), made = 0, n, s, slices = (unsigned)(seconds * rate / WEBDSP_SLICE_SAMPLES);
	struct webdsp_ddc ddc;
	struct webdsp_demod dem;

	for (i = 4; i < argc; i++) {
		struct part *q = &parts[np];
		char kind[8] = "";

		memset(q, 0, sizeof(*q));
		if (sscanf(argv[i], "probe:%lf", &probes[nprobes]) == 1 && nprobes < 8) {
			nprobes++;
		} else if (sscanf(argv[i], "%7[a-z]:%lf:%lf:%lf:%lf", kind, &q->f, &q->a, &q->fmod, &q->x) >= 3 && np < 8) {
			q->kind = kind[0];
			np++;
		} else {
			return 2;
		}
	}
	grid = webdsp_ddc_grid(rate, r, offset, &k);
	if (mode < 0 || webdsp_ddc_init(&ddc, r, k) || webdsp_demod_init(&dem, mode, 0, offset - grid))
		return 2;
	printf("grid %.3f rest %.3f\n", grid, offset - grid);
	for (s = 0; s < slices; s++) {
		for (i = 0; i < (int)WEBDSP_SLICE_SAMPLES; i++) {
			double re = 1e-4 * noise(), im = 1e-4 * noise();

			for (p = 0; p < np; p++) {
				struct part *q = &parts[p];
				double a = q->a, step = 2 * WEBDSP_PI * q->f / rate;

				if (q->kind == 'a')
					a *= 1 + q->x * sin(q->mphase);
				if (q->kind == 'f')
					step += 2 * WEBDSP_PI * q->x / rate * sin(q->mphase);
				re += a * cos(q->phase);
				im += a * sin(q->phase);
				q->phase += step;
				if (q->phase > WEBDSP_PI)
					q->phase -= 2 * WEBDSP_PI;
				q->mphase += 2 * WEBDSP_PI * q->fmod / rate;
				if (q->mphase > WEBDSP_PI)
					q->mphase -= 2 * WEBDSP_PI;
			}
			words[2 * i + 1] = word(re);
			words[2 * i] = word(im);
		}
		n = webdsp_ddc_slice(&ddc, words, iq);
		if (made + n / 20 + 2 > sizeof(audio) / sizeof(audio[0]))
			break;
		made += webdsp_demod_push(&dem, iq, n, audio + made);
	}
	printf("audio %u\n", made);
	printf("level %.2f\n", webdsp_demod_level(&dem));
	for (p = 0; p < nprobes; p++) {
		double re = 0, im = 0;
		unsigned from = made / 2;

		for (n = from; n < made; n++) {
			double ph = 2 * WEBDSP_PI * probes[p] * n / WEBDSP_AUDIO_HZ, v = audio[n] / 32767.0;
			double win = 0.5 - 0.5 * cos(2 * WEBDSP_PI * (n - from) / (made - from));

			re += v * win * cos(ph);
			im += v * win * sin(ph);
		}
		printf("probe %.0f %.6f\n", probes[p], 4 * sqrt(re * re + im * im) / (made - from));
	}
	for (n = made / 2; n < made; n++)
		rms += (audio[n] / 32767.0) * (audio[n] / 32767.0);
	printf("rms %.6f\n", sqrt(rms / (made - made / 2 ? made - made / 2 : 1)));
	return 0;
}

static int twin(void)
{
	static uint16_t words[2 * WEBDSP_SLICE_SAMPLES];
	static int32_t want[2][DDC_GROUPS_MAX], got[2][DDC_GROUPS_MAX];
	unsigned r, b, g, j, bad = 0, i;

	for (i = 0; i < 2 * WEBDSP_SLICE_SAMPLES; i++)
		words[i] = word(1.9 * noise());
	for (r = 64; r <= 512; r *= 2) {
		struct webdsp_ddc d;

		if (webdsp_ddc_init(&d, r, -777))
			return 2;
		for (b = 0; b < WEBDSP_SLICE_SAMPLES / r; b++) {
			float p[DDC_SEGS][2], q[DDC_SEGS][2];

			webdsp_ddc_sums(&d, words + 2 * b * r, got, p);
			webdsp_ddc_box_c(&d, words + 2 * b * r, want);
			webdsp_ddc_sums_c(&d, want, q);
			for (g = 0; g < d.groups; g++)
				bad += got[0][g] != want[0][g] || got[1][g] != want[1][g];
			for (j = 0; j < DDC_SEGS; j++)
				bad += fabsf(p[j][0] - q[j][0]) > 1e-4f * (fabsf(q[j][0]) + 1e6f) ||
				       fabsf(p[j][1] - q[j][1]) > 1e-4f * (fabsf(q[j][1]) + 1e6f);
		}
		webdsp_ddc_free(&d);
	}
	printf("mismatches %u\n", bad);
	return bad ? 1 : 0;
}

static int http(const char *path, const char *token)
{
	struct wh_request q;
	size_t len, end;
	char *text = slurp(path, &len);

	end = wh_head_end(text, len);
	if (!end) {
		printf("incomplete\n");
		return 0;
	}
	if (wh_parse(text, end, &q)) {
		printf("bad\n");
		return 0;
	}
	printf("method %s\npath %s\nquery %s\nhost %s\norigin %s\nupgrade %s\nkey %s\nlength %zu\nkeep %d\nhead %zu\n", q.method,
	       q.path, q.query, q.host, q.origin, q.upgrade, q.ws_key, q.content_length, q.keep_alive, end);
	if (token)
		printf("authorized %d\nsame-origin %d\n", wh_authorized(&q, token), wh_same_origin(&q));
	return 0;
}

static int gps(const char *path)
{
	static struct wg_state s;
	size_t len;
	char *text = slurp(path, &len), *line, *save;
	unsigned i;

	for (line = strtok_r(text, "\n", &save); line; line = strtok_r(NULL, "\n", &save))
		wg_line(&s, line);
	printf("sentences %u bad %u\nfix %s quality %d valid %d used %d\n", s.sentences, s.bad, wg_fix_name(&s), s.quality,
	       s.valid, s.used);
	if (s.have_position)
		printf("position %.6f %.6f %.1f\n", s.lat, s.lon, s.altitude_m);
	printf("time %s date %s speed %.2f course %.1f\ndop %.2f %.2f %.2f\n", s.time, s.date, s.speed_kmh, s.course_deg, s.pdop,
	       s.hdop, s.vdop);
	for (i = 0; i < s.sat_count; i++)
		printf("sat %c%u el %u az %u snr %d used %u\n", s.sats[i].system, s.sats[i].prn, s.sats[i].elevation,
		       s.sats[i].azimuth, s.sats[i].snr, s.sats[i].used);
	return 0;
}

int main(int argc, char **argv)
{
	static uint8_t bytes[8192];

	if (argc == 6 && !strcmp(argv[1], "spectrum"))
		return spectrum(atoi(argv[2]), atof(argv[3]), atof(argv[4]), atoi(argv[5]));
	if (argc >= 6 && !strcmp(argv[1], "demod"))
		return demod(argc - 2, argv + 2);
	if (argc == 2 && !strcmp(argv[1], "twin"))
		return twin();
	if ((argc == 3 || argc == 4) && !strcmp(argv[1], "http"))
		return http(argv[2], argc == 4 ? argv[3] : NULL);
	if (argc == 4 && !strcmp(argv[1], "json")) {
		char out[64] = "";
		int kind = wh_json(argv[3], argv[2], out, sizeof(out));

		if (kind > 0)
			printf("%c %s\n", kind, out);
		else
			printf("%s\n", kind ? "bad" : "absent");
		return 0;
	}
	if (argc == 4 && !strcmp(argv[1], "ws-head")) {
		uint8_t head[WH_WS_HEAD_MAX];
		size_t n = wh_ws_head(head, atoi(argv[2]), (size_t)strtoul(argv[3], NULL, 10)), i;

		for (i = 0; i < n; i++)
			printf("%02x", head[i]);
		printf("\n");
		return 0;
	}
	if (argc == 3 && !strcmp(argv[1], "ws-frame")) {
		size_t len = unhex(argv[2], bytes, sizeof(bytes)), plen = 0, i;
		uint8_t *payload = NULL;
		int opcode = 0;
		long n = wh_ws_frame(bytes, len, &opcode, &payload, &plen);

		if (n <= 0) {
			printf("%s\n", n ? "bad" : "more");
			return 0;
		}
		printf("%ld %d ", n, opcode);
		for (i = 0; i < plen; i++)
			printf("%02x", payload[i]);
		printf("\n");
		return 0;
	}
	if (argc == 3 && !strcmp(argv[1], "gps"))
		return gps(argv[2]);
	if (argc == 3 && !strcmp(argv[1], "bgapi")) {
		size_t len = unhex(argv[2], bytes, sizeof(bytes)), plen = 0;
		const uint8_t *payload = NULL;
		int kind = 0, cls = 0, cmd = 0, n = wg_bg_message(bytes, len, &kind, &cls, &cmd, &payload, &plen);
		struct wg_bg_version v;

		if (n <= 0) {
			printf("%s\n", n ? "bad" : "more");
			return 0;
		}
		printf("%d %#x %d %d\n", n, kind, cls, cmd);
		if (!wg_bg_version(payload, plen, &v))
			printf("version %u.%u.%u build %u bootloader %#010x hash %#010x\n", v.major, v.minor, v.patch, v.build,
			       v.bootloader, v.hash);
		return 0;
	}
	fprintf(stderr, "usage: see tests/web_check.c\n");
	return 2;
}
