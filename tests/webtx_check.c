// SPDX-License-Identifier: GPL-2.0-only
/* The transmitter's modulators, keyer, power table, keying recipe and rules
 * (kernel/w1700k_sdr/webtx.h) on the host, for tests/test_web_tx.py.
 *
 *   webtx_check gen MODE OFFSET SAMPLES [audio=tone:F|two:F1,F2|none] [tone=F] [dev=F] [power=DB]
 *                   [clock=PPM] [iqgain=DB] [iqphase=DEG]
 *       SAMPLES at 48 kHz as the player takes them: lines "I Q"; the page's audio clock off by PPM
 *       (its blocks of 10 ms carry that many more samples); a last line "# have N ratio R short S"
 *   webtx_check cw TEXT WPM          the keyer's runs: a line of key-down (+) and key-up (-) samples
 *   webtx_check power DB [BAND]      "PA DIGITAL"
 *   webtx_check recipe BAND CHAIN PA lines "KIND ADDR MASK VALUE"
 *   webtx_check allowed FILE LOW HIGH   0, 1 or -1
 *   webtx_check span MODE OFFSET [tone=F] [dev=F]   "LO HI", Hz from the LO
 *   webtx_check cwover               a text that fits, then one that does not: the first's runs kept
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "webtx.h"

static struct webtx t;

static int gen(int argc, char **argv)
{
	int mode = webtx_mode_of(argv[2]), i;
	unsigned n = (unsigned)atoi(argv[4]), done = 0;
	double f1 = 1000, f2 = 0, apos = 0, power = 0, ppm = 0, owed = 0, iqg = 0, iqp = 0;
	const char *audio = "tone:1000";
	static uint16_t out[480];

	if (mode < 0)
		return 2;
	webtx_init(&t);
	t.mode = mode;
	t.offset_hz = atof(argv[3]);
	for (i = 5; i < argc; i++) {
		if (!strncmp(argv[i], "audio=", 6))
			audio = argv[i] + 6;
		else if (!strncmp(argv[i], "tone=", 5))
			t.tone_hz = atof(argv[i] + 5);
		else if (!strncmp(argv[i], "dev=", 4))
			t.fm_dev = atof(argv[i] + 4);
		else if (!strncmp(argv[i], "power=", 6))
			power = atof(argv[i] + 6);
		else if (!strncmp(argv[i], "clock=", 6))
			ppm = atof(argv[i] + 6);
		else if (!strncmp(argv[i], "iqgain=", 7))
			iqg = atof(argv[i] + 7);
		else if (!strncmp(argv[i], "iqphase=", 8))
			iqp = atof(argv[i] + 8);
	}
	webtx_power_split(0, power, &t.digital);
	if (iqg || iqp)
		webtx_set_iq(&t, iqg, iqp);
	if (!strncmp(audio, "tone:", 5))
		f1 = atof(audio + 5);
	else if (!strncmp(audio, "two:", 4))
		sscanf(audio + 4, "%lf,%lf", &f1, &f2);
	if (mode == WEBTX_CW)
		t.cw_down = 1;
	while (done < n) {
		unsigned k, m = n - done < 480 ? n - done : 480;

		/* the page's audio, a block of 160 samples (10 ms) per 480 out */
		if (strcmp(audio, "none")) {
			int16_t a[200];
			unsigned na;

			owed += 160 * (1 + ppm * 1e-6);
			na = (unsigned)owed;
			owed -= na;
			for (k = 0; k < na; k++, apos++) {
				double v = 0.7 * sin(2 * WEBDSP_PI * f1 * apos / TX_AUDIO_RATE);

				if (f2)
					v = 0.35 * (sin(2 * WEBDSP_PI * f1 * apos / TX_AUDIO_RATE) + sin(2 * WEBDSP_PI * f2 * apos / TX_AUDIO_RATE));
				a[k] = (int16_t)lrint(v * 32767);
			}
			webtx_audio_push(&t, a, na);
		}
		webtx_generate(&t, out, m);
		for (k = 0; k < m; k++)
			printf("%d %d\n", (int8_t)(out[k] & 0xff), (int8_t)(out[k] >> 8));
		done += m;
	}
	printf("# have %u ratio %.6f short %u\n", t.a_wr - t.a_rd, t.a_ratio, t.audio_short);
	return 0;
}

int main(int argc, char **argv)
{
	if (argc >= 5 && !strcmp(argv[1], "gen"))
		return gen(argc, argv);
	if (argc == 4 && !strcmp(argv[1], "cw")) {
		unsigned i;

		webtx_init(&t);
		if (webtx_cw_text(&t, argv[2], atof(argv[3]), 0))
			return 3;
		for (i = 0; i < t.cw_n; i++)
			printf("%d%s", t.cw_seq[i], i + 1 < t.cw_n ? " " : "\n");
		return 0;
	}
	if ((argc == 3 || argc == 4) && !strcmp(argv[1], "power")) {
		double digital;
		unsigned pa = webtx_power_split(argc == 4 ? atoi(argv[3]) : 0, atof(argv[2]), &digital);

		printf("%#x %.6f\n", pa, digital);
		return 0;
	}
	if (argc == 5 && !strcmp(argv[1], "recipe")) {
		struct webtx_write w[128];
		unsigned n = webtx_recipe(atoi(argv[2]), atoi(argv[3]), (unsigned)strtoul(argv[4], NULL, 0), w, 128), i;

		for (i = 0; i < n && i < 128; i++)
			printf("%c %#x %#x %#x\n", w[i].kind, w[i].addr, w[i].mask, w[i].value);
		return 0;
	}
	if (argc >= 4 && !strcmp(argv[1], "span")) {
		double lo, hi;
		int i;

		webtx_init(&t);
		if ((t.mode = webtx_mode_of(argv[2])) < 0)
			return 2;
		for (i = 4; i < argc; i++) {
			if (!strncmp(argv[i], "tone=", 5))
				t.tone_hz = atof(argv[i] + 5);
			else if (!strncmp(argv[i], "dev=", 4))
				t.fm_dev = atof(argv[i] + 4);
		}
		webtx_span(&t, atof(argv[3]), &lo, &hi);
		printf("%.0f %.0f\n", lo, hi);
		return 0;
	}
	if (argc == 2 && !strcmp(argv[1], "cwover")) {
		static char big[4000];
		unsigned n0, same = 1, i;
		int32_t first[64];

		webtx_init(&t);
		webtx_cw_text(&t, "TEST", 20, 1);
		n0 = t.cw_n;
		memcpy(first, t.cw_seq, sizeof(first));
		memset(big, 'H', sizeof(big) - 1);
		printf("%d ", webtx_cw_text(&t, big, 20, 0));
		for (i = 0; i < n0 && i < 64; i++)
			same &= t.cw_seq[i] == first[i];
		printf("%u %d %d\n", t.cw_n == n0, same, t.cw_repeat);
		return 0;
	}
	if (argc == 5 && !strcmp(argv[1], "allowed")) {
		char ranges[200];

		printf("%d %s\n", webtx_allowed(argv[2], atof(argv[3]), atof(argv[4]), ranges, sizeof(ranges)), ranges);
		return 0;
	}
	fprintf(stderr, "usage: see the head of webtx_check.c\n");
	return 2;
}
