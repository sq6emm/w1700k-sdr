/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * The signal processing of the unit's own web page (w1700k-web, web.c): what
 * the SoC makes of the stream ring by itself, with no host.
 *
 *  - the spectrum: windowed FFTs of the newest slices, averaged and peak-held
 *    over a frame, as dBFS in half-dB steps (0 dBFS: a tone that fills the
 *    converter). It is a look at the ring now and then, not every sample: four
 *    A53 cores cannot transform 40 to 320 Msps.
 *  - the down-converter: one channel of the band taken out of every sample, in
 *    two steps. The first runs at the sample rate (NEON, integers): R samples
 *    at a time are turned by the channel's frequency, summed in eights and
 *    low-passed, R = 64 to 512, so that every rate leaves at 625 kHz. Its
 *    frequencies lie on a grid that leaves a rest of up to 1/128 of the output
 *    rate; the second step takes that out.
 *  - the demodulators, at 625 kHz and below, in floats: wide FM, narrow FM, AM
 *    and both sidebands, to 16-bit audio at 31,250 Hz.
 *
 * Everything here is plain C and runs on the build host too, where the tests
 * hold it to reference computations (tests/test_web_dsp.py); the NEON step has
 * a C twin, and `w1700k-web --selftest` holds the two to each other on a unit.
 *
 * Sample words (hw/mt7996/iq_format.h): u16 Q then u16 I, each 14 bits, two's
 * complement, not sign-extended.
 */
#ifndef W1700K_SDR_WEBDSP_H
#define W1700K_SDR_WEBDSP_H

#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#if defined(__aarch64__) && !defined(WEBDSP_NO_NEON)
#include <arm_neon.h>
#define WEBDSP_NEON 1
#endif

#define WEBDSP_PI 3.14159265358979323846
#define WEBDSP_FULL_SCALE 8191.0f
#define WEBDSP_SLICE_SAMPLES 2048U

static inline int webdsp_sext14(uint16_t v)
{
	return (int)((v & 0x3fffU) ^ 0x2000U) - 0x2000;
}

/* ---- window and filter design ---- */

static inline double webdsp_i0(double x)
{
	double sum = 1, term = 1;
	int k;

	for (k = 1; k < 64; k++) {
		term *= (x / (2 * k)) * (x / (2 * k));
		sum += term;
		if (term < sum * 1e-12)
			break;
	}
	return sum;
}

/* A Kaiser-windowed low-pass of n taps, cutoff as a fraction of the sample rate, unity gain at 0. */
static inline void webdsp_lowpass(float *taps, unsigned n, double cutoff, double beta)
{
	double sum = 0, mid = (n - 1) / 2.0;
	unsigned i;

	for (i = 0; i < n; i++) {
		double t = i - mid, r = mid > 0 ? t / mid : 0;
		double w = webdsp_i0(beta * sqrt(1 - r * r > 0 ? 1 - r * r : 0)) / webdsp_i0(beta);
		double s = fabs(t) < 1e-9 ? 2 * cutoff : sin(2 * WEBDSP_PI * cutoff * t) / (WEBDSP_PI * t);

		taps[i] = (float)(s * w);
		sum += s * w;
	}
	for (i = 0; i < n; i++)
		taps[i] = (float)(taps[i] / sum);
}

/* ---- FFT: radix 2, in place, complex floats ---- */

struct webdsp_fft {
	unsigned n;
	float *cs;		/* n / 2 pairs: cos, -sin */
	uint16_t *rev;
	float *win;		/* Hann */
	double win_sum;
};

static inline void webdsp_fft_free(struct webdsp_fft *f)
{
	free(f->cs);
	free(f->rev);
	free(f->win);
	memset(f, 0, sizeof(*f));
}

/* n a power of two, 64..16384. 0, or -1. */
static inline int webdsp_fft_init(struct webdsp_fft *f, unsigned n)
{
	unsigned i, bits = 0, j;

	memset(f, 0, sizeof(*f));
	if (n < 64 || n > 16384 || (n & (n - 1)))
		return -1;
	while ((1U << bits) < n)
		bits++;
	f->n = n;
	f->cs = malloc(sizeof(float) * n);
	f->rev = malloc(sizeof(uint16_t) * n);
	f->win = malloc(sizeof(float) * n);
	if (!f->cs || !f->rev || !f->win) {
		webdsp_fft_free(f);
		return -1;
	}
	for (i = 0; i < n / 2; i++) {
		f->cs[2 * i] = (float)cos(2 * WEBDSP_PI * i / n);
		f->cs[2 * i + 1] = (float)-sin(2 * WEBDSP_PI * i / n);
	}
	for (i = 0; i < n; i++) {
		unsigned r = 0;

		for (j = 0; j < bits; j++)
			r |= ((i >> j) & 1U) << (bits - 1 - j);
		f->rev[i] = (uint16_t)r;
		f->win[i] = (float)(0.5 - 0.5 * cos(2 * WEBDSP_PI * i / n));
		f->win_sum += f->win[i];
	}
	return 0;
}

/* x: n complex values (re, im), already in bit-reversed order. */
static inline void webdsp_fft_run(const struct webdsp_fft *f, float *x)
{
	unsigned n = f->n, len, i, k;

	for (len = 2; len <= n; len <<= 1) {
		unsigned half = len / 2, step = n / len;

		for (i = 0; i < n; i += len) {
			float *a = x + 2 * i, *b = a + 2 * half;

			for (k = 0; k < half; k++) {
				float wr = f->cs[2 * k * step], wi = f->cs[2 * k * step + 1];
				float br = b[2 * k] * wr - b[2 * k + 1] * wi;
				float bi = b[2 * k] * wi + b[2 * k + 1] * wr;

				b[2 * k] = a[2 * k] - br;
				b[2 * k + 1] = a[2 * k + 1] - bi;
				a[2 * k] += br;
				a[2 * k + 1] += bi;
			}
		}
	}
}

/* n sample words, windowed, into x in bit-reversed order (ready for webdsp_fft_run). */
static inline void webdsp_fft_load(const struct webdsp_fft *f, const uint16_t *words, float *x)
{
	unsigned i;

	for (i = 0; i < f->n; i++) {
		unsigned r = f->rev[i];

		x[2 * r] = (float)webdsp_sext14(words[2 * i + 1]) * f->win[i];
		x[2 * r + 1] = (float)webdsp_sext14(words[2 * i]) * f->win[i];
	}
}

/* ---- the spectrum of a frame: mean and peak power per bin over its blocks ---- */

#define WEBDSP_DB_FLOOR (-127.5f)	/* byte 0; half a dB a step, byte 255 is 0 dBFS */

struct webdsp_spectrum {
	struct webdsp_fft fft;
	float *x, *sum, *peak;
	unsigned blocks;
};

static inline void webdsp_spectrum_free(struct webdsp_spectrum *s)
{
	webdsp_fft_free(&s->fft);
	free(s->x);
	free(s->sum);
	free(s->peak);
	memset(s, 0, sizeof(*s));
}

static inline int webdsp_spectrum_init(struct webdsp_spectrum *s, unsigned n)
{
	memset(s, 0, sizeof(*s));
	if (webdsp_fft_init(&s->fft, n))
		return -1;
	s->x = malloc(sizeof(float) * 2 * n);
	s->sum = calloc(n, sizeof(float));
	s->peak = calloc(n, sizeof(float));
	if (!s->x || !s->sum || !s->peak) {
		webdsp_spectrum_free(s);
		return -1;
	}
	return 0;
}

static inline void webdsp_spectrum_sum(struct webdsp_spectrum *s);

/* One block of n sample words into the frame. */
static inline void webdsp_spectrum_add(struct webdsp_spectrum *s, const uint16_t *words)
{
	webdsp_fft_load(&s->fft, words, s->x);
	webdsp_spectrum_sum(s);
}

/* One block of n complex samples (re, im; 1 the converter's full scale, as the down-converter
 * leaves them) into the frame: the zoomed spectrum. */
static inline void webdsp_spectrum_add_iq(struct webdsp_spectrum *s, const float *iq)
{
	unsigned i, n = s->fft.n;

	for (i = 0; i < n; i++) {	/* in the transform's bit-reversed order, as webdsp_fft_load */
		float w = s->fft.win[i] * WEBDSP_FULL_SCALE;
		unsigned r = s->fft.rev[i];

		s->x[2 * r] = iq[2 * i] * w;
		s->x[2 * r + 1] = iq[2 * i + 1] * w;
	}
	webdsp_spectrum_sum(s);
}

/* The loaded block transformed and added to the frame. */
static inline void webdsp_spectrum_sum(struct webdsp_spectrum *s)
{
	unsigned i, n = s->fft.n;

	webdsp_fft_run(&s->fft, s->x);
	for (i = 0; i < n; i++) {
		float p = s->x[2 * i] * s->x[2 * i] + s->x[2 * i + 1] * s->x[2 * i + 1];

		s->sum[i] += p;
		if (p > s->peak[i])
			s->peak[i] = p;
	}
	s->blocks++;
}

static inline uint8_t webdsp_db_byte(float power, float full)
{
	float db = power > 0 ? 10.0f * log10f(power / full) : WEBDSP_DB_FLOOR;
	float v = (db - WEBDSP_DB_FLOOR) * 2.0f + 0.5f;

	return v <= 0 ? 0 : v >= 255 ? 255 : (uint8_t)v;
}

/* The frame's bins from the lowest frequency to the highest (bin n/2 is the LO), as bytes;
 * then the frame is empty again. Returns the blocks it was made of. */
static inline unsigned webdsp_spectrum_take(struct webdsp_spectrum *s, uint8_t *mean, uint8_t *peak)
{
	unsigned i, n = s->fft.n, blocks = s->blocks;
	float full = (float)(WEBDSP_FULL_SCALE * s->fft.win_sum) * (float)(WEBDSP_FULL_SCALE * s->fft.win_sum);

	for (i = 0; i < n; i++) {
		unsigned k = (i + n / 2) % n;

		mean[i] = blocks ? webdsp_db_byte(s->sum[k] / (float)blocks, full) : 0;
		peak[i] = blocks ? webdsp_db_byte(s->peak[k], full) : 0;
	}
	memset(s->sum, 0, sizeof(float) * n);
	memset(s->peak, 0, sizeof(float) * n);
	s->blocks = 0;
	return blocks;
}

/* ---- the down-converter's first step ---- */

#define DDC_SEGS 4U		/* the low-pass is this many times R long */
#define DDC_ROT 64U		/* phases a block may start in */
#define DDC_OUT_HZ 625000U	/* what every sample rate leaves at */
#define DDC_BOX 8U		/* samples summed after the mixer, before the low-pass */
#define DDC_NCO_ONE 8192.0	/* 16 products of 2^13 x 2^13 in an int32 */
#define DDC_GROUPS_MAX (512U / DDC_BOX)

/*
 * A block is R samples, R = sample rate / 625 kHz (64, 128, 256, 512). Each is
 * turned by the channel's frequency (a table of R phases, the same for every
 * block: see the grid below), then every DDC_BOX of them are summed (integers,
 * exact), and the sums go through a low-pass DDC_SEGS blocks long, one output
 * a block. The multiplications at the sample rate are the mixer's alone, which
 * is what lets one A53 core take every sample (the numbers: kernel/w1700k_sdr/
 * README.md); the sum is a filter with nulls at every multiple of an eighth of
 * the sample rate, which is where what would fold onto the channel lies. Away
 * from the nulls' centres it lets through more: at the edge of a narrow
 * channel (10 kHz) what folds is 54 dB down at 40 Msps and further at the
 * higher rates, at the edge of a wide FM channel 34 dB at 40 Msps, 52 at 320.
 *
 * The grid: a table of R phases serves every block only when the phase turned
 * in R samples is known beforehand. The frequency is therefore one of
 * k x sample rate / (DDC_ROT x R), the turn between blocks is k / DDC_ROT of a
 * circle (a table of DDC_ROT), and the rest, up to 1/128 of the output rate,
 * is the second step's to take out.
 */
struct webdsp_ddc {
	unsigned r, groups;	/* decimation; R / DDC_BOX */
	int k;			/* the frequency: k x sample rate / (DDC_ROT x r) */
	int16_t *nc, *ns;	/* the mixer: cos and -sin of each of a block's r phases */
	float *hw[DDC_SEGS];	/* the low-pass, `groups` taps a segment */
	float scale;		/* a low-passed sum to full scale 1.0 */
	float carry[DDC_SEGS - 1][2];
	unsigned rot, primed;
	float rots[DDC_ROT][2];
	int32_t box[2][DDC_GROUPS_MAX];	/* a block's sums, re and im */
};

static inline void webdsp_ddc_free(struct webdsp_ddc *d)
{
	unsigned j;

	free(d->nc);
	free(d->ns);
	for (j = 0; j < DDC_SEGS; j++)
		free(d->hw[j]);
	memset(d, 0, sizeof(*d));
}

/* The frequency the first step realises for an offset from the LO, Hz, and its k. */
static inline double webdsp_ddc_grid(double sample_rate, unsigned r, double offset_hz, int *k)
{
	double step = sample_rate / ((double)DDC_ROT * r);

	*k = (int)lround(offset_hz / step);
	return *k * step;
}

/* r: 64, 128, 256 or 512. 0, or -1. */
static inline int webdsp_ddc_init(struct webdsp_ddc *d, unsigned r, int k)
{
	unsigned n, i, j;
	float *h;

	memset(d, 0, sizeof(*d));
	if (r < 64 || r > 512 || (r & (r - 1)))
		return -1;
	d->r = r;
	d->groups = r / DDC_BOX;
	d->k = k;
	n = DDC_SEGS * d->groups;
	h = malloc(sizeof(float) * n);
	d->nc = malloc(sizeof(int16_t) * r);
	d->ns = malloc(sizeof(int16_t) * r);
	if (!h || !d->nc || !d->ns) {
		free(h);
		webdsp_ddc_free(d);
		return -1;
	}
	/* Half the output rate is the middle of the transition: the channel (up to +-110 kHz)
	 * passes, and what would fold onto it (from 515 kHz out) is 45 dB down and more. */
	webdsp_lowpass(h, n, 0.5 / d->groups, 4.5);
	for (j = 0; j < DDC_SEGS; j++) {
		d->hw[j] = malloc(sizeof(float) * d->groups);
		if (!d->hw[j]) {
			free(h);
			webdsp_ddc_free(d);
			return -1;
		}
		memcpy(d->hw[j], h + j * d->groups, sizeof(float) * d->groups);
	}
	free(h);
	for (i = 0; i < r; i++) {
		/* the phase of sample i of a block, reduced first: k x i may be large */
		long long turn = ((long long)k * (long long)i) % (long long)(DDC_ROT * r);
		double ph = -2 * WEBDSP_PI * (double)turn / ((double)DDC_ROT * r);

		d->nc[i] = (int16_t)lround(DDC_NCO_ONE * cos(ph));
		d->ns[i] = (int16_t)lround(DDC_NCO_ONE * sin(ph));
	}
	for (i = 0; i < DDC_ROT; i++) {
		long long turn = ((long long)k * (long long)i) % (long long)DDC_ROT;

		d->rots[i][0] = (float)cos(-2 * WEBDSP_PI * (double)turn / DDC_ROT);
		d->rots[i][1] = (float)sin(-2 * WEBDSP_PI * (double)turn / DDC_ROT);
	}
	d->scale = (float)(1.0 / (DDC_BOX * DDC_NCO_ONE * WEBDSP_FULL_SCALE));
	return 0;
}

/* After a gap in the samples: what the filter held is of no use. */
static inline void webdsp_ddc_reset(struct webdsp_ddc *d)
{
	memset(d->carry, 0, sizeof(d->carry));
	d->primed = 0;
}

/* A block's r sample words mixed and summed in eights into box[re, im][groups]. Plain C. */
static inline void webdsp_ddc_box_c(const struct webdsp_ddc *d, const uint16_t *w, int32_t box[2][DDC_GROUPS_MAX])
{
	unsigned g, i;

	for (g = 0; g < d->groups; g++) {
		int32_t re = 0, im = 0;

		for (i = DDC_BOX * g; i < DDC_BOX * (g + 1); i++) {
			int xi = webdsp_sext14(w[2 * i + 1]), xq = webdsp_sext14(w[2 * i]);

			re += xi * d->nc[i] - xq * d->ns[i];
			im += xi * d->ns[i] + xq * d->nc[i];
		}
		box[0][g] = re;
		box[1][g] = im;
	}
}

/* The sums through each segment of the low-pass: p[segment][re, im]. Plain C. */
static inline void webdsp_ddc_sums_c(const struct webdsp_ddc *d, int32_t box[2][DDC_GROUPS_MAX],
				     float p[DDC_SEGS][2])
{
	unsigned g, j;

	for (j = 0; j < DDC_SEGS; j++) {
		float re = 0, im = 0;

		for (g = 0; g < d->groups; g++) {
			re += (float)box[0][g] * d->hw[j][g];
			im += (float)box[1][g] * d->hw[j][g];
		}
		p[j][0] = re;
		p[j][1] = im;
	}
}

#ifdef WEBDSP_NEON
/* Eight samples: their sums of products, re and im, each still spread over four lanes. */
#define WEBDSP_DDC_EIGHT(at, re, im) do { \
	uint16x8x2_t v_ = vld2q_u16(w + 2 * (at)); \
	int16x8_t xq_ = vshrq_n_s16(vreinterpretq_s16_u16(vshlq_n_u16(v_.val[0], 2)), 2); \
	int16x8_t xi_ = vshrq_n_s16(vreinterpretq_s16_u16(vshlq_n_u16(v_.val[1], 2)), 2); \
	int16x8_t c_ = vld1q_s16(d->nc + (at)), s_ = vld1q_s16(d->ns + (at)); \
	int16x4_t il_ = vget_low_s16(xi_), ih_ = vget_high_s16(xi_), ql_ = vget_low_s16(xq_), qh_ = vget_high_s16(xq_); \
	int16x4_t cl_ = vget_low_s16(c_), ch_ = vget_high_s16(c_), sl_ = vget_low_s16(s_), sh_ = vget_high_s16(s_); \
	int32x4_t ra_ = vmull_s16(il_, cl_), rb_ = vmull_s16(ih_, ch_); \
	int32x4_t ia_ = vmull_s16(il_, sl_), ib_ = vmull_s16(ih_, sh_); \
	ra_ = vmlsl_s16(ra_, ql_, sl_); \
	rb_ = vmlsl_s16(rb_, qh_, sh_); \
	ia_ = vmlal_s16(ia_, ql_, cl_); \
	ib_ = vmlal_s16(ib_, qh_, ch_); \
	(re) = vaddq_s32(ra_, rb_); \
	(im) = vaddq_s32(ia_, ib_); \
} while (0)

static inline void webdsp_ddc_box_neon(const struct webdsp_ddc *d, const uint16_t *w, int32_t box[2][DDC_GROUPS_MAX])
{
	unsigned g;

	for (g = 0; g < d->groups; g += 4) {
		int32x4_t r0, r1, r2, r3, i0, i1, i2, i3;

		WEBDSP_DDC_EIGHT(DDC_BOX * g, r0, i0);
		WEBDSP_DDC_EIGHT(DDC_BOX * (g + 1), r1, i1);
		WEBDSP_DDC_EIGHT(DDC_BOX * (g + 2), r2, i2);
		WEBDSP_DDC_EIGHT(DDC_BOX * (g + 3), r3, i3);
		/* each group's four lanes into one: pairs, then pairs of pairs */
		vst1q_s32(box[0] + g, vpaddq_s32(vpaddq_s32(r0, r1), vpaddq_s32(r2, r3)));
		vst1q_s32(box[1] + g, vpaddq_s32(vpaddq_s32(i0, i1), vpaddq_s32(i2, i3)));
	}
}

static inline void webdsp_ddc_sums_neon(const struct webdsp_ddc *d, int32_t box[2][DDC_GROUPS_MAX],
					float p[DDC_SEGS][2])
{
	float32x4_t re[DDC_SEGS], im[DDC_SEGS];
	unsigned g, j;

	for (j = 0; j < DDC_SEGS; j++)
		re[j] = im[j] = vdupq_n_f32(0);
	for (g = 0; g < d->groups; g += 4) {
		float32x4_t fr = vcvtq_f32_s32(vld1q_s32(box[0] + g)), fi = vcvtq_f32_s32(vld1q_s32(box[1] + g));

		for (j = 0; j < DDC_SEGS; j++) {
			float32x4_t h = vld1q_f32(d->hw[j] + g);

			re[j] = vfmaq_f32(re[j], fr, h);
			im[j] = vfmaq_f32(im[j], fi, h);
		}
	}
	for (j = 0; j < DDC_SEGS; j++) {
		p[j][0] = vaddvq_f32(re[j]);
		p[j][1] = vaddvq_f32(im[j]);
	}
}
#endif

/* One block of r sample words: its sums through each segment of the low-pass. Blocks do not
 * depend on each other here (webdsp_ddc_step joins them), so two threads may share the work,
 * each with a `box` of its own. */
static inline void webdsp_ddc_sums(const struct webdsp_ddc *d, const uint16_t *w, int32_t box[2][DDC_GROUPS_MAX],
				   float p[DDC_SEGS][2])
{
#ifdef WEBDSP_NEON
	webdsp_ddc_box_neon(d, w, box);
	webdsp_ddc_sums_neon(d, box, p);
#else
	webdsp_ddc_box_c(d, w, box);
	webdsp_ddc_sums_c(d, box, p);
#endif
}

/* One block, its sums already taken: 1 with an output sample (re, im; full scale 1.0), 0 while
 * the filter fills after a start or a reset. */
static inline int webdsp_ddc_step(struct webdsp_ddc *d, float p[DDC_SEGS][2], float out[2])
{
	const float *rot = d->rots[d->rot];
	float q[DDC_SEGS][2], y[2];
	unsigned c, j;
	int ready = d->primed >= DDC_SEGS - 1;

	/* every block was mixed from phase 0: this block's turn puts its sums where they belong */
	for (j = 0; j < DDC_SEGS; j++) {
		q[j][0] = p[j][0] * rot[0] - p[j][1] * rot[1];
		q[j][1] = p[j][0] * rot[1] + p[j][1] * rot[0];
	}
	for (c = 0; c < 2; c++) {
		y[c] = d->carry[DDC_SEGS - 2][c] + q[DDC_SEGS - 1][c];
		for (j = DDC_SEGS - 2; j > 0; j--)
			d->carry[j][c] = d->carry[j - 1][c] + q[j][c];
		d->carry[0][c] = q[0][c];
	}
	if (ready) {
		out[0] = y[0] * d->scale;
		out[1] = y[1] * d->scale;
	} else {
		d->primed++;
	}
	d->rot = (d->rot + 1) % DDC_ROT;
	return ready;
}

/* A whole slice: up to WEBDSP_SLICE_SAMPLES / r output samples into out; how many. */
static inline unsigned webdsp_ddc_slice(struct webdsp_ddc *d, const uint16_t *words, float *out)
{
	float p[DDC_SEGS][2];
	unsigned b, n = 0;

	for (b = 0; b < WEBDSP_SLICE_SAMPLES / d->r; b++) {
		webdsp_ddc_sums(d, words + 2 * b * d->r, d->box, p);
		n += (unsigned)webdsp_ddc_step(d, p, out + 2 * n);
	}
	return n;
}

/* ---- FIR filters over complex floats, with real or complex taps, decimating ---- */

/* The sums of n products: (hr + j hi) x tr, and with ti the taps are complex. */
static inline void webdsp_dot(const float *hr, const float *hi, const float *tr, const float *ti, unsigned n,
			      float out[2])
{
	float ar = 0, ai = 0;
	unsigned i = 0;

#ifdef WEBDSP_NEON
	float32x4_t vr = vdupq_n_f32(0), vi = vdupq_n_f32(0);

	for (; i + 4 <= n; i += 4) {
		float32x4_t r = vld1q_f32(hr + i), m = vld1q_f32(hi + i), t = vld1q_f32(tr + i);

		vr = vfmaq_f32(vr, r, t);
		vi = vfmaq_f32(vi, m, t);
		if (ti) {
			float32x4_t u = vld1q_f32(ti + i);

			vr = vfmsq_f32(vr, m, u);
			vi = vfmaq_f32(vi, r, u);
		}
	}
	ar = vaddvq_f32(vr);
	ai = vaddvq_f32(vi);
#endif
	for (; i < n; i++) {
		ar += hr[i] * tr[i];
		ai += hi[i] * tr[i];
		if (ti) {
			ar -= hi[i] * ti[i];
			ai += hr[i] * ti[i];
		}
	}
	out[0] = ar;
	out[1] = ai;
}

struct webdsp_fir {
	unsigned n, pos, decim, phase;
	float *tr, *ti;		/* taps, newest sample first; ti NULL: real taps */
	float *hr, *hi;		/* the last n samples, held twice over */
};

static inline void webdsp_fir_free(struct webdsp_fir *f)
{
	free(f->tr);
	free(f->ti);
	free(f->hr);
	free(f->hi);
	memset(f, 0, sizeof(*f));
}

/* A low-pass of n taps at `cutoff` (of the input rate), turned to `shift` (of the input rate;
 * 0: real taps), one output every `decim` inputs. */
static inline int webdsp_fir_init(struct webdsp_fir *f, unsigned n, double cutoff, double beta, double shift,
				  unsigned decim)
{
	unsigned i;
	double mid = (n - 1) / 2.0;

	memset(f, 0, sizeof(*f));
	f->n = n;
	f->decim = decim;
	f->tr = malloc(sizeof(float) * n);
	f->ti = shift != 0 ? malloc(sizeof(float) * n) : NULL;
	f->hr = calloc(2 * n, sizeof(float));
	f->hi = calloc(2 * n, sizeof(float));
	if (!f->tr || !f->hr || !f->hi || (shift != 0 && !f->ti)) {
		webdsp_fir_free(f);
		return -1;
	}
	webdsp_lowpass(f->tr, n, cutoff, beta);
	if (f->ti) {
		/* tap i multiplies the sample i back from the newest */
		for (i = 0; i < n; i++) {
			double ph = 2 * WEBDSP_PI * shift * (i - mid), g = f->tr[i];

			f->tr[i] = (float)(g * cos(ph));
			f->ti[i] = (float)(g * sin(ph));
		}
	}
	return 0;
}

/* One input sample; 1 with an output in out when this one completes a decimation. */
static inline int webdsp_fir_push(struct webdsp_fir *f, float re, float im, float out[2])
{
	unsigned n = f->n;

	f->pos = f->pos ? f->pos - 1 : n - 1;
	f->hr[f->pos] = f->hr[f->pos + n] = re;
	f->hi[f->pos] = f->hi[f->pos + n] = im;
	if (++f->phase < f->decim)
		return 0;
	f->phase = 0;
	webdsp_dot(f->hr + f->pos, f->hi + f->pos, f->tr, f->ti, n, out);
	return 1;
}

/* ---- the demodulators ---- */

enum webdsp_mode { WEBDSP_AM, WEBDSP_NFM, WEBDSP_WFM, WEBDSP_USB, WEBDSP_LSB, WEBDSP_CW, WEBDSP_MODES };
#define WEBDSP_AUDIO_HZ 31250U
#define WEBDSP_NARROW_DECIM (DDC_OUT_HZ / WEBDSP_AUDIO_HZ)	/* 20 */
#define WEBDSP_WFM_HZ (DDC_OUT_HZ / 2)				/* the discriminator's rate */
#define WEBDSP_SSB_LOW_HZ 300.0
#define WEBDSP_CW_PITCH_HZ 700.0	/* CW: a carrier on the frequency is heard as this tone */
#define WEBDSP_AGC_TARGET 0.35f

static inline const char *webdsp_mode_name(int mode)
{
	static const char *const names[] = { "am", "nfm", "wfm", "usb", "lsb", "cw" };

	return mode >= 0 && mode < WEBDSP_MODES ? names[mode] : "?";
}

static inline int webdsp_mode_of(const char *name)
{
	int m;

	for (m = 0; m < WEBDSP_MODES; m++)
		if (!strcmp(name, webdsp_mode_name(m)))
			return m;
	return -1;
}

/* A mode's bandwidth in Hz: what is asked for held to what the mode takes, 0 for its usual. */
static inline double webdsp_mode_bandwidth(int mode, double asked)
{
	static const double usual[] = { 10000, 12500, 200000, 2400, 2400, 500 };
	static const double least[] = { 2000, 5000, 100000, 500, 500, 200 };
	static const double most[] = { 20000, 20000, 220000, 6000, 6000, 2000 };

	if (mode < 0 || mode >= WEBDSP_MODES)
		return 0;
	if (!(asked > 0))
		return usual[mode];
	return asked < least[mode] ? least[mode] : asked > most[mode] ? most[mode] : asked;
}

struct webdsp_demod {
	int mode;
	double bandwidth;
	/* the rest of the frequency the first step left, taken out at 625 kHz */
	double nco_re, nco_im, step_re, step_im;
	unsigned nco_count;
	struct webdsp_fir first, second, audio;
	float prev_re, prev_im;		/* the discriminators' last sample */
	float deemph, deemph_a;
	float dc, level;		/* AM's carrier, the AGC's envelope */
	float agc_decay;
	double power_sum;		/* the channel's power since the last look, and over how many */
	unsigned power_n;
};

static inline void webdsp_demod_free(struct webdsp_demod *d)
{
	webdsp_fir_free(&d->first);
	webdsp_fir_free(&d->second);
	webdsp_fir_free(&d->audio);
	memset(d, 0, sizeof(*d));
}

/* rest_hz: what is left to shift, signed, within the first step's grid. CW shifts the channel
 * WEBDSP_CW_PITCH_HZ less, so its carrier lands on the pitch, which its filter is centred on;
 * the real part of that is the tone heard. */
static inline int webdsp_demod_init(struct webdsp_demod *d, int mode, double bandwidth, double rest_hz)
{
	double w = -2 * WEBDSP_PI * (rest_hz - (mode == WEBDSP_CW ? WEBDSP_CW_PITCH_HZ : 0)) / DDC_OUT_HZ, half;
	int bad;

	memset(d, 0, sizeof(*d));
	if (mode < 0 || mode >= WEBDSP_MODES)
		return -1;
	d->mode = mode;
	d->bandwidth = webdsp_mode_bandwidth(mode, bandwidth);
	half = d->bandwidth / 2;
	d->nco_re = 1;
	d->step_re = cos(w);
	d->step_im = sin(w);
	d->level = 1e-4f;
	d->agc_decay = (float)exp(-1.0 / (0.6 * WEBDSP_AUDIO_HZ));
	if (mode == WEBDSP_WFM) {
		/* the channel at 625 kHz, to 312.5 kHz; then the audio out of the discriminator */
		bad = webdsp_fir_init(&d->first, 47, (half + 15000) / DDC_OUT_HZ, 5.0, 0, 2) ||
		      webdsp_fir_init(&d->audio, 151, 13500.0 / WEBDSP_WFM_HZ, 6.0, 0, WEBDSP_WFM_HZ / WEBDSP_AUDIO_HZ);
		d->deemph_a = (float)(1 - exp(-1.0 / (WEBDSP_WFM_HZ * 50e-6)));
	} else {
		/* to the audio rate with +-10.5 kHz kept, then the mode's own filter there */
		double shift = mode == WEBDSP_USB ? WEBDSP_SSB_LOW_HZ + half
			     : mode == WEBDSP_LSB ? -(WEBDSP_SSB_LOW_HZ + half)
			     : mode == WEBDSP_CW ? WEBDSP_CW_PITCH_HZ : 0;
		/* CW's narrow filter takes a longer one to keep its edges steep (about 150 Hz) */
		unsigned taps = mode == WEBDSP_CW ? 769 : 257;

		bad = webdsp_fir_init(&d->first, 241, 15000.0 / DDC_OUT_HZ, 7.0, 0, WEBDSP_NARROW_DECIM) ||
		      webdsp_fir_init(&d->second, taps, half / WEBDSP_AUDIO_HZ, 6.0, shift / WEBDSP_AUDIO_HZ, 1);
		d->deemph_a = (float)(1 - exp(-2 * WEBDSP_PI * 3400.0 / WEBDSP_AUDIO_HZ));
	}
	if (bad) {
		webdsp_demod_free(d);
		return -1;
	}
	return 0;
}

/* After a gap: the filters' contents and the discriminator's memory are from before it. */
static inline void webdsp_demod_gap(struct webdsp_demod *d)
{
	d->prev_re = d->prev_im = 0;
}

static inline int16_t webdsp_pcm(float v)
{
	v *= 32767.0f;
	return v > 32767.0f ? 32767 : v < -32767.0f ? -32767 : (int16_t)v;
}

static inline float webdsp_agc(struct webdsp_demod *d, float v)
{
	float mag = fabsf(v);

	d->level = mag > d->level ? mag : d->level * d->agc_decay;
	if (d->level < 1e-7f)
		d->level = 1e-7f;
	return v * (WEBDSP_AGC_TARGET / d->level);
}

/* n samples at 625 kHz (re, im) in; audio out, at most n / 20 + 1 samples. How many. */
static inline unsigned webdsp_demod_push(struct webdsp_demod *d, const float *iq, unsigned n, int16_t *audio)
{
	unsigned i, made = 0;
	float z[2], a[2] = { 0, 0 };

	for (i = 0; i < n; i++) {
		float re = (float)(iq[2 * i] * d->nco_re - iq[2 * i + 1] * d->nco_im);
		float im = (float)(iq[2 * i] * d->nco_im + iq[2 * i + 1] * d->nco_re);
		double nr = d->nco_re * d->step_re - d->nco_im * d->step_im;

		d->nco_im = d->nco_re * d->step_im + d->nco_im * d->step_re;
		d->nco_re = nr;
		if (!(++d->nco_count & 1023)) {
			double g = 1 / sqrt(d->nco_re * d->nco_re + d->nco_im * d->nco_im);

			d->nco_re *= g;
			d->nco_im *= g;
		}
		if (!webdsp_fir_push(&d->first, re, im, z))
			continue;
		if (d->mode == WEBDSP_WFM) {
			/* the angle from the last sample to this one: 75 kHz of deviation is 1.51 rad */
			float dr = z[0] * d->prev_re + z[1] * d->prev_im;
			float di = z[1] * d->prev_re - z[0] * d->prev_im;
			float f = (dr != 0 || di != 0) ? atan2f(di, dr) : 0;

			d->power_sum += z[0] * z[0] + z[1] * z[1];
			d->power_n++;
			d->prev_re = z[0];
			d->prev_im = z[1];
			d->deemph += d->deemph_a * (f - d->deemph);
			if (webdsp_fir_push(&d->audio, d->deemph, 0, a))
				audio[made++] = webdsp_pcm(a[0] * (1.0f / 2.0f));
			continue;
		}
		if (!webdsp_fir_push(&d->second, z[0], z[1], a))
			continue;
		d->power_sum += a[0] * a[0] + a[1] * a[1];
		d->power_n++;
		if (d->mode == WEBDSP_AM) {
			float env = sqrtf(a[0] * a[0] + a[1] * a[1]);

			d->dc += (env - d->dc) * (1.0f / 2048.0f);
			audio[made++] = webdsp_pcm((env - d->dc) / (d->dc > 1e-7f ? d->dc : 1e-7f) * 0.5f);
		} else if (d->mode == WEBDSP_NFM) {
			/* 5 kHz of deviation is 1.0 rad at the audio rate */
			float dr = a[0] * d->prev_re + a[1] * d->prev_im;
			float di = a[1] * d->prev_re - a[0] * d->prev_im;
			float f = (dr != 0 || di != 0) ? atan2f(di, dr) : 0;

			d->prev_re = a[0];
			d->prev_im = a[1];
			d->deemph += d->deemph_a * (f - d->deemph);
			audio[made++] = webdsp_pcm(d->deemph * 0.7f);
		} else {
			audio[made++] = webdsp_pcm(webdsp_agc(d, a[0]));
		}
	}
	return made;
}

/* The channel's mean power since the last call, dBFS (0: a tone that fills the converter). */
static inline float webdsp_demod_level(struct webdsp_demod *d)
{
	float db = d->power_n && d->power_sum > 0 ? (float)(10 * log10(d->power_sum / d->power_n)) : -140.0f;

	d->power_sum = 0;
	d->power_n = 0;
	return db;
}

#endif
